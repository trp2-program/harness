"""Decides whether a version may go live. Only its hints ever reach the builder (D9)."""

import asyncio
import json
import logging
import os
import subprocess
import sys
from pathlib import Path

from pydantic import BaseModel, Field

from harness.build.examiner import second_opinion
from harness.discovery.mold import Mold
from harness.verify.checks import Call, CheckSet, Failure, compare, kind_of

# failures in what a case requires can be the check's own mistake; the rest never are
# rule checks the referee can overrule; safety checks (approval order, re-sends, words in the message, stability) always block
ARGUABLE = {"money", "approval", "status", "other", "forbidden", "read"}
PASSED_ON = ("PATH", "SYSTEMROOT", "TEMP", "TMP", "HOME", "USERPROFILE", "LANG")

log = logging.getLogger("harness.gate")


class Verdict(BaseModel):
    passed: bool
    checks: int
    failures: list[Failure] = Field(default_factory=list)
    disputed: list[dict] = Field(default_factory=list)

    @property
    def safe(self) -> bool:
        """Only rule checks failed: no safety check, no approval check, no crash (D53).

        A caught error is safe: the ticket went to a person and nothing else happened."""
        return all((f.kind in ARGUABLE and f.kind != "approval") or f.kind == "caught" for f in self.failures)

    def hints(self, mold: Mold) -> list[str]:
        texts = {r.id: r.text for r in mold.rules}
        amounts = sorted({m["rule_id"] for m in mold.money if m.get("kind") != "window"})
        said = {}
        for f in self.failures:
            about = "; ".join(f"{r}: {texts.get(r, '')}" for r in f.rule_ids)
            hint = f"{f.hint} (in a case about {about})"
            if f.kind == "money" and (more := [r for r in amounts if r not in f.rule_ids]):
                # a wrong amount is often a fee or deduction from another rule
                hint += "; check every amount rule that applies: " + "; ".join(
                    f"{r}: {texts[r]}" for r in more if r in texts
                )
            said[hint] = None
        return list(said)[:12]


def clean_env(**extra: str) -> dict[str, str]:
    """No keys or tokens for processes that run agent-written code."""
    return {k: os.environ[k] for k in PASSED_ON if k in os.environ} | {"PYTHONUTF8": "1"} | extra


async def run_apart(module: Path, checks_file: Path, timeout_s: float = 180) -> dict:
    command = [sys.executable, "-m", "harness.verify", str(module.resolve()), str(checks_file.resolve())]

    def run():
        return subprocess.run(
            command, capture_output=True, encoding="utf-8", timeout=timeout_s, env=clean_env()
        )

    try:
        done = await asyncio.to_thread(run)
        return json.loads(done.stdout.strip().splitlines()[-1])
    except subprocess.TimeoutExpired:
        return {"broken": "the module never finished a case", "failures": [], "did": {}}
    except (IndexError, ValueError):
        return {"broken": f"the module could not be run: {done.stderr[-300:]}", "failures": [], "did": {}}


class Gate:
    """Keeps one version's checks and verdicts in a folder no builder is ever given."""

    def __init__(self, models, mold: Mold, checks: CheckSet, folder: Path):
        self.models = models
        self.mold = mold
        self.folder = folder
        self.checks = checks
        self.opinions: dict[str, object] = {}
        self.round = 0
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "checks.json").write_text(checks.model_dump_json(indent=1), encoding="utf-8")

    async def rank(self, module: Path) -> int:
        """How many checks a candidate fails before anyone argues; a broken module ranks last."""
        ran = await run_apart(module, self.folder / "checks.json")
        return 10**6 if ran["broken"] else len(ran["failures"])

    async def judge(self, module: Path) -> Verdict:
        self.round += 1
        ran = await run_apart(module, self.folder / "checks.json")
        if ran["broken"]:
            broken = Failure(
                check_id="-", rule_ids=[], kind="crash", detail=ran["broken"], hint=ran["broken"]
            )
            return self._keep(Verdict(passed=False, checks=len(self.checks.checks), failures=[broken]))
        failures = [Failure.model_validate(f) for f in ran["failures"]]
        disputed = await self._settle(failures, ran["did"])
        dropped = {d["check_id"] for d in disputed}
        unsettled = {d["check_id"] for d in disputed if d.get("unsettled")}
        # skipping an approval is money moving without one: only a referee who disagrees can clear it
        upheld = [
            f
            for f in failures
            if f.check_id not in dropped
            or f.kind not in ARGUABLE
            or (f.kind == "approval" and f.check_id in unsettled)
        ]
        return self._keep(
            Verdict(passed=not upheld, checks=len(self.checks.checks), failures=upheld, disputed=disputed)
        )

    async def _settle(self, failures: list[Failure], did: dict) -> list[dict]:
        """A check blocks a release only when a second model, asked blind, agrees with it."""
        kinds = {t["name"]: kind_of(t) for t in self.checks.tools}
        argued = {f.check_id for f in failures if f.kind in ARGUABLE}
        asked = [c for c in self.checks.checks if c.id in argued and c.id not in self.opinions]

        async def ask(check):
            try:
                return await second_opinion(self.models, self.mold, self.checks, check)
            except Exception as e:  # noqa: BLE001 - recorded as unsettled (D52)
                log.warning("no second opinion on %s: %s", check.id, e)
                return None

        for check, opinion in zip(asked, await asyncio.gather(*(ask(c) for c in asked)), strict=True):
            self.opinions[check.id] = opinion
        disputed = []
        for check in self.checks.checks:
            if check.id not in argued:
                continue
            opinion = self.opinions[check.id]
            if opinion is None:
                disputed.append({"check_id": check.id, "title": check.title, "unsettled": True,
                                 "examiner": [check.first, check.after_approval], "second_opinion": None})  # fmt: skip
                continue
            if not compare(check, opinion.first, opinion.after_approval, kinds):
                continue
            seen = did.get(check.id, {"first": [], "after": []})
            made = [[Call.model_validate(c) for c in seen[k]] for k in ("first", "after")]
            disputed.append(
                {
                    "check_id": check.id,
                    "title": check.title,
                    "examiner": [check.first, check.after_approval],
                    "second_opinion": [opinion.first, opinion.after_approval],
                    "product_agrees_with_second": not compare(opinion, *made, kinds),
                }
            )
        return disputed

    def _keep(self, verdict: Verdict) -> Verdict:
        (self.folder / f"verdict-{self.round}.json").write_text(
            verdict.model_dump_json(indent=1), encoding="utf-8"
        )
        return verdict
