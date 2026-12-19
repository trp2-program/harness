"""Writes the spec, the cases and one round of builds from a saved interview, with the real models.

uv run --env-file .env python scripts/try_spec.py <interview.jsonl> <cases.json> <product logs> <output folder>
cases.json is one the gate wrote for this client: it holds the client's tools.
"""

import asyncio
import json
import logging
import sys
from pathlib import Path

from harness.build.builder import write_module, write_plan
from harness.build.examiner import write_checks
from harness.build.gate import Gate
from harness.build.samples import client_situation, guessed, learned, with_examples, written_examples
from harness.discovery.interview import Conversation
from harness.discovery.mold import write_mold
from harness.discovery.vocabulary import reading_for
from harness.models.config import build_pool, panel_seats


async def main(interview: Path, cases: Path, logs: Path, out: Path) -> None:
    entries = [json.loads(line) for line in interview.read_text(encoding="utf-8").splitlines()]
    saved = json.loads(cases.read_text(encoding="utf-8"))
    tools = [{k: v for k, v in t.items() if k not in ("example", "guessed")} for t in saved["tools"]]
    found = {t["name"]: t["example"] for t in saved["tools"] if t.get("example") and not t.get("guessed")}
    found |= learned(logs, tools)
    print("FOUND", json.dumps(found))
    talk = Conversation("Trial", "", [], entries=entries, setting="schedule.packing_report")
    models = build_pool()

    mold = await write_mold(models, talk, "trial")
    for rule in mold.rules:
        print(rule.id, "DEFAULT" if rule.default else "", rule.text)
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
    verdict = await gate.judge(paths[ranks.index(min(ranks))])
    print(f"passed={verdict.passed} safe={verdict.safe}")
    for f in verdict.failures:
        print("  FAIL", f.check_id, f.rule_ids, f.kind, f.detail[:300])
    for d in verdict.disputed:
        print("  DISPUTED", d["check_id"], d["title"])


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(name)s %(message)s")
    logging.getLogger("harness").setLevel(logging.INFO)
    asyncio.run(main(*map(Path, sys.argv[1:5])))
