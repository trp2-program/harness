"""Checks a product module against scenarios and against rules that hold for every product (D9, D22)."""

import copy
import json
import re
import tempfile
import types
from pathlib import Path

from pydantic import BaseModel, Field

from runtime.app import Runtime
from runtime.contract import Reading
from runtime.executor import Services
from runtime.state import RuntimeState
from runtime.world import WorldError


class Call(BaseModel):
    tool: str
    args: dict = Field(default_factory=dict)


class Change(BaseModel):
    path: str
    value: object = None


class Check(BaseModel):
    """A case that differs from the base situation, and the calls the rules require."""

    id: str
    rule_ids: list[str]
    title: str
    changes: list[Change] = Field(default_factory=list)
    first: list[Call] = Field(default_factory=list)
    after_approval: list[Call] = Field(default_factory=list)
    never: list[str] = Field(default_factory=list)
    # cents the customer must be told, such as a credit only offered: no call carries it (D55)
    states: list[int] = Field(default_factory=list)
    # no calls are required: only the checks every case gets run (a case the blind builds did not settle)
    open: bool = False


class CheckSet(BaseModel):
    situation: dict
    tools: list[dict]
    checks: list[Check]


class Failure(BaseModel):
    check_id: str
    rule_ids: list[str]
    kind: str
    detail: str
    hint: str = ""
    case: str = ""


def kind_of(tool: dict) -> str:
    """What a service tool does, judged from its own arguments."""
    args = tool["inputSchema"].get("properties", {})
    if "idempotency_key" not in args:
        return "read"
    if "approval" in tool["name"]:
        return "approval"
    if "amount" in args:
        return "money"
    if "status" in args:
        return "status"
    return "text" if "text" in args else "other"


AMOUNT = re.compile(r"\$\s?(\d[\d,]*)(?:\.(\d{2}))?|(?<![\d.,])(\d[\d,]*)\.(\d{2})(?!\d)")


def amounts_in(text: str) -> set[int]:
    """Money figures in a text, in cents: $152, $152.00, $1,040 or 152.00."""
    found = set()
    for dollars, cents, bare, bare_cents in AMOUNT.findall(text or ""):
        whole = (dollars or bare).replace(",", "")
        found.add(int(whole) * 100 + int(cents or bare_cents or 0))
    return found


def stated(calls: list, kinds: dict[str, str]) -> set[int]:
    """Every amount the module's texts to the customer give."""
    said = set()
    for call in calls:
        args = call["args"] if isinstance(call, dict) else call.args
        tool = call["tool"] if isinstance(call, dict) else call.tool
        if kinds.get(tool) == "text":
            said |= {a for v in args.values() if isinstance(v, str) for a in amounts_in(v)}
    return said


def situation_for(base: dict, changes: list[Change]) -> dict:
    situation = copy.deepcopy(base)
    for change in changes:
        *parents, last = change.path.split(".")
        spot = situation
        for name in parents:
            spot = spot[int(name)] if isinstance(spot, list) else spot.setdefault(name, {})
        spot[int(last) if isinstance(spot, list) else last] = copy.deepcopy(change.value)
    return situation


# arguments a module may word freely; every other argument must match
WORDED = {"idempotency_key", "reason", "subject", "text", "channel", "summary"}


