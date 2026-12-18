import asyncio


async def test_describe_answers_contract_v1(frontdoor):
    d = await frontdoor.call("describe")

    assert d["contract_version"] == "1"
    assert d["name"] and d["version"] == "0.1.0"
    assert d["repo_url"].startswith("https://")
    assert d["harnesses"] and d["models"]


async def test_an_oversized_call_is_refused_before_its_signature_is_checked(frontdoor):
    r = await frontdoor.client.post("/mcp", content=b"x" * (2 * 1024 * 1024))

    assert r.status_code == 413


async def test_unsigned_call_is_refused(frontdoor):
    payload = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": "describe", "arguments": {}},
    }

    r = await frontdoor.post(payload, secret="whsec_bm90IHRoZSBrZXk=")

    assert r.status_code == 401


WORLD = {
    "mcp_url": "https://world.test/mcp",
    "factory_token": "f",
    "app_token": "a",
    "webhook_secret": "whsec_YQ==",
    "inbound_url": "https://world.test/hooks",
    "inbound_secret": "whsec_Yg==",
    "expires_at": "2026-12-16T20:00:00+00:00",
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
    later = {**delivery("d-2"), "virtual_now": "2026-12-20T15:00:00Z"}
    again = await frontdoor.call("deliver", **later)

    assert again == first


async def retried(frontdoor, tool, arguments):
    call = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": tool, "arguments": arguments},
    }
    answers = [
        await frontdoor.post(call, webhook_id="msg_again"),
        await frontdoor.post(call, later_s=20, webhook_id="msg_again"),
    ]
    assert [r.status_code for r in answers] == [200, 200]
    return [r.json()["result"]["structuredContent"] for r in answers]


async def test_a_delivery_retried_with_a_new_signature_gets_the_first_result(frontdoor):
    first, retry = await retried(frontdoor, "deliver", delivery("d-3"))

    assert retry == first


async def test_an_order_retried_with_a_new_signature_gets_the_first_result(frontdoor):
    first, retry = await retried(frontdoor, "submit_order", order("o-3"))

    assert retry == first


async def test_the_same_message_arriving_twice_at_once_is_worked_on_once(frontdoor):
    call = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": "deliver", "arguments": delivery("d-4")},
    }
    other = {**call, "params": {"name": "deliver", "arguments": delivery("d-5")}}

    first, repeat = await asyncio.gather(
        frontdoor.post(call, webhook_id="msg_twin"), frontdoor.post(other, webhook_id="msg_twin")
    )

    assert first.content == repeat.content


async def test_fields_with_nothing_to_say_are_left_out(frontdoor):
    await frontdoor.call("submit_order", **order("o-5"))

    status = await frontdoor.call("order_status", order_id="o-5")

    assert status == {"order_id": "o-5", "state": "queued"}


async def test_describe_names_only_models_the_harness_routes_to(frontdoor):
    models = (await frontdoor.call("describe"))["models"]

    assert "openai/gpt-oss-120b" in models
    assert "deepseek/deepseek-v4.1-flash" in models
    assert not any("sonnet" in m or "opus" in m for m in models)
