"""Has several models build from the same mold and scores each product on the stand-in's cases.

uv run --env-file .env python scripts/compare_builders.py <mold.yaml> <folder> provider/model[@effort] ...
"""

import asyncio
import logging
import os
import sys
import tempfile
import time
from pathlib import Path

import httpx
import yaml

from harness.build.builder import write_module, write_plan
from harness.build.services import service_tools
from harness.discovery.mold import Mold
from harness.models.config import ENV_KEYS, parse_target
from harness.models.pool import ModelPool, Scope
from harness.models.transports import OpenAICompatible
from harness.verify.__main__ import load
from runtime.app import Runtime
from runtime.executor import Services
from runtime.state import RuntimeState
from runtime.world import WorldClient
from standin import halden
from standin.score import score
from standin.world import StandIn, build_server
from tests.fixtures.halden_checks import tools


def pool_of(spec: str, timeout_s: float = 240) -> ModelPool:
    target = parse_target(spec)
    planner = parse_target(os.environ.get("PLANNER", spec))
    key = os.environ[ENV_KEYS[target.provider]].split(",")[0].strip()
    return ModelPool(
        {target.provider: OpenAICompatible(target.provider)},
        [Scope(target.provider, key)],
        {"plan": [planner], "implement": [target]},
        patience_s={"plan": 60, "implement": 60},
        timeout_s={"plan": timeout_s, "implement": timeout_s},
    )


async def score_module(path: Path) -> tuple[int, list[str]]:
    """The stand-in's cases with perfect readings, approvals given."""
    standin = StandIn()
    app = build_server(standin).streamable_http_app(json_response=True, stateless_http=True, host="0.0.0.0")
    async with app.router.lifespan_context(app):
        http = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://world.test")

        async def reader(text):
            return halden.READINGS[text]

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            world = WorldClient("https://world.test/mcp", "app", client=http)
            runtime = Runtime(
                load(path), Services(world, "x"), reader, RuntimeState(Path(folder) / "s.db"), "v"
            )
            event = {"product_id": "x", "virtual_now": standin.virtual_now()}
            errors = []
            for t in halden.EXPECTED:
                payload = {"ticket_id": t, "order_id": None}
                answer = await runtime.deliver(
                    {**event, "request_id": t, "kind": "ticket.created", "payload": payload}
                )
                if answer["status"] == "rejected":
                    errors.append(f"{t} crashed: {answer['summary'][:150]}")
            live = standin.copies["live"]
            for a in list(live.approvals):
                payload = {"approval_id": a, "decision": "approved"}
                await runtime.deliver(
                    {**event, "request_id": a, "kind": "approval.decided", "payload": payload}
                )
            passed, problems = score(live, halden.EXPECTED)
            return passed, errors + problems


async def try_one(spec: str, mold: Mold, out: Path) -> None:
    started, models = time.time(), pool_of(spec)
    path = out / (spec.split("/")[-1].replace(":", "_").replace("@", "_") + f"_{os.getpid()}_{id(models)}.py")
    try:
        plan = await write_plan(models, mold, service_tools(tools())) if PLAN else ""
        path.with_suffix(".plan.md").write_text(plan, encoding="utf-8")
        source = await write_module(models, mold, service_tools(tools()), plan=plan)
        path.write_text(source, encoding="utf-8")
        took = time.time() - started
        passed, problems = await score_module(path)
    except Exception as e:  # noqa: BLE001 - one model failing is a result
        print(f"{spec}: failed after {time.time() - started:.0f} s: {str(e)[:200]}", flush=True)
        for s in models.switches:
            print("   ", s["reason"][:250])
        return
    print(f"{spec}: {passed}/{len(halden.EXPECTED)} cases right, built in {took:.0f} s", flush=True)
    for p in problems:
        print("   ", p[:200])


async def main(mold_file: str, out: Path, specs: list[str]) -> None:
    mold = Mold.model_validate(yaml.safe_load(Path(mold_file).read_text(encoding="utf-8")))
    out.mkdir(parents=True, exist_ok=True)
    await asyncio.gather(*(try_one(s, mold, out) for s in specs))


PLAN = os.environ.get("PLAN", "1") == "1"

if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING)
    asyncio.run(main(sys.argv[1], Path(sys.argv[2]), sys.argv[3:]))