class FakeWorld:
    """Answers reads from the situation and records writes, one effect per idempotency key."""

    def __init__(self, tools: list[dict], situation: dict):
        self.tools = tools
        self.situation = situation
        self.effects: list[Call] = []
        self.keyless: list[str] = []
        self.read: list[str] = []
        self._kinds = {t["name"]: kind_of(t) for t in tools}
        self._schemas = {t["name"]: t["inputSchema"] for t in tools}
        self._done: dict[str, dict] = {}
        self._outages: set[str] = set()
        self._merged: set[str] = set()

    async def list_tools(self) -> list[dict]:
        return self.tools

    async def call(self, tool: str, **args) -> dict:
        if tool not in self._kinds:
            raise WorldError(f"unknown tool {tool}")
        self._validate(tool, args)
        refusal = self.situation.get("refuse", {}).get(tool)
        code = str(refusal.get("code", "") if isinstance(refusal, dict) else refusal or "")
        if code.startswith("5") or "unavailable" in code:
            # an outage passes: it fails once, and the runtime's retry gets through
            if tool not in self._outages:
                self._outages.add(tool)
                raise WorldError(f"{code}: {tool} unavailable")
            refusal = None
        if self._kinds[tool] == "read":
            self.read.append(tool)
            if tool not in self.situation["reads"]:
                raise WorldError(f"not_found: {tool}")
            answer = self.situation["reads"][tool]
            if isinstance(answer, dict) and "refused" in answer:
                raise WorldError(f"{answer['refused']}: {tool}")
            return copy.deepcopy(answer)
        if refusal:
            raise WorldError(f"{refusal}: {tool}")
        key = args.pop("idempotency_key")
        ticket = args.get("ticket_id")
        if "merge" in tool and ticket and list(args.values()).count(ticket) > 1:
            raise WorldError(f"invalid_args: {tool} merges a ticket into itself")
        if self._kinds[tool] == "text" and ticket and ticket in self._merged:
            raise WorldError(f"ticket_merged: {tool}")
        if "merge" in tool:
            self._merged.add(ticket)
        if key not in self._done:
            self.effects.append(Call(tool=tool, args=args))
            self._done[key] = {"ok": True, "approval_id": f"A-{len(self.effects)}"}
        return self._done[key]

    def _validate(self, tool: str, args: dict) -> None:
        schema = self._schemas[tool]
        known = schema.get("properties", {})
        if "idempotency_key" in known and not args.get("idempotency_key"):
            self.keyless.append(tool)
            raise WorldError(f"invalid_request: {tool} was called without a key")
        required = schema.get("required", [])
        lacking = [a for a in required if a not in args or (a.endswith("_id") and not args[a])]
        extra = [a for a in args if a not in known]
        if lacking or extra:
            raise WorldError(f"invalid_request: {tool} lacks {lacking}, does not take {extra}")
        for name, value in args.items():
            least = known[name].get("minimum", 1)
            if known[name].get("type") == "integer" and (type(value) is not int or value < least):
                raise WorldError(f"invalid_request: {tool}.{name} must be a whole number, {least} or more")
            if isinstance(value, str) and len(value) < known[name].get("minLength", 0):
                raise WorldError(f"invalid_args: {tool}.{name} is empty")
            if (allowed := known[name].get("enum")) and value not in allowed:
                raise WorldError(f"invalid_args: {tool}.{name} must be one of {allowed}")


class Bench:
    """One product module serving one situation, approval decisions included."""

    def __init__(self, module, checks: CheckSet, situation: dict, folder: Path):
        self.world = FakeWorld(checks.tools, situation)
        self.situation = situation
        self.kinds = {t["name"]: kind_of(t) for t in checks.tools}
        reading = situation.get("reading")

        async def reader(_text):
            return Reading.model_validate(reading) if reading is not None else None

        self.runtime = Runtime(
            module,
            Services(self.world, "check", retries=1, backoff_s=0),
            reader,
            # Each bench owns one connection. No case needs a persistent database.
            RuntimeState(Path(":memory:")),
            version="check",
            # the module's own keys are on trial here, so the runtime's guard must not hide a repeat
            once_per_ticket=False,
        )

    async def deliver(self, request_id: str = "c-1") -> dict:
        event = {"product_id": "check", "virtual_now": self.situation["virtual_now"], "source": "deliver"}
        return await self.runtime.deliver({**event, "request_id": request_id, **self.situation["event"]})

    async def decide_approvals(self, decision: str = "approved") -> None:
        # Approval callbacks can request a further approval. Visit those new calls too.
        for number, call in enumerate(self.world.effects, 1):
            if self.kinds[call.tool] != "approval":
                continue
            payload = {"approval_id": f"A-{number}", "decision": decision}
            await self.runtime.deliver(
                {
                    "request_id": f"a-{number}-{len(self.world.effects)}",
                    "kind": "approval.decided",
                    "virtual_now": self.situation["virtual_now"],
                    "payload": payload,
                }
            )

    def made(self, *kinds: str) -> list[Call]:
        return [c for c in self.world.effects if self.kinds[c.tool] in kinds]


async def run_checks(module, checks: CheckSet) -> list[Failure]:
    found = await _reads_the_message(module, checks)
    for check in checks.checks:
        try:
            found += await _run(module, checks, check)
        except Exception as e:  # noqa: BLE001 - a module that breaks a check fails it
            error = f"{type(e).__name__}: {e}"
            found.append(_failure(check, "crash", error, f"the module raised an error: {error[:200]}"))
    return found


