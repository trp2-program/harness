"""Takes an accepted order through its stages in the background and keeps order_status current."""

import asyncio
import logging
from pathlib import Path

from harness.discovery.interview import Interview
from harness.discovery.mold import write_mold
from harness.records.ledger import Ledger
from harness.repos.git import GitError
from harness.repos.homes import HomeError
from harness.repos.product import ProductRepo
from harness.store import Store
from runtime.world import WorldClient

log = logging.getLogger("harness.pipeline")


def connect_factory(world: dict) -> WorldClient:
    return WorldClient(world["mcp_url"], world["factory_token"], timeout_s=60)


class Pipeline:
    def __init__(self, store: Store, models, ledger: Ledger, workdir: Path, home, connect=connect_factory):
        self.store = store
        self.models = models
        self.ledger = ledger
        self.workdir = workdir
        self.home = home
        self.connect = connect
        self.retry_wait_s = 3.0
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
        self._show(order, state="discovering", stage="discover")
        repo, issue = await self._open_repo(order)
        world = self.connect(order["world"])

        with self.ledger.stage(product_id, "discover", run_id, self.models) as stage:
            record = repo.path / "conversations" / f"{order['order_id']}.jsonl"
            talk = await Interview(world, stage.models, record).run()
        talk.client_name = talk.client_name or order["client_name"] or ""
        talk.brief = talk.brief or order["request_text"] or ""

        self._show(order, stage="mold")
        with self.ledger.stage(product_id, "mold", run_id, self.models) as stage:
            mold = await write_mold(stage.models, talk, product_id)
            mold.save(repo.path / "mold" / "mold.yaml")
            stage.commit = await repo.commit("Add the spec from the client interviews", issue, run_id)
        return mold

    async def _open_repo(self, order: dict) -> tuple[ProductRepo, int]:
        """The product's repo and the issue this order is worked on under."""
        client, request = order["client_name"] or "the client", order["request_text"] or ""
        for attempt in range(4):
            try:
                path = self.workdir / order["product_id"]
                repo = await ProductRepo.open(self.home, order["product_id"], path, f"Built for {client}")
                body = f"Order `{order['order_id']}`, run `{order['run_id']}`.\n\n{request}"
                return repo, await repo.open_issue(f"Build the first version for {client}", body)
            except (HomeError, GitError) as e:
                if attempt == 3:
                    raise
                log.warning("product repo not ready (attempt %d): %s", attempt + 1, e)
                await asyncio.sleep(self.retry_wait_s * 2**attempt)

    def _show(self, order: dict, **fields) -> None:
        self.store.update_order(order["order_id"], **fields)
