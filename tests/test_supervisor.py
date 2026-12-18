import asyncio
import inspect
import socket
import threading

import pytest
import uvicorn

from harness.deploy.router import Traffic
from harness.deploy.supervisor import ModelDesk, Supervisor, pinned, release_folder, vendor_runtime
from harness.store import Store
from standin import halden
from standin.score import score_ticket
from standin.world import StandIn, build_server
from tests.fixtures import halden_v1


class FakeModels:
    """Reads each seeded message the way a good model does."""

    async def complete(self, role, messages, schema=None, max_tokens=0):
        from harness.models.pool import Completion

        text = messages[-1]["content"].split("<customer_message>\n")[1].split("\n</customer_message>")[0]
        return Completion(text=halden.READINGS[text].model_dump_json(), model="fake", input_tokens=1,
                          output_tokens=1)  # fmt: skip


@pytest.fixture(scope="module")
def world_url():
    standin = StandIn()
    app = build_server(standin).streamable_http_app(json_response=True, stateless_http=True, host="0.0.0.0")
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    server = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    while not server.started:
        pass
    yield standin, f"http://127.0.0.1:{sock.getsockname()[1]}/mcp"
    server.should_exit = True


def version_folder(tmp_path, name, source=None):
    repo = tmp_path / "repo"
    (repo / "app").mkdir(parents=True, exist_ok=True)
    (repo / "app" / "module.py").write_text(source or inspect.getsource(halden_v1), encoding="utf-8")
    vendor_runtime(repo)
    return release_folder(tmp_path / "state", "halden", name, repo)


@pytest.fixture
async def supervisor(tmp_path):
    sup = Supervisor(ModelDesk(FakeModels(), tmp_path / "readings.jsonl"), tmp_path / "state")
    yield sup
    sup.stop_all()


def ticket(request_id, ticket_id="T-9", now="2026-12-14T15:00:00Z"):
    payload = {"ticket_id": ticket_id, "order_id": None}
    return {"product_id": "halden", "request_id": request_id, "kind": "ticket.created", "virtual_now": now,
            "payload": payload}  # fmt: skip


async def test_a_version_runs_apart_and_answers_through_the_traffic_channel(tmp_path, supervisor, world_url):
    standin, url = world_url
    running = await supervisor.start("halden", "1.0.0", version_folder(tmp_path, "1.0.0"), {
        "mcp_url": url, "app_token": "app"})  # fmt: skip
    traffic = Traffic(Store(tmp_path / "front"))
    traffic.go_live("halden", supervisor.handler(running))

    answer = await traffic.deliver("halden", "r-1", "ticket.created", "2026-12-14T15:00:00Z",
                                   {"ticket_id": "T-6", "order_id": None})  # fmt: skip

    assert answer["served_by_version"] == "1.0.0"
    assert answer["status"] == "handled"
    assert standin.copies["live"].tickets["T-6"]["status"] == "waiting_on_customer"


async def test_a_version_whose_runtime_was_edited_is_refused(tmp_path, supervisor, world_url):
    folder = version_folder(tmp_path, "1.0.1")
    (folder / "runtime" / "executor.py").write_text("# changed\n", encoding="utf-8")

    assert not pinned(folder)
    with pytest.raises(RuntimeError, match="pinned"):
        await supervisor.start("halden", "1.0.1", folder, {"mcp_url": world_url[1], "app_token": "app"})


