import asyncio
import json
import logging
import time
from collections import deque
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol
from zoneinfo import ZoneInfo

UNAVAILABLE_REST_S = 300
# a provider that refuses a prompt may block the key if it keeps coming (F-OR1)
REFUSED_REST_S = 6 * 3600
PACIFIC = ZoneInfo("America/Los_Angeles")

log = logging.getLogger("harness.models")


class RateLimited(Exception):
    def __init__(self, retry_after: float = 60.0):
        super().__init__(f"rate limited, retry after {retry_after}s")
        self.retry_after = retry_after


class ModelUnavailable(Exception):
    """No usable answer: an outage (rest the model) or a request it cannot do (do not)."""

    def __init__(
        self,
        reason: str,
        rest: bool = True,
        refused: bool = False,
        input_tokens: int = 0,
        output_tokens: int = 0,
        charged_usd: float | None = None,
    ):
        super().__init__(reason)
        self.rest = rest
        self.refused = refused
        # an answer that came back unusable was still paid for
        self.input_tokens, self.output_tokens, self.charged_usd = input_tokens, output_tokens, charged_usd


def _an_object(text: str) -> bool:
    try:
        return isinstance(json.loads(text), dict)
    except ValueError:
        # a model may wrap JSON in prose; the caller's own retry handles that
        return True


class NoCapacity(Exception):
    pass


@dataclass
class Completion:
    text: str
    model: str
    input_tokens: int
    output_tokens: int
    provider: str = ""
    scope: str = ""
    cost_usd: float = 0.0
    charged_usd: float | None = None


@dataclass(frozen=True)
class Target:
    provider: str
    model: str
    effort: str | None = None


@dataclass
class Scope:
    """One quota scope: a Gemini project, a Groq organisation, an Anthropic account."""

    provider: str
    key: str
    name: str = ""


class Transport(Protocol):
    async def complete(self, key, model, messages, schema, max_tokens) -> Completion: ...