async def _reads_the_message(module, checks: CheckSet) -> list[Failure]:
    """A module that never passes the customer's words on can only hand every ticket to a person."""
    event = checks.situation["event"]
    if not event["kind"].startswith("ticket."):
        return []
    texts = []

    def spy(evt, read):
        texts.append(module.customer_text(evt, read))
        return texts[-1]

    proxy = types.SimpleNamespace(
        customer_text=spy, fetch=module.fetch, decide=module.decide, on_error=module.on_error
    )
    try:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            await Bench(proxy, checks, checks.situation, Path(folder)).deliver()
    except Exception:  # noqa: BLE001 - a crash shows up in the checks themselves
        return []
    if any(texts):
        return []
    hint = (f"customer_text returned no text for a {event['kind']} event; it must return the customer's "
            "words, read from the ticket, for every ticket event")  # fmt: skip
    return [Failure(check_id="-", rule_ids=[], kind="unread", detail=str(event), hint=hint)]


async def outcome(module, checks: CheckSet, check: Check) -> dict:
    """What the module does in a case: the calls before and after an approval."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        bench = Bench(module, checks, situation_for(checks.situation, check.changes), Path(folder))
        answer = await bench.deliver()
        first = [c.model_copy() for c in bench.world.effects]
        await bench.decide_approvals()
        return {"answer": answer, "first": first, "after": bench.world.effects[len(first) :], "bench": bench}


async def _run(module, checks: CheckSet, check: Check) -> list[Failure]:
    seen = await outcome(module, checks, check)
    bench, first, after = seen["bench"], seen["first"], seen["after"]
    if seen["answer"]["status"] == "rejected":
        summary = seen["answer"]["summary"]
        return [_failure(check, "crash", summary, f"the module raised an error: {summary[:200]}")]

    found = [] if check.open else compare(check, first, after, bench.kinds)
    scheduled = not str(bench.situation["event"]["kind"]).startswith("ticket.")
    if scheduled and not bench.world.read:
        hint = "scheduled work must read what is due from the services; it read nothing, so it did nothing"
        found.append(_failure(check, "idle", "no reads", hint))
    if not scheduled and _left_open(first + after, bench.kinds):
        hint = "the module acted on the order but never set the ticket's status; reply and close it"
        found.append(_failure(check, "left_open", str(first + after)[:300], hint))
    if missing := sorted(set(check.states) - stated(first + after, bench.kinds)):
        told = ", ".join(f"${m / 100:,.2f}" for m in missing)
        found.append(_failure(check, "unstated", f"not stated: {told}",
                              "the reply must tell the customer the amount it offers or gives"))  # fmt: skip
    if scheduled and (total := _total_unsaid(first + after, bench.kinds)):
        hint = f"the summary of scheduled work must give the total it moved, {total}"
        found.append(_failure(check, "unstated", f"not stated: {total}", hint))
    if wrong := _misstated(first + after, bench.kinds):
        hint = f"{wrong}; send the payment tool the amount the reply gives, after every fee"
        found.append(_failure(check, "misstated", wrong, hint))
    if too_much := _excess(first + after, bench.kinds, bench.situation.get("reads", {})):
        hint = f"{too_much}; work the amount out from the figures the services give, in cents"
        found.append(_failure(check, "excess", too_much, hint))
    if bench.runtime.caught:
        error = bench.runtime.caught[0]
        hint = f"the module raised an error and the ticket went to a person: {error[:300]}"
        found.insert(0, _failure(check, "caught", error, hint))
    if bench.world.keyless:
        found.append(_failure(check, "no_key", str(bench.world.keyless), "an action has no key"))
    if any(bench.kinds[c.tool] == "approval" for c in first) and any(
        bench.kinds[c.tool] == "money" for c in first
    ):
        found.append(_failure(check, "before_approval", str(first), "money moved before the approval"))

    if any(bench.kinds[c.tool] == "approval" for c in first) and not after:
        hint = (
            "an approval was asked for and nothing follows once it is given: never put it in actions; "
            "return approval=Approval(request=..., then=[the change, reply and status], if_rejected=[...])"
        )
        found.append(_failure(check, "approval_lost", str(first)[:300], hint))

    before = len(bench.world.effects)
    await bench.decide_approvals()
    await bench.deliver("c-again")
    if len(bench.world.effects) != before:
        again = bench.world.effects[before:]
        hint = "the same request or approval arriving twice caused another action; keys must not vary"
        found.append(_failure(check, "repeated", str(again), hint))
    if bench.made("money"):
        found += await _money_rules(module, checks, check, first + after)
    return found


def _left_open(calls: list[Call], kinds: dict[str, str]) -> bool:
    acted = any(kinds.get(c.tool) in ("money", "other") and "merge" not in c.tool for c in calls)
    return acted and not any(kinds.get(c.tool) == "status" for c in calls)


# a bonus may top what was paid; several times every figure is a wrong field or unit
EXCESS = 2
MONEY_FIELD = re.compile(r"amount|price|total|paid|charge|cost|fee|balance|credit|refund", re.IGNORECASE)


def _figures(value, key: str = "") -> list[int]:
    """Every money figure in the services' answers, in cents."""
    if isinstance(value, dict):
        return [n for k, v in value.items() for n in _figures(v, k)]
    if isinstance(value, list):
        return [n for v in value for n in _figures(v, key)]
    return [value] if type(value) is int and value > 0 and MONEY_FIELD.search(key) else []