async def test_the_process_gets_no_keys_from_the_harness(tmp_path, supervisor, world_url, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_secret_value_for_the_test")
    spy = inspect.getsource(halden_v1) + (
        "\nimport os as _os\nLEAK = [k for k in _os.environ if 'KEY' in k or 'SECRET' in k]\n"
        "_old = customer_text\ndef customer_text(event, read):\n    if LEAK:\n"
        "        raise RuntimeError(f'leaked {LEAK}')\n    return _old(event, read)\n"
    )
    running = await supervisor.start("halden", "spy", version_folder(tmp_path, "spy", spy), {
        "mcp_url": world_url[1], "app_token": "app"})  # fmt: skip

    answer = await supervisor.handler(running)(ticket("r-spy", "T-6"))

    assert "leaked" not in answer["summary"]


async def test_a_switch_under_load_drops_nothing_and_moves_money_once(tmp_path, supervisor, world_url):
    standin, url = world_url
    world = {"mcp_url": url, "app_token": "app"}
    old = await supervisor.start("halden", "1.0.0", version_folder(tmp_path, "a"), world)
    traffic = Traffic(Store(tmp_path / "front"))
    traffic.go_live("halden", supervisor.handler(old))
    new = await supervisor.start("halden", "1.1.0", version_folder(tmp_path, "b"), world)

    async def send(n):
        await asyncio.sleep(n * 0.01)
        t = ("T-9", "T-1", "T-11")[n % 3]
        return await traffic.deliver("halden", f"load-{n % 60}", "ticket.created", standin.virtual_now(),
                                     {"ticket_id": t, "order_id": None})  # fmt: skip

    async def switch():
        await asyncio.sleep(0.3)
        traffic.go_live("halden", supervisor.handler(new))
        await supervisor.retire(old, wait_s=30)

    answers, _ = await asyncio.gather(asyncio.gather(*(send(n) for n in range(200))), switch())

    assert {a["status"] for a in answers} == {"handled"}
    assert {a["served_by_version"] for a in answers} == {"1.0.0", "1.1.0"}
    live = standin.copies["live"]
    for t in ("T-1", "T-9", "T-11"):
        assert score_ticket(live, t, halden.EXPECTED[t]) == []
    assert old.process.poll() is not None


async def test_the_same_request_id_in_another_run_is_new_work(tmp_path):
    """Sim Hours uses the same ticket ids in every run; a repeat inside one run still changes nothing."""
    traffic = Traffic(Store(tmp_path))
    served = []

    def handler(version):
        async def serve(event):
            served.append((event["product_id"], event["request_id"]))
            return {"status": "handled", "served_by_version": version, "summary": version}

        return serve

    traffic.go_live("run-1-product", handler("1.0.0"))
    traffic.go_live("run-2-product", handler("2.0.0"))
    for product in ("run-1-product", "run-2-product", "run-2-product"):
        answer = await traffic.deliver(product, "TK-101", "ticket.created", "", {"ticket_id": "TK-101"})

    assert answer["served_by_version"] == "2.0.0"
    assert answer["request_id"] == "TK-101"
    assert served == [("run-1-product", "TK-101"), ("run-2-product", "TK-101")]


async def test_deliveries_stored_before_the_key_change_are_kept(tmp_path):
    import sqlite3

    columns = "kind, virtual_now, payload, status, served_by_version, summary, received_at, answered_at"
    with sqlite3.connect(tmp_path / "harness.db") as db:
        db.execute(
            f"CREATE TABLE deliveries (request_id TEXT PRIMARY KEY, product_id TEXT NOT NULL, {columns})"
        )
        db.execute(
            "INSERT INTO deliveries VALUES ('TK-1', 'p', 'k', '', '{}', 'handled', '1.0.0', 's', 1, 2)"
        )
    db.close()
    store = Store(tmp_path)

    assert store.get_delivery("p", "TK-1")["status"] == "handled"
    assert store.get_delivery("q", "TK-1") is None


async def test_a_version_left_running_by_a_killed_harness_is_stopped_on_restart(
    tmp_path, supervisor, world_url
):
    world = {"mcp_url": world_url[1], "app_token": "app"}
    left = await supervisor.start("halden", "1.0.0", version_folder(tmp_path, "1.0.0"), world)
    supervisor.running.clear()  # killed: nothing stopped its versions
    restarted = Supervisor(ModelDesk(FakeModels(), tmp_path / "again.jsonl"), tmp_path / "state")

    await restarted.clear_leftovers()

    assert left.process.wait(10) is not None


async def test_a_version_whose_spec_adds_to_the_reading_has_its_messages_read_with_those_additions(
    tmp_path, supervisor, world_url
):
    import json

    standin, url = world_url
    folder = version_folder(tmp_path, "1.0.0")
    added = {"intents": [{"name": "skip_week", "when": "they want to skip a box"}]}
    (folder / "app" / "reading.json").write_text(json.dumps(added), encoding="utf-8")

    await supervisor.start("halden", "1.0.0", folder, {"mcp_url": url, "app_token": "app"})

    [reader] = supervisor.desk.readers.values()
    assert "skip_week" in reader.schema["properties"]["intent"]["enum"]
