"""Writes the spec, the cases and the builds from a saved interview, with the real models.

python scripts/try_spec.py <interview.jsonl> <cases.json> <product logs> <output folder> [mold.yaml]
cases.json is one the gate wrote for this client: it holds the client's tools. With a mold, no new spec is written.
"""

import asyncio
import json
import logging
import sys
from pathlib import Path

import yaml

from harness.build.builder import write_module, write_plan
from harness.build.examiner import write_checks
from harness.build.gate import Gate
from harness.build.samples import client_situation, guessed, learned, with_examples, written_examples
from harness.discovery.interview import Conversation
from harness.discovery.mold import Mold, write_mold
from harness.discovery.vocabulary import reading_for
from harness.models.config import build_pool, panel_seats

ROUNDS = 6


async def main(interview: Path, cases: Path, logs: Path, out: Path, spec: Path | None = None) -> None:
    entries = [json.loads(line) for line in interview.read_text(encoding="utf-8").splitlines()]
    saved = json.loads(cases.read_text(encoding="utf-8"))
    tools = [{k: v for k, v in t.items() if k not in ("example", "guessed")} for t in saved["tools"]]
    found = {t["name"]: t["example"] for t in saved["tools"] if t.get("example") and not t.get("guessed")}
    found |= learned(logs, tools)
    print("FOUND", json.dumps(found))
    talk = Conversation("Trial", "", [], entries=entries, setting="schedule.packing_report")
    models = build_pool()

    if spec:
        mold = Mold.model_validate(yaml.safe_load(spec.read_text(encoding="utf-8")))
    else:
        mold = await write_mold(models, talk, "trial")
    for rule in mold.rules:
        print(rule.id, "DEFAULT" if rule.default else "", rule.text)
    if not spec:
        mold.reading = await reading_for(models, mold, tools)
    print("READING", json.dumps(mold.reading))
    written = await written_examples(models, mold, tools, found)
    print("WRITTEN", json.dumps(written))
    tools = guessed(with_examples(tools, found), written)
    situation = await client_situation(models, mold, tools, saved["situation"]["virtual_now"])
    print("SITUATION", json.dumps(situation))
    checks = await write_checks(models, mold, tools, situation=situation)
    for c in checks.checks:
        print(c.id, c.rule_ids, c.title, [x.path for x in c.changes], [x.tool for x in c.first])

    async def build(role: str):
        plan = await write_plan(models, mold, tools, role=role.replace("implement", "plan", 1))
        return await write_module(models, mold, tools, None, [], plan, role=role)

    built = await asyncio.gather(*(build(role) for role in panel_seats()), return_exceptions=True)
    out.mkdir(parents=True, exist_ok=True)
    paths = []
    for i, source in enumerate(s for s in built if isinstance(s, str)):
        paths.append(out / f"build{i}.py")
        paths[-1].write_text(source, encoding="utf-8", newline="\n")
    print("FAILED BUILDS", [str(s)[:200] for s in built if not isinstance(s, str)])
    gate = Gate(models, mold, checks, out / "checks")
    await gate.convene(paths, models=[getattr(s, "model", "") for s in built if isinstance(s, str)])
    ranks = await asyncio.gather(*(gate.rank(p) for p in paths))
    print("RANKS", ranks)
    best = paths[ranks.index(min(ranks))]
    for number in range(1, ROUNDS + 1):
        verdict = await gate.judge(best)
        print(f"round {number}: passed={verdict.passed} safe={verdict.safe}")
        for f in verdict.failures:
            print("  FAIL", f.check_id, f.rule_ids, f.kind, f.detail[:300])
        for d in verdict.disputed:
            print("  DISPUTED", d["check_id"], d["title"])
        if verdict.passed or number == ROUNDS:
            break
        source = best.read_text(encoding="utf-8")
        tries = [write_module(models, mold, tools, source, verdict.hints(mold)) for _ in range(3)]
        fixed = [s for s in await asyncio.gather(*tries, return_exceptions=True) if isinstance(s, str)]
        again = [out / f"round{number + 1}-{i}.py" for i in range(len(fixed))]
        for path, text in zip(again, fixed, strict=True):
            path.write_text(text, encoding="utf-8", newline="\n")
        ranks = await asyncio.gather(*(gate.rank(p) for p in again))
        print("RANKS", ranks)
        if not again:
            break
        best = again[ranks.index(min(ranks))]
    print("DONE, spent", round(models.spent_usd, 3))


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(name)s %(message)s")
    logging.getLogger("harness").setLevel(logging.INFO)
    asyncio.run(main(*map(Path, sys.argv[1:6])))