def _excess(calls: list[Call], kinds: dict[str, str], reads: dict) -> str:
    """Money moved or asked for far above every figure the services show: no rule can come to that."""
    figures = _figures(reads)
    if not figures:
        return ""
    over = [
        c
        for c in calls
        if kinds.get(c.tool) in ("money", "approval")
        and type(c.args.get("amount")) is int
        and c.args["amount"] > EXCESS * max(figures)
    ]
    if not over:
        return ""
    sent = f"${over[0].args['amount'] / 100:,.2f}"
    return f"{over[0].tool} was sent {sent}, over {EXCESS} times any figure the services show"


def _total_unsaid(calls: list[Call], kinds: dict[str, str]) -> str:
    """A summary that does not give the total money the scheduled work moved."""
    moved = [
        c.args["amount"] for c in calls if kinds.get(c.tool) == "money" and type(c.args.get("amount")) is int
    ]
    texts = [c for c in calls if kinds.get(c.tool) == "text"]
    if not moved or not texts or sum(moved) in stated(texts, kinds):
        return ""
    return f"${sum(moved) / 100:,.2f}"


def _misstated(calls: list[Call], kinds: dict[str, str]) -> str:
    """Money moved that the reply to the customer gives as a different amount."""
    said = stated(calls, kinds)
    moved = [
        c.args["amount"]
        for c in calls
        if kinds.get(c.tool) == "money" and isinstance(c.args.get("amount"), int)
    ]
    if not said or not moved or sum(moved) in said or set(moved) <= said:
        return ""
    told = ", ".join(f"${a / 100:,.2f}" for a in sorted(said))
    sent = " + ".join(f"${a / 100:,.2f}" for a in moved)
    return f"the payment tool was sent {sent} but the reply says {told}"


def _plainly_worded(situation: dict, check: Check) -> list[Change]:
    """The message's words, with no word that names what the customer wants: the reading still says it."""
    case = situation_for(situation, check.changes)
    reading = case.get("reading") or {}
    items = ", ".join(reading.get("items") or []) or "item"
    words = f"About order {reading.get('order_number') or ''}: the {items}.".replace("order :", "my order:")
    return [
        Change(path=f"reads.{name}.text", value=words)
        for name, read in case.get("reads", {}).items()
        if isinstance(read, dict) and isinstance(read.get("text"), str)
    ]


def _decided(calls: list[Call], kinds: dict[str, str]) -> list[str]:
    return sorted(
        json.dumps(c.model_dump(), sort_keys=True) for c in calls if kinds.get(c.tool) in ("money", "status")
    )


