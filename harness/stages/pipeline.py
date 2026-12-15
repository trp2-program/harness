"""Takes an accepted order through its stages in the background and keeps order_status current."""

import asyncio
import logging
from pathlib import Path

from harness.discovery.interview import Interview
from harness.discovery.mold import write_mold
from harness.records.ledger import Ledger
from harness.store import Store
from runtime.world import WorldClient

log = logging.getLogger("harness.pipeline")


def connect_factory(world: dict) -> WorldClient:
    return WorldClient(world["mcp_url"], world["factory_token"], timeout_s=60)


class Pipeline:
    def __init__(self, store: Store, models, ledger: Ledger, workdir: Path, connect=connect_factory):
        self.store = store
        self.models = models
        self.ledger = ledger
        self.workdir = workdir
        self.connect = connect
        self._running: set[asyncio.Task] = set()

    def start(self, order: dict) -> None:
        if not order["world"]["mcp_url"].startswith("https://"):
            log.info("order %s has no real world (contract check); not worked on", order["order_id"])
            return
        if order["kind"] != "new_product":
            self._show(order, note="change orders are not built yet")
            return
        task = asyncio.get_running_loop().create_task(self._work(order))
        self._running.add(task)
        task.add_done_callback(self._running.discard)

    async def settled(self) -> None:
        while self._running:
            await asyncio.gather(*self._running)

    async def _work(self, order: dict) -> None:
        try:
            mold = await self._specify(order)
            self._show(
                order,
                state="building",
                stage="plan",
                note=f"spec ready: {len(mold.rules)} rules, {sum(r.default for r in mold.rules)} assumed, "
                f"{len(mold.findings)} findings; building is not available yet",
            )
        except Exception as e:  # noqa: BLE001 - shown in order_status; other orders go on
            log.exception("order %s failed", order["order_id"])
            self._show(order, state="failed", note=f"{type(e).__name__}: {str(e)[:300]}")

    async def _specify(self, order: dict):
        product_id, run_id = order["product_id"], order["run_id"]
        product = self.workdir / product_id
        world = self.connect(order["world"])

        self._show(order, state="discovering", stage="discover")
        with self.ledger.stage(product_id, "discover", run_id, self.models) as stage:
            record = product / "conversations" / f"{order['order_id']}.jsonl"
            talk = await Interview(world, stage.models, record).run()
        talk.client_name = talk.client_name or order["client_name"] or ""
        talk.brief = talk.brief or order["request_text"] or ""

        self._show(order, stage="mold")
        with self.ledger.stage(product_id, "mold", run_id, self.models) as stage:
            mold = await write_mold(stage.models, talk, product_id)
            mold.save(product / "mold" / "mold.yaml")
        return mold

    def _show(self, order: dict, **fields) -> None:
        self.store.update_order(order["order_id"], **fields)
