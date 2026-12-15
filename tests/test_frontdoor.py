from tests.conftest import SECRET


async def test_describe_answers_contract_v1(frontdoor):
    d = await frontdoor.call("describe")

    assert d["contract_version"] == "1"
    assert d["name"] and d["version"] == "0.1.0"
    assert d["repo_url"].startswith("https://")
    assert d["harnesses"] and d["models"]


async def test_unsigned_call_is_refused(frontdoor):
    payload = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": "describe", "arguments": {}},
    }

    r = await frontdoor.post(payload, secret="not-" + SECRET)

    assert r.status_code == 401


WORLD = {
    "mcp_url": "https://world.test/mcp",
    "factory_token": "f",
    "app_token": "a",
    "expires_at": "2026-12-16T20:00:00Z",
}


def order(order_id="o-1", **extra):
    return {
        "order_id": order_id,
        "run_id": "r-1",
        "kind": "new_product",
        "client_name": "Halden Trail",
        "request_text": "Refund desk",
        "world": WORLD,
        "virtual_now": "2026-12-14T09:00:00Z",
        **extra,
    }


async def test_the_same_order_twice_is_one_order(frontdoor):
    first = await frontdoor.call("submit_order", **order())
    second = await frontdoor.call("submit_order", **order())

    assert first["accepted"] and second["accepted"]
    assert first["product_id"] == second["product_id"]
    status = await frontdoor.call("order_status", order_id="o-1")
    assert status["state"] in {"queued", "discovering", "building", "testing", "deploying", "live", "failed"}


async def test_orders_survive_a_restart(settings):
    from tests.conftest import open_frontdoor

    async with open_frontdoor(settings) as fd:
        placed = await fd.call("submit_order", **order("o-9"))
    async with open_frontdoor(settings) as fd:
        status = await fd.call("order_status", order_id="o-9")

    assert status["order_id"] == "o-9"
    assert placed["product_id"]


def delivery(request_id="d-1", product_id="nope"):
    return {
        "product_id": product_id,
        "request_id": request_id,
        "kind": "ticket.created",
        "virtual_now": "2026-12-14T10:00:00Z",
        "payload": {"ticket_id": "T-1"},
    }


async def test_a_delivery_for_an_unknown_product_is_rejected(frontdoor):
    answer = await frontdoor.call("deliver", **delivery())

    assert answer["request_id"] == "d-1"
    assert answer["status"] == "rejected"


async def test_the_same_request_id_returns_the_first_answer(frontdoor):
    first = await frontdoor.call("deliver", **delivery("d-2"))
    again = await frontdoor.call("deliver", **delivery("d-2", product_id="other"))

    assert again == first


async def retried(frontdoor, tool, arguments):
    call = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": tool, "arguments": arguments},
    }
    answers = [await frontdoor.post(call), await frontdoor.post(call, later_s=20)]
    assert [r.status_code for r in answers] == [200, 200]
    return [r.json()["result"]["structuredContent"] for r in answers]


async def test_a_delivery_retried_with_a_new_signature_gets_the_first_result(frontdoor):
    first, retry = await retried(frontdoor, "deliver", delivery("d-3"))

    assert retry == first


async def test_an_order_retried_with_a_new_signature_gets_the_first_result(frontdoor):
    first, retry = await retried(frontdoor, "submit_order", order("o-3"))

    assert retry == first
