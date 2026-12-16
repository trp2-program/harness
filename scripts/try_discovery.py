"""Questioning and the spec on the stand-in client, with the real free models.

uv run --env-file .env python scripts/try_discovery.py [output folder]
"""

import asyncio
import logging
import sys
import tempfile
from pathlib import Path

import httpx

from harness.models.config import build_pool
from harness.records.ledger import Ledger
from harness.repos.homes import GitRemoteHome
from harness.stages.pipeline import Pipeline
from harness.store import Store
from runtime.world import WorldClient
from standin.world import StandIn, build_server


async def main(out: Path) -> None:
    standin = StandIn()
    app = build_server(standin).streamable_http_app(json_response=True, stateless_http=True, host="0.0.0.0")
    async with app.router.lifespan_context(app):
        http = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://world.test")
        store, pool = Store(out / "state"), build_pool()
        ledger = Ledger(out / "ledger.jsonl")
        world = {"mcp_url": "https://world.test/mcp", "factory_token": "factory"}
        pipeline = Pipeline(
            store,
            pool,
            ledger,
            out,
            GitRemoteHome(str(out / "remotes")),
            connect=lambda w: WorldClient(w["mcp_url"], w["factory_token"], client=http),
        )
        order, _ = store.add_order(
            {
                "order_id": "try-1",
                "run_id": "stand-in",
                "kind": "new_product",
                "product_id": "halden-try",
                "client_name": "Halden Trail",
                "request_text": "",
                "world": world,
            }
        )
        pipeline.start(order)
        await pipeline.settled()
        print("order:", {k: store.get_order("try-1")[k] for k in ("state", "stage", "note")})
        print("questions asked:", len(standin.questions))
        for row in ledger.rows():
            print("ledger:", row)
        print("switches:", pool.switches)
        print("mold:", out / "halden-try" / "mold" / "mold.yaml")


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING)
    asyncio.run(main(Path(sys.argv[1] if len(sys.argv) > 1 else tempfile.mkdtemp())))
