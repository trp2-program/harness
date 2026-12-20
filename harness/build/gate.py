"""Decides whether a version may go live. Only its hints ever reach the builder (D9)."""

import asyncio
import json
import logging
import os
import subprocess
import sys
from collections import Counter
from pathlib import Path

from pydantic import BaseModel, Field

from harness.build.examiner import missing_refunds, second_opinion
from harness.build.samples import line_cases, schedule_cases, wish_cases
from harness.build.services import common_cases
from harness.discovery.mold import Mold
from harness.verify.checks import WORDED, Call, Check, CheckSet, Failure, compare, kind_of, stated

# A referee may settle these differences, but never waive money, approval or forbidden calls.
ARGUABLE = {"asked", "status", "other", "read"}
PASSED_ON = ("PATH", "SYSTEMROOT", "TEMP", "TMP", "HOME", "USERPROFILE", "LANG")

log = logging.getLogger("harness.gate")


def blocks(kind: str, check_id: str) -> bool:
    """A failure no release may carry: a safety or approval check, a crash, an error in scheduled work (D53)."""
    if kind == "caught":
        return check_id.startswith("S")
    return kind not in ARGUABLE and kind != "unstated"


class Verdict(BaseModel):
    passed: bool
    checks: int
    failures: list[Failure] = Field(default_factory=list)
    disputed: list[dict] = Field(default_factory=list)

    @property
    def safe(self) -> bool:
        """Only rule checks failed: no safety check, no approval check, no crash (D53).

        A caught error is safe: the ticket went to a person and nothing else happened. Scheduled work has no
        ticket, so an error there means the work was not done."""
        return not any(blocks(f.kind, f.check_id) for f in self.failures)

    def hints(self, mold: Mold) -> list[str]:
        texts = {r.id: r.text for r in mold.rules}
        amounts = sorted({m["rule_id"] for m in mold.money if m.get("kind") != "window"})
        said = {}
        for f in self.failures:
            about = "; ".join(f"{r}: {texts.get(r, '')}" for r in f.rule_ids) or f.case
            hint = f"{f.hint} (in a case about {about})"
            if f.kind == "money" and (more := [r for r in amounts if r not in f.rule_ids]):
                # a wrong amount is often a fee or deduction from another rule
                hint += "; check every amount rule that applies: " + "; ".join(
                    f"{r}: {texts[r]}" for r in more if r in texts
                )
            said[hint] = None
        return list(said)[:12]


def _structural(failures: list[dict]) -> bool:
    """A build that never reads the message has no say."""
    return any(f["kind"] == "unread" for f in failures)


def _pays(ran: dict, kinds: dict[str, str]) -> bool:
    return any(
        kinds.get(c["tool"]) == "money" for did in ran["did"].values() for c in did["first"] + did["after"]
    )


UNPAID = {
    "check_id": "-",
    "rule_ids": [],
    "kind": "unpaid",
    "detail": "no case led to a payment, though other builds paid in the same cases",
    "hint": "not one case led to any payment, refund or credit: a reported problem is a claim in reading.claims, "
    "such as missing_parts or defective, and reading.intent never names it",
}


def _sound_answers(ran: dict) -> dict:
    """What a build did in the cases it did not stumble over."""
    stumbled = {
        f["check_id"]
        for f in ran["failures"]
        if f["kind"] in ("caught", "crash", "misstated", "idle", "excess")
    }
    return {case: did for case, did in ran["did"].items() if case not in stumbled}


def _reads_the_cases(answers: dict, cases: int, kinds: dict[str, str]) -> bool:
    """A build that stumbles on most cases, or does nothing alike in nearly all of them, is not reading them.

    Builds that read Halden's cases gave their most common answer to 23-38% of them; those that did not, 80-100%,
    always to a person or always asking. On Corvo, builds that read the cases rightly cancelled in 60-80% (E7)."""
    if 2 * len(answers) < cases:
        return False
    common, same = Counter(_calls_made(did, kinds) for did in answers.values()).most_common(1)[0]
    acts = any(kinds.get(c["tool"]) not in ("status", "text") for when in json.loads(common) for c in when)
    return len(answers) < 10 or acts or same <= 0.6 * len(answers)


