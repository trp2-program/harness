"""Builds and checks a product from a mold, with the real free models.

uv run --env-file .env python scripts/try_build.py <mold.yaml> <output folder> [rounds]
"""

import asyncio
import sys
import time
from pathlib import Path

import yaml

from harness.build.builder import write_module
from harness.build.examiner import write_checks
from harness.build.gate import Gate
from harness.build.services import service_tools
from harness.discovery.mold import Mold
from harness.models.config import build_pool
from tests.fixtures.halden_checks import tools as halden_tools


async def main(mold_file: str, out: Path, rounds: int) -> None:
    mold = Mold.model_validate(yaml.safe_load(Path(mold_file).read_text(encoding="utf-8")))
    models, tools = build_pool(), service_tools(halden_tools())
    out.mkdir(parents=True, exist_ok=True)

    async def timed(name, work):
        started = time.time()
        result = await work
        print(f"{name}: {time.time() - started:.0f} s", flush=True)
        return result

    source, checks = await asyncio.gather(
        timed("build", write_module(models, mold, tools)), timed("examine", write_checks(models, mold, tools))
    )
    print(len(checks.checks), "checks")
    gate = Gate(models, mold, checks, out / "checks")
    for number in range(1, rounds + 1):
        module = out / f"module_{number}.py"
        module.write_text(source, encoding="utf-8")
        verdict = await timed(f"gate {number}", gate.judge(module))
        print(f"passed={verdict.passed} failures={len(verdict.failures)} disputed={len(verdict.disputed)}")
        for f in verdict.failures:
            print("  FAIL", f.check_id, f.rule_ids, f.kind, f.detail[:230])
        for d in verdict.disputed:
            print(
                "  DISPUTED", d["check_id"], d["title"], "| product agrees:", d["product_agrees_with_second"]
            )
        if verdict.passed or number == rounds:
            break
        source = await timed("fix", write_module(models, mold, tools, source, verdict.hints(mold)))
    for s in models.switches:
        print("switch:", s["role"], s["from"], s["reason"][:140])


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1], Path(sys.argv[2]), int(sys.argv[3]) if len(sys.argv) > 3 else 4))
