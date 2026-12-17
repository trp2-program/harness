import json

from harness.records.export import export_records
from harness.store import Store

WORLD = {"mcp_url": "https://world.test/mcp", "factory_token": "t", "app_token": "a", "expires_at": "x"}


def a_run(tmp_path):
    store = Store(tmp_path / "state")
    store.add_order({"order_id": "o1", "run_id": "run-1", "kind": "new_product", "product_id": "shop-1",
                     "client_name": "Halden", "request_text": "x", "world": WORLD})  # fmt: skip
    for n, status in enumerate(["answered", "deferred"]):
        store.add_delivery({"request_id": f"r{n}", "product_id": "shop-1", "kind": "ticket.received",
                            "virtual_now": None, "payload": {"n": n}, "status": status,
                            "served_by_version": "1.0.0", "summary": "ok",
                            "received_at": n, "answered_at": n})  # fmt: skip
    store.add_release({"product_id": "shop-1", "version": "1.0.0", "order_id": "o1", "run_id": "run-1",
                       "commit_sha": "abc123", "repo_url": "https://git.test/shop-1.git", "folder": "f",
                       "world": WORLD})  # fmt: skip
    ledger = tmp_path / "state" / "ledger.jsonl"
    stages = [{"product": "shop-1", "run_id": "run-1"}, {"product": "other", "run_id": "run-0"}]
    ledger.write_text("".join(json.dumps(s) + "\n" for s in stages))
    talk = tmp_path / "work" / "shop-1" / "conversations"
    talk.mkdir(parents=True)
    (talk / "o1.jsonl").write_text('{"role": "user"}\n')
    return store, ledger


def test_each_run_gets_its_deliveries_ledger_conversations_and_releases(tmp_path):
    store, ledger = a_run(tmp_path)

    export_records(store, ledger, tmp_path / "work", tmp_path / "out")

    out = tmp_path / "out"
    deliveries = [json.loads(line) for line in (out / "deliveries" / "run-1.jsonl").read_text().splitlines()]
    assert [d["request_id"] for d in deliveries] == ["r0", "r1"]
    assert deliveries[0]["payload"] == {"n": 0}
    stages = (out / "ledger" / "run-1.jsonl").read_text().splitlines()
    assert [json.loads(x)["product"] for x in stages] == ["shop-1"]
    assert (out / "ledger" / "run-0.jsonl").exists()
    assert (out / "conversations" / "shop-1" / "o1.jsonl").exists()
    assert "abc123" in (out / "RELEASES.md").read_text()


def test_a_second_export_replaces_the_first(tmp_path):
    store, ledger = a_run(tmp_path)
    export_records(store, ledger, tmp_path / "work", tmp_path / "out")
    store.add_delivery({"request_id": "r9", "product_id": "shop-1", "kind": "ticket.received",
                        "virtual_now": None, "payload": {}, "status": "answered",
                        "served_by_version": "1.0.0", "summary": "ok",
                        "received_at": 9, "answered_at": 9})  # fmt: skip

    export_records(store, ledger, tmp_path / "work", tmp_path / "out")

    assert len((tmp_path / "out" / "deliveries" / "run-1.jsonl").read_text().splitlines()) == 3
