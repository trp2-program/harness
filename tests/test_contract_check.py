"""The rules Sim Hours' Check contract runs over the relay, including its unreachable world."""

from tests.test_frontdoor import WORLD, delivery, order
from tests.test_relay import relay  # noqa: F401

SYNTHETIC = {**WORLD, "mcp_url": "synthetic://contract-check"}


def contract_order(order_id, **extra):
    return {**order(order_id), "world": SYNTHETIC, **extra}


async def test_health_answers_contract_version_1(relay):  # noqa: F811
    assert (await relay.send("health", tool="describe", args={}))["output"]["contract_version"] == "1"


async def test_an_order_and_its_change_are_accepted_once_each_for_one_product(relay):  # noqa: F811
    first = await relay.call("submit_order", **contract_order("o-1"))
    again = await relay.call("submit_order", **contract_order("o-1"))
    change = contract_order("o-2", kind="change", product_id=first["product_id"])
    changed = await relay.call("submit_order", **change)

    assert first == again
    assert first["accepted"] is True
    assert changed == await relay.call("submit_order", **change)
    assert changed["product_id"] == first["product_id"]


async def test_a_change_that_names_no_product_is_accepted_for_the_runs_product(relay):  # noqa: F811
    first = await relay.call("submit_order", **contract_order("o-1"))
    changed = await relay.call("submit_order", **contract_order("o-2", kind="change", product_id=None))

    assert changed["product_id"] == first["product_id"]


async def test_the_same_delivery_twice_gets_the_same_answer(relay):  # noqa: F811
    first = await relay.call("deliver", **delivery("d-1"))

    assert first["request_id"] == "d-1"
    assert first["status"] in ("handled", "deferred", "rejected")
    assert first == await relay.call("deliver", **delivery("d-1"))


async def test_status_of_a_known_and_an_unknown_order(relay):  # noqa: F811
    await relay.call("submit_order", **contract_order("o-1"))
    states = {"queued", "discovering", "building", "testing", "deploying", "live", "failed"}

    assert (await relay.call("order_status", order_id="o-1"))["state"] in states
    assert (await relay.call("order_status", order_id="nope"))["state"] in states
