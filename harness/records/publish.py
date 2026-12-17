"""In the sandbox the records leave with the run: pushed to harness-records on its git remote (D18)."""

import asyncio
import logging
from pathlib import Path

from harness.records.export import export_records
from harness.repos.product import ProductRepo
from harness.store import Store

log = logging.getLogger("harness.records")


class RecordsRepo:
    def __init__(self, store: Store, ledger_path: Path, workdir: Path, home, path: Path):
        self.store, self.ledger_path, self.workdir, self.home, self.path = (
            store,
            ledger_path,
            workdir,
            home,
            path,
        )
        self._lock = asyncio.Lock()

    async def publish(self, run_id: str, why: str) -> bool:
        async with self._lock:
            try:
                repo = await ProductRepo.open(
                    self.home, "harness-records", self.path, "The harness's records"
                )
                export_records(self.store, self.ledger_path, self.workdir, repo.path)
                await repo.commit(f"Record {why}", None, run_id)
                log.info("records pushed after %s: %s", why, repo.pushed)
                return repo.pushed
            except Exception:
                log.exception("records not pushed after %s", why)
                return False