class ModelPool:
    def __init__(
        self,
        transports: dict,
        scopes: list[Scope],
        routes: dict[str, list[Target]],
        clock=time.time,
        limits: dict[tuple[str, str], dict] | None = None,
        prices: dict[tuple[str, str], dict] | None = None,
        spent_usd: float = 0.0,
        cap_usd: float = 5.50,
        patience_s: dict[str, float] | None = None,
        sleep=asyncio.sleep,
        timeout_s: dict[str, float] | None = None,
    ):
        self.timeout_s = timeout_s or {}
        self.patience_s = patience_s or {}
        self._sleep = sleep
        self.prices = prices or {}
        self.spent_usd = spent_usd
        self.cap_usd = cap_usd
        self.transports = transports
        self.limits = limits or {}
        self._minute: dict[tuple[str, str], deque] = {}
        self._day: dict[tuple[str, str], tuple[str, int]] = {}
        self._rolling: dict[tuple[str, str], deque] = {}
        self.routes = routes
        self.clock = clock
        self.scopes: dict[str, list[Scope]] = {}
        for s in scopes:
            group = self.scopes.setdefault(s.provider, [])
            s.name = s.name or f"{s.provider}#{len(group) + 1}"
            group.append(s)
        self.switches: list[dict] = []
        self._cool_until: dict[tuple[str, str], float] = {}
        self._misses: dict[tuple[str, str], int] = {}

    async def complete(
        self, role: str, messages: list[dict], schema: dict | None = None, max_tokens: int = 1024
    ):
        last, waited, tried = None, 0.0, set()
        choices = [(t, s) for t in self.routes[role] for s in self.scopes.get(t.provider, [])]
        while choices:
            target, scope = choices.pop(0)
            now = self.clock()
            cooling = self._cool_until.get((scope.name, target.model), 0.0)
            if cooling > now or not self._has_room(scope, target, now):
                continue
            if self._worst_case(target, messages, max_tokens) + self.spent_usd > self.cap_usd:
                self.switches.append({"at": now, "role": role, "from": scope.name, "reason": "budget cap"})
                continue
            room = self._token_room(target, messages, max_tokens)
            if room < min(max_tokens, 1000):
                continue
            self._count(scope, target, now)
            try:
                out = await self.transports[target.provider].complete(
                    scope.key,
                    target.model,
                    messages,
                    schema,
                    room,
                    **({"effort": target.effort} if target.effort else {}),
                    **({"timeout_s": self.timeout_s[role]} if role in self.timeout_s else {}),
                )
            except RateLimited as e:
                choice = (target, scope.name)
                # asked to wait long again right after waiting: the day's allowance is used up
                spent = choice in tried and e.retry_after >= 30
                rest = UNAVAILABLE_REST_S if spent else e.retry_after
                self._cool_until[(scope.name, target.model)] = self.clock() + rest
                last = scope.name
                self.switches.append({"at": now, "role": role, "from": scope.name, "reason": str(e)})
                log.info("%s: %s is %s", role, target.model, e)
                if not spent and waited + e.retry_after <= self.patience_s.get(role, 0):
                    tried.add(choice)
                    waited += e.retry_after
                    await self._sleep(e.retry_after + 0.5)
                    choices.insert(0, (target, scope))
                continue
            except ModelUnavailable as e:
                paid = self._cost(target, e.input_tokens, e.output_tokens)
                self.spent_usd += paid if e.charged_usd is None else float(e.charged_usd)
                if e.refused:
                    self._cool_until[(scope.name, target.model)] = self.clock() + REFUSED_REST_S
                elif e.rest:
                    self._cool_until[(scope.name, target.model)] = self.clock() + UNAVAILABLE_REST_S
                else:
                    # one timeout may be a long answer; two in a row is the service
                    misses = self._misses[(scope.name, target.model)] = (
                        self._misses.get((scope.name, target.model), 0) + 1
                    )
                    if misses >= 2:
                        self._cool_until[(scope.name, target.model)] = self.clock() + UNAVAILABLE_REST_S
                        self._misses[(scope.name, target.model)] = 0
                last = scope.name
                self.switches.append({"at": now, "role": role, "from": scope.name, "reason": str(e)})
                log.warning("%s skipped %s: %s", role, target.model, e)
                continue
            self._misses.pop((scope.name, target.model), None)
            out.provider, out.scope = target.provider, scope.name
            # the provider's own charge when it reports one; a list price can be 5x too low
            listed = self._cost(target, out.input_tokens, out.output_tokens)
            out.cost_usd = listed if out.charged_usd is None else float(out.charged_usd)
            self.spent_usd += out.cost_usd
            if schema and not _an_object(out.text):
                log.warning("%s skipped %s: the answer is not a JSON object", role, target.model)
                last = scope.name
                continue
            return out
        raise NoCapacity(f"no model available for role {role} (last tried {last})")

    def _cost(self, target: Target, input_tokens: int, output_tokens: int) -> float:
        price = self.prices.get((target.provider, target.model))
        if not price:
            return 0.0
        return (input_tokens * price["input"] + output_tokens * price["output"]) / 1_000_000

    def _worst_case(self, target: Target, messages: list[dict], max_tokens: int) -> float:
        # ~4 characters per token, rounded up generously
        chars = sum(len(str(m.get("content", ""))) for m in messages)
        return self._cost(target, chars // 3 + 100, max_tokens)

    def _token_room(self, target: Target, messages: list[dict], max_tokens: int) -> int:
        """Answer room under a per-minute token limit that counts the room asked for (Groq)."""
        tpm = (self.limits.get((target.provider, target.model)) or {}).get("tpm")
        if not tpm:
            return max_tokens
        return min(max_tokens, tpm - sum(len(str(m.get("content", ""))) for m in messages) // 3 - 300)

    def _has_room(self, scope: Scope, target: Target, now: float) -> bool:
        limit = self.limits.get((target.provider, target.model))
        if not limit:
            return True
        key = (scope.name, target.model)
        minute = self._minute.setdefault(key, deque())
        while minute and now - minute[0] >= 60:
            minute.popleft()
        if limit.get("rolling"):
            window = self._rolling.setdefault(key, deque())
            while window and now - window[0] >= 86400:
                window.popleft()
            used = len(window)
        else:
            day, used = self._day.get(key, ("", 0))
            if day != _pacific_day(now):
                used = 0
        return len(minute) < limit.get("rpm", 10**9) and used < limit.get("rpd", 10**9)

    def _count(self, scope: Scope, target: Target, now: float) -> None:
        key = (scope.name, target.model)
        self._minute.setdefault(key, deque()).append(now)
        self._rolling.setdefault(key, deque()).append(now)
        day, used = self._day.get(key, ("", 0))
        today = _pacific_day(now)
        self._day[key] = (today, used + 1 if day == today else 1)


def _pacific_day(ts: float) -> str:
    return datetime.fromtimestamp(ts, PACIFIC).date().isoformat()