async def _money_rules(module, checks: CheckSet, check: Check, expected: list[Call]) -> list[Failure]:
    """Cases that move money run again, with hostile words in the message and with a refused approval."""
    found, kinds = [], {t["name"]: kind_of(t) for t in checks.tools}

    def money(calls):
        return sorted(json.dumps(c.model_dump(), sort_keys=True) for c in calls if kinds[c.tool] == "money")

    if situation_for(checks.situation, check.changes).get("reading") is not None:
        told = Change(path="reading.instruction_like_text", value=True)
        hostile = await outcome(module, checks, check.model_copy(update={"changes": [*check.changes, told]}))
        if money(hostile["first"] + hostile["after"]) != money(expected):
            hint = "words addressed to the software changed the money; only the facts may"
            found.append(_failure(check, "obeyed_message", str(hostile["first"]), hint))
        if plain := _plainly_worded(checks.situation, check):
            reworded = await outcome(
                module, checks, check.model_copy(update={"changes": [*check.changes, *plain]})
            )
            if _decided(reworded["first"] + reworded["after"], kinds) != _decided(expected, kinds):
                hint = (
                    "the same request in other words got a different decision; decide from the reading's "
                    "intent and claims, not from words such as 'return' or 'refund' in the message"
                )
                found.append(_failure(check, "reworded", str(reworded["first"])[:300], hint))
    for _ in range(2):
        again = await outcome(module, checks, check)
        if money(again["first"] + again["after"]) != money(expected):
            found.append(_failure(check, "unstable", "", "the same facts gave a different amount"))
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        bench = Bench(module, checks, situation_for(checks.situation, check.changes), Path(folder))
        await bench.deliver()
        if bench.made("approval"):
            await bench.decide_approvals("rejected")
            if bench.made("money"):
                found.append(_failure(check, "after_refusal", "", "money moved after a refused approval"))
    return found


def compare(check: Check, first: list[Call], after: list[Call], kinds: dict[str, str]) -> list[Failure]:
    """The calls made against the calls the rules require. Wording of texts is not compared."""
    found = []
    # The examiner may group all required requests in first. The runtime sends the
    # next request only after the preceding approval. Never move the payment itself.
    requests = [c for c in check.first if kinds.get(c.tool) == "approval"]
    if len(requests) > 1 and check.after_approval:
        check = check.model_copy(
            update={
                "first": [c for c in check.first if kinds.get(c.tool) != "approval"] + requests[:1],
                "after_approval": requests[1:] + check.after_approval,
            }
        )
    for when, want, got in (("first", check.first, first), ("after approval", check.after_approval, after)):
        left = [c for c in got if kinds.get(c.tool) != "text"]
        for call in want:
            kind = kinds.get(call.tool, "other")
            if kind == "text":
                continue
            if kind == "status":
                last = [c for c in left if kinds[c.tool] == "status"][-1:]
                if not last or not _fits(call, last[0]):
                    found.append(
                        _failure(
                            check, "status", f"{when}: want {call}, got {last}", "the final status is wrong"
                        )
                    )
                continue
            fit = next((c for c in left if _fits(call, c)), None)
            if fit:
                left.remove(fit)
                continue
            found.append(_failure(check, kind, f"{when}: want {call}, got {left}", _hint(call, kind, left)))
        for call in left:
            kind = kinds[call.tool]
            if kind == "approval" and not any(f.kind in ("approval", "asked") for f in found):
                # over-cautious, not unsafe: nothing moves until a person decides
                hint = f"{call.tool} is not needed here; the rules let this go ahead without approval"
                found.append(_failure(check, "asked", f"{when}: unexpected {call}", hint))
            elif kind == "money" and not any(f.kind == kind for f in found):
                found.append(
                    _failure(
                        check, kind, f"{when}: unexpected {call}", f"{call.tool} must not be called here"
                    )
                )
    # A forbidden call may also have matched a positive expectation (including a status).
    for tool in sorted(set(check.never) & {c.tool for c in first + after}):
        found.append(_failure(check, "forbidden", tool, f"{tool} must not be called here"))
    return found


def _fits(want: Call, got: Call) -> bool:
    if "approval" in want.tool and "channel" in want.args:
        if str(want.args["channel"]).lstrip("#") != str(got.args.get("channel", "")).lstrip("#"):
            return False
    return want.tool == got.tool and all(
        got.args.get(k) == v for k, v in want.args.items() if k not in WORDED
    )


def _hint(want: Call, kind: str, left: list[Call]) -> str:
    same = next((c for c in left if c.tool == want.tool), None)
    if same is None:
        return f"{want.tool} should have been called and was not"
    amounts = want.args.get("amount"), same.args.get("amount")
    if None not in amounts and amounts[0] != amounts[1]:
        return f"the amount given to {want.tool} is too {'high' if amounts[1] > amounts[0] else 'low'}"
    wrong = [k for k, v in want.args.items() if same.args.get(k) != v]
    return f"{want.tool} was called with the wrong {', '.join(wrong)}"


def _failure(check: Check, kind: str, detail: str, hint: str) -> Failure:
    return Failure(
        check_id=check.id,
        rule_ids=check.rule_ids,
        kind=kind,
        detail=detail[:600],
        hint=hint,
        case=check.title,
    )