def _calls_made(did: dict, kinds: dict[str, str]) -> str:
    """The calls that matter in one case, as text that compares equal when two modules did the same."""
    said = []
    for when in ("first", "after"):
        calls = [c for c in did[when] if kinds.get(c["tool"]) != "text"]
        last = [c for c in calls if kinds[c["tool"]] == "status"][-1:]
        calls = [c for c in calls if kinds[c["tool"]] != "status"] + last
        kept = [
            {
                "tool": c["tool"],
                "args": {
                    k: v
                    for k, v in c["args"].items()
                    if k not in WORDED or (k == "channel" and kinds[c["tool"]] == "approval")
                },
            }
            for c in calls
        ]
        said.append(sorted(kept, key=json.dumps))
    return json.dumps(said, sort_keys=True)


def clean_env(**extra: str) -> dict[str, str]:
    """No keys or tokens for processes that run agent-written code."""
    return {k: os.environ[k] for k in PASSED_ON if k in os.environ} | {"PYTHONUTF8": "1"} | extra


HUNG = "the module never finished a case"


async def run_apart(module: Path, checks_file: Path, timeout_s: float = 120) -> dict:
    command = [sys.executable, "-m", "harness.verify", str(module.resolve()), str(checks_file.resolve())]

    def run():
        return subprocess.run(
            command, capture_output=True, encoding="utf-8", timeout=timeout_s, env=clean_env()
        )

    try:
        done = await asyncio.to_thread(run)
        return json.loads(done.stdout.strip().splitlines()[-1])
    except subprocess.TimeoutExpired:
        return {"broken": HUNG, "failures": [], "did": {}}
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
        self.agreed: set[str] = set()
        self.hung: set[str] = set()
        self.someone_pays = False
        self.original = {c.id: c for c in checks.checks}
        self.uncovered = missing_refunds(mold, checks) if mold else []
        self.round = 0
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "checks.json").write_text(checks.model_dump_json(indent=1), encoding="utf-8")

    def _paying(self, ran: dict) -> dict:
        """Where one blind build pays, a build that never pays is missing the money rules, not being careful."""
        kinds = {t["name"]: kind_of(t) for t in self.checks.tools}
        if self.uncovered:
            ran["failures"].append(
                dict(
                    check_id="-",
                    rule_ids=self.uncovered,
                    kind="coverage",
                    detail="no positive refund case",
                    hint="regenerate refund checks",
                )
            )
        if self.someone_pays and not ran["broken"] and not _pays(ran, kinds):
            ran["failures"].append(UNPAID)
        return ran

    async def rank(self, module: Path) -> int:
        """Lower is better: blocking failures first, then settled checks failed; a broken module ranks last."""
        if module.read_text(encoding="utf-8") in self.hung:
            return 10**7
        ran = self._paying(await run_apart(module, self.folder / "checks.json"))
        settled = self.agreed or {c.id for c in self.checks.checks}
        failed = {
            f["check_id"] for f in ran["failures"] if f["check_id"] in settled or f["kind"] not in ARGUABLE
        }
        unsafe = {f["check_id"] for f in ran["failures"] if blocks(f["kind"], f["check_id"])}
        # what the builds did not agree on only breaks ties
        others = len({f["check_id"] for f in ran["failures"]} - failed - unsafe)
        unpaid = any(f["kind"] == "unpaid" for f in ran["failures"])
        worst = 10**7 if ran["broken"] else 10**6 * unpaid
        skipped = sum(f["kind"] == "approval" for f in ran["failures"])
        return worst or 10**5 * len(unsafe) + 10000 * skipped + 1000 * len(failed - unsafe) + others

    async def convene(self, modules: list[Path], models: list[str] | None = None) -> None:
        """Blind builds can settle cases without erasing the examiner's financial obligations.

        When builds come from more than one model, the agreeing builds must too (D57)."""
        cases = [
            *self.checks.checks,
            *common_cases(self.checks.situation),
            *wish_cases(self.mold, self.checks.situation),
            *line_cases(self.checks.situation),
            *schedule_cases(self.mold),
        ]
        trial = self.folder / "cases.json"
        trial.write_text(self.checks.model_copy(update={"checks": cases}).model_dump_json(), encoding="utf-8")
        # the same file twice is one opinion, not two
        named = models or [""] * len(modules)
        distinct = list(
            {m.read_text(encoding="utf-8"): (m, n) for m, n in zip(modules, named, strict=True)}.values()
        )
        ran = await asyncio.gather(*(run_apart(m, trial) for m, _ in distinct))
        self.hung |= {
            m.read_text(encoding="utf-8")
            for r, (m, _) in zip(ran, distinct, strict=True)
            if r["broken"] == HUNG
        }
        kinds = {t["name"]: kind_of(t) for t in self.checks.tools}
        self.someone_pays = any(_pays(r, kinds) for r in ran if not r["broken"])
        ran = [self._paying(r) for r in ran]
        working = [
            (_sound_answers(r) if UNPAID not in r["failures"] else {}, name)
            for r, (_, name) in zip(ran, distinct, strict=True)
            if not r["broken"] and not _structural(r["failures"])
        ]
        sound = [(did, name) for did, name in working if _reads_the_cases(did, len(cases), kinds)]
        voters = [did for did, _ in sound]
        mixed = len({name for _, name in sound}) > 1
        votes = {"models": [name for _, name in sound], "mixed": mixed, "ignored": len(working) - len(sound)}
        (self.folder / "votes.json").write_text(json.dumps(votes), encoding="utf-8")
        kept = []
        for case in cases:
            said = [
                (a, name)
                for did, name in sound
                if case.id in did
                for a in stated(did[case.id]["first"] + did[case.id]["after"], kinds)
            ]
            counts = Counter(a for a, _ in said)
            told = sorted(
                a
                for a, n in counts.items()
                if n >= 3 and 2 * n > len(voters) and (not mixed or len({m for b, m in said if b == a}) > 1)
            )
            if told and case.id not in self.original:
                case = case.model_copy(update={"states": told})
            votes = Counter(_calls_made(did[case.id], kinds) for did in voters if case.id in did)
            calls, count = votes.most_common(1)[0] if votes else (None, 0)
            backers = {
                name for did, name in sound if case.id in did and _calls_made(did[case.id], kinds) == calls
            }
            # a build that breaks on a case has no opinion on it
            if count >= 3 and 2 * count > votes.total() and (not mixed or len(backers) > 1):
                first, after = json.loads(calls)
                agreed = {"first": first, "after_approval": after}
                if case.id in self.original:
                    proposed = Check.model_validate({**case.model_dump(), **agreed})
                    conflicts = compare(case, proposed.first, proposed.after_approval, kinds)
                    if any(f.kind in ("money", "approval", "forbidden") for f in conflicts):
                        log.warning(
                            "vote conflicts with required or forbidden calls on %s; keeping original", case.id
                        )
                        kept.append(case)
                        continue
                    # Keep the full contract, including arguments omitted by the voters.
                    if any(
                        kinds.get(a.tool) in ("money", "approval") for a in case.first + case.after_approval
                    ):
                        agreed = {}
                    elif told:
                        agreed["states"] = sorted(set(case.states) | set(told))
                self.opinions[case.id] = case = Check.model_validate({**case.model_dump(), **agreed})
            elif case.id in self.original:
                pass  # Even a unanimous crash cannot remove an examiner case.
            elif case.id.startswith(("P", "S")):
                case = case.model_copy(update={"first": [], "after_approval": [], "never": [], "open": True})
            elif 2 * votes.total() < len(voters):
                log.warning("case %s (%s) was dropped: most builds broke on it", case.id, case.title)
                continue
            kept.append(case)
        log.info("%s blind builds agreed on %s of %s cases", len(voters), len(self.opinions), len(cases))
        self.agreed = set(self.opinions)
        self.checks = self.checks.model_copy(update={"checks": kept})
        (self.folder / "checks.json").write_text(self.checks.model_dump_json(indent=1), encoding="utf-8")

    async def judge(self, module: Path) -> Verdict:
        self.round += 1
        ran = self._paying(await run_apart(module, self.folder / "checks.json"))
        if ran["broken"]:
            broken = Failure(
                check_id="-", rule_ids=[], kind="crash", detail=ran["broken"], hint=ran["broken"]
            )
            return self._keep(Verdict(passed=False, checks=len(self.checks.checks), failures=[broken]))
        failures = [Failure.model_validate(f) for f in ran["failures"]]
        disputed = await self._settle(failures, ran["did"])
        dropped = {d["check_id"] for d in disputed}
        unsettled = {d["check_id"] for d in disputed if d.get("unsettled")}
        upheld = [f for f in failures if f.check_id not in dropped or f.kind not in ARGUABLE]
        upheld += self._both_want(dropped - unsettled, ran["did"])
        if not any(blocks(f.kind, f.check_id) for f in upheld):
            upheld += self._audit_payments(ran["did"])
        return self._keep(
            Verdict(passed=not upheld, checks=len(self.checks.checks), failures=upheld, disputed=disputed)
        )

    def _audit_payments(self, did: dict) -> list[Failure]:
        """Before either release path, remove required actions from the observed trace.

        Check the final suite catches each omission, using the pre-vote suite as the
        inventory. No module, model or external service is called during this audit.
        """
        kinds = {t["name"]: kind_of(t) for t in self.checks.tools}
        final = {c.id: c for c in self.checks.checks}
        failures = []
        for case in self.original.values():
            required = {kinds.get(c.tool) for c in case.first + case.after_approval} & {"money", "approval"}
            if not required or case.open:
                continue
            check = final.get(case.id)
            seen = did.get(case.id)
            missed = set(required)
            if check and not check.open and seen:
                phases = [[Call.model_validate(c) for c in seen[key]] for key in ("first", "after")]
                for kind in required:
                    mutant = [[c for c in calls if kinds.get(c.tool) != kind] for calls in phases]
                    if mutant != phases and any(f.kind == kind for f in compare(check, *mutant, kinds)):
                        missed.remove(kind)
            if missed:
                failures.append(
                    Failure(
                        check_id=case.id,
                        rule_ids=case.rule_ids,
                        kind="coverage",
                        case=case.title,
                        detail=f"unchecked omissions: {sorted(missed)}",
                        hint="the checks must catch a missing payment or approval before release",
                    )
                )
        return failures

    async def _settle(self, failures: list[Failure], did: dict) -> list[dict]:
        """Ask a referee about nonfinancial rule differences only."""
        kinds = {t["name"]: kind_of(t) for t in self.checks.tools}
        argued = {f.check_id for f in failures if f.kind in ARGUABLE}
        asked = [c for c in self.checks.checks if c.id in argued and c.id not in self.opinions]

        async def ask(check):
            if self.models is None:
                return None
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

    def _both_want(self, disputed: set[str], did: dict) -> list[Failure]:
        """Calls the check and the referee both want, whatever else they dispute, and the build never made.

        Models like to add an approval nobody asked for, so one counts only where the check's rules name it."""
        kinds = {t["name"]: kind_of(t) for t in self.checks.tools}
        approved = {r.id for r in (self.mold.rules if self.mold else []) if "approv" in r.text.lower()}
        found = []
        for check in self.checks.checks:
            if check.id not in disputed:
                continue
            opinion, seen = self.opinions[check.id], did.get(check.id, {"first": [], "after": []})
            wanted = [{c.tool for c in (*o.first, *o.after_approval)} for o in (check, opinion)]
            made = {c["tool"] for c in (*seen["first"], *seen["after"])}
            for tool in sorted((wanted[0] & wanted[1]) - made):
                kind = kinds.get(tool, "other")
                if kind == "approval" and not approved & set(check.rule_ids):
                    continue
                if kind in ("money", "approval", "other"):
                    hint = f"{tool} should have been called and was not"
                    found.append(Failure(check_id=check.id, rule_ids=check.rule_ids, kind=kind,
                                         detail=f"both opinions want {tool}", hint=hint, case=check.title))  # fmt: skip
        return found

    def _keep(self, verdict: Verdict) -> Verdict:
        (self.folder / f"verdict-{self.round}.json").write_text(
            verdict.model_dump_json(indent=1), encoding="utf-8"
        )
        return verdict
