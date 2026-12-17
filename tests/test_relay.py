import asyncio
import contextlib

import httpx
import pytest

from harness.app import build_services
from harness.relay import RelayLoop
from runtime.world import WorldClient
from standin.relay import Relay, build_relay_server
from tests.test_frontdoor import delivery, order


@pytest.fixture
async def relay(settings):
    relay = Relay()
    app = build_relay_server(relay).streamable_http_app(
        json_response=True, stateless_http=True, host="0.0.0.0"
    )
    async with app.router.lifespan_context(app):
        http = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://relay.test")
        services = build_services(settings)
        loop = RelayLoop(
            WorldClient("https://relay.test/mcp", "swrelay.v1.x", client=http), services, wait_s=0.2
        )
        task = asyncio.create_task(loop.run())
        relay.services = services
        yield relay
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task


async def test_the_harness_answers_calls_that_come_through_the_relay(relay):
    described = await relay.call("describe")
    placed = await relay.call("submit_order", **order("o-1"))
    status = await relay.call("order_status", order_id="o-1")

    assert described["contract_version"] == "1"
    assert placed["accepted"] is True
    assert status == {"order_id": "o-1", "state": "queued"}
    assert len(relay.acked) == 3


async def test_a_health_item_is_answered_with_the_description(relay):
    reply = await relay.send("health", tool="describe", args={})

    assert reply["output"]["contract_version"] == "1"


async def test_the_same_message_offered_twice_is_answered_the_same_way(relay):
    first = await relay.send("call", message_id="m-x", tool="deliver", args=delivery("d-1"))
    again = await relay.send("call", message_id="m-x", tool="deliver", args=delivery("d-2"))

    assert again == first


async def test_a_call_with_bad_arguments_gets_an_error_and_the_loop_goes_on(relay):
    bad = await relay.send("call", tool="order_status", args={})
    unknown = await relay.send("call", tool="no_such_tool", args={})

    assert bad["error"]["code"] and unknown["error"]["code"]
    assert (await relay.call("describe"))["contract_version"] == "1"


async def test_an_approval_webhook_reaches_the_live_product_of_its_run_once(relay):
    placed = await relay.call("submit_order", **order("o-1"))
    seen = []

    async def live(event):
        seen.append(event)
        return {"status": "handled", "served_by_version": "1.0.0", "summary": "done"}

    relay.services.traffic.go_live(placed["product_id"], live)
    body = {
        "type": "approval.decided",
        "timestamp": "2026-12-14T10:20:00+00:00",
        "data": {"approval_id": "A-1", "decision": "approved"},
    }
    for _ in range(2):
        await relay.send("webhook", run_id="r-1", webhook_id="wh-1", type=body["type"], body=body)

    assert [(e["kind"], e["payload"]["approval_id"]) for e in seen] == [("approval.decided", "A-1")]


async def test_a_webhook_before_anything_is_live_is_refused_so_it_is_sent_again(relay):
    reply = await relay.send(
        "webhook", run_id="r-1", webhook_id="wh-2", type="x", body={"type": "x", "data": {}}
    )

    assert reply["error"]["code"] == "not_live"


async def test_a_webhook_whose_body_is_only_the_data_takes_its_type_from_the_item(relay):
    placed = await relay.call("submit_order", **order("o-1"))
    seen = []

    async def live(event):
        seen.append(event)
        return {"status": "handled", "served_by_version": "1.0.0", "summary": "done"}

    relay.services.traffic.go_live(placed["product_id"], live)
    data = {"approval_id": "A-2", "decision": "approved"}
    await relay.send("webhook", run_id="r-1", webhook_id="wh-3", type="approval.decided", body=data)

    assert [(e["kind"], e["payload"]) for e in seen] == [("approval.decided", data)]


async def test_a_probe_reports_whether_the_runs_product_is_live(relay):
    placed = await relay.call("submit_order", **order("o-1"))
    before = await relay.send("probe", run_id="r-1", request={"method": "GET", "path": "/health"})

    async def live(event):
        return {"status": "handled"}

    relay.services.traffic.go_live(placed["product_id"], live)
    after = await relay.send("probe", run_id="r-1", request={"method": "GET", "path": "/health"})

    assert before["output"]["status"] == 503
    assert after["output"] == {"status": 200, "body": {"status": "ok"}}


async def test_a_reply_that_hangs_is_sent_again(relay):
    relay.hung_replies = 1

    described = await relay.call("describe")

    assert described["contract_version"] == "1"


class FlakyInbox:
    """Fails once in a way nobody planned for, then has nothing to offer."""

    def __init__(self):
        self.polls = 0

    async def call(self, tool, **args):
        await asyncio.sleep(0.01)
        self.polls += 1
        if self.polls == 1:
            raise KeyError("message_id")
        return {"item": None}

    def reset(self):
        pass


async def test_an_unexpected_error_in_a_poll_does_not_stop_polling(settings):
    inbox = FlakyInbox()
    loop = RelayLoop(inbox, build_services(settings), pollers=1, wait_s=0)
    task = asyncio.create_task(loop.run())
    for _ in range(100):
        await asyncio.sleep(0.05)
        if inbox.polls > 2:
            break
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task

    assert inbox.polls > 2
