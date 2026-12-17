import anyio
import pytest

from harness.records.publish import RecordsRepo
from harness.repos.git import git
from harness.repos.homes import GitRemoteHome
from harness.store import Store

pytestmark = pytest.mark.anyio


async def test_the_records_reach_the_git_remote_each_time_they_are_published(tmp_path):
    store = Store(tmp_path / "state")
    store.add_order({"order_id": "o1", "run_id": "run-1", "kind": "new_product", "product_id": "shop-1",
                     "client_name": "c", "request_text": "x", "world": {}})  # fmt: skip
    remote = tmp_path / "remote"
    records = RecordsRepo(store, tmp_path / "state" / "ledger.jsonl", tmp_path / "work",
                          GitRemoteHome(str(remote)), tmp_path / "records")  # fmt: skip

    await records.publish("run-1", "the release of shop-1 1.0.0")
    store.add_delivery({"request_id": "r1", "product_id": "shop-1", "kind": "ticket.received",
                        "virtual_now": None, "payload": {}, "status": "answered",
                        "served_by_version": "1.0.0", "summary": "ok",
                        "received_at": 1, "answered_at": 1})  # fmt: skip
    await records.publish("run-1", "the shutdown")

    log = await git(remote / "harness-records.git", "log", "--format=%s", "main")
    shown = await git(remote / "harness-records.git", "show", "main:deliveries/run-1.jsonl")
    assert log.splitlines() == [
        "Record the shutdown (run run-1)",
        "Record the release of shop-1 1.0.0 (run run-1)",
    ]
    assert '"request_id": "r1"' in shown


async def test_publishes_at_the_same_moment_do_not_collide(tmp_path):
    store = Store(tmp_path / "state")
    records = RecordsRepo(store, tmp_path / "ledger.jsonl", tmp_path / "work",
                          GitRemoteHome(str(tmp_path / "remote")), tmp_path / "records")  # fmt: skip

    async with anyio.create_task_group() as tg:
        for n in range(3):
            tg.start_soon(records.publish, "run-1", f"release {n}")

    assert await records.publish("run-1", "the shutdown")
