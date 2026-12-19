"""Writes the spec, the reading, example answers and cases from a saved interview, with the real models.

uv run --env-file .env python scripts/try_spec.py <interview.jsonl> <cases.json with the client's tools>
"""

import asyncio
import json
import logging
import sys
from pathlib import Path

from harness.build.examiner import write_checks
from harness.build.samples import client_situation, guessed, with_examples, written_examples
from harness.discovery.interview import Conversation
from harness.discovery.mold import write_mold
from harness.discovery.vocabulary import reading_for
from harness.models.config import build_pool


async def main(interview: Path, cases: Path) -> None:
    entries = [json.loads(line) for line in interview.read_text(encoding="utf-8").splitlines()]
    saved = json.loads(cases.read_text(encoding="utf-8"))
    tools = [{k: v for k, v in t.items() if k not in ("example", "guessed")} for t in saved["tools"]]
    found = {t["name"]: t["example"] for t in saved["tools"] if t.get("example") and not t.get("guessed")}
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
    for c in (await write_checks(models, mold, tools, situation=situation)).checks:
        print(c.id, c.rule_ids, c.title, [x.path for x in c.changes], [x.tool for x in c.first])


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(name)s %(message)s")
    logging.getLogger("harness").setLevel(logging.INFO)
    asyncio.run(main(Path(sys.argv[1]), Path(sys.argv[2])))
