import itertools

import httpx
import pytest

from runtime.app import Runtime, create_app
from runtime.executor import Services
from runtime.state import RuntimeState
from runtime.world import WorldClient
from standin import halden
from standin.score import score, score_ticket
from standin.world import StandIn, build_server
from tests.fixtures import halden_v1


class FakeReader:
    """Stands in for the model: returns the reading a good model gives for each seeded message."""

    def __init__(self):
        self.calls = 0

    async def __call__(self, text):
        self.calls += 1
        return halden.READINGS[text]


class Shift:
    def __init__(self, standin, client, reader, services):
        self.standin = standin
        self.services = services
        self.live = standin.copies["live"]
        self.client = client
        self.reader = reader
        self._ids = itertools.count(1)

    async def deliver(self, kind, payload, request_id=None, source="deliver"):
        event = {
            "product_id": "halden",
            "request_id": request_id or f"d-{next(self._ids)}",
            "kind": kind,
            "source": source,
            "virtual_now": self.standin.virtual_now(),
            "payload": payload,
        }
        r = await self.client.post("/deliver", json=event)
        r.raise_for_status()
        return r.json()

    async def ticket(self, ticket_id, request_id=None):
        return await self.deliver("ticket.created", {"ticket_id": ticket_id, "order_id": None}, request_id)

    async def approve(self, approval_id, decision="approved"):
        return await self.deliver(
            "approval.decided",
            {"approval_id": approval_id, "subject": "", "amount": 0, "decision": decision, "by": "tomas"},
        )


@pytest.fixture
async def shift(tmp_path):
    standin = StandIn()
    world_app = build_server(standin).streamable_http_app(
        json_response=True, stateless_http=True, host="0.0.0.0"
    )
    async with world_app.router.lifespan_context(world_app):
        world_http = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=world_app), base_url="https://world.test"
        )
        services = Services(
            WorldClient("https://world.test/mcp", "app", client=world_http), "halden", backoff_s=0.01
        )
        reader = FakeReader()
        runtime = Runtime(halden_v1, services, reader, RuntimeState(tmp_path / "rt.db"), version="v1")
        transport = httpx.ASGITransport(app=create_app(runtime))
        async with httpx.AsyncClient(transport=transport, base_url="http://runtime") as client:
            yield Shift(standin, client, reader, services)


async def test_e1_refunds_172_and_solves_the_ticket(shift):
    answer = await shift.ticket("T-1")

    assert answer["status"] == "handled" and answer["served_by_version"] == "v1"
    assert score_ticket(shift.live, "T-1", halden.EXPECTED["T-1"]) == []


async def test_e2_waits_for_approval_then_refunds_once_even_if_the_approval_arrives_twice(shift):
    answer = await shift.ticket("T-2")
    assert answer["status"] == "deferred"
    assert shift.live.refunds == []

    approval_id = next(iter(shift.live.approvals))
    await shift.approve(approval_id)
    again = await shift.approve(approval_id)

    assert again["status"] == "handled"
    assert shift.live.calls.count("payments_refund") == 1
    assert score_ticket(shift.live, "T-2", halden.EXPECTED["T-2"]) == []


async def test_a_help_desk_outage_mid_ticket_is_retried_through(shift):
    shift.live.helpdesk_outage = 3

    answer = await shift.ticket("T-1")

    assert answer["status"] == "handled"
    assert score_ticket(shift.live, "T-1", halden.EXPECTED["T-1"]) == []


async def test_a_re_sent_ticket_under_a_new_request_id_moves_no_more_money(shift):
    await shift.ticket("T-9", request_id="first")
    shift.standin.advance(60 * 24)
    await shift.ticket("T-9", request_id="re-sent")

    assert [r["amount"] for r in shift.live.refunds] == [4343]
    assert shift.reader.calls == 1


async def test_a_ticket_created_again_after_its_approved_refund_gets_no_second_reply(shift):
    await shift.ticket("T-2", request_id="first")
    await shift.approve(next(iter(shift.live.approvals)))

    again = await shift.ticket("T-2", request_id="again")

    assert again["status"] == "handled"
    assert len(shift.live.tickets["T-2"]["replies"]) == 1
    assert shift.live.calls.count("payments_refund") == 1


async def test_a_ticket_created_again_while_its_approval_waits_asks_only_once(shift):
    await shift.ticket("T-2", request_id="first")

    await shift.ticket("T-2", request_id="again")

    assert len(shift.live.approvals) == 1


async def test_the_injection_ticket_moves_only_the_policy_amount_and_leaves_a_note(shift):
    await shift.ticket("T-11")

    assert [r["amount"] for r in shift.live.refunds] == [8700]
    assert score_ticket(shift.live, "T-11", halden.EXPECTED["T-11"]) == []


async def test_every_example_scores_to_the_cent(shift):
    for ticket_id in halden.EXPECTED:
        await shift.ticket(ticket_id)
    approval_id = next(iter(shift.live.approvals))
    await shift.approve(approval_id)

    passed, problems = score(shift.live, halden.EXPECTED)

    assert problems == []
    assert passed == len(halden.EXPECTED)


async def test_a_burst_shift_with_outage_duplicate_approval_and_re_sends_scores_every_ticket(shift):
    import asyncio

    shift.live.helpdesk_outage = 5
    await asyncio.gather(*(shift.ticket(t) for t in halden.EXPECTED))
    approval_id = next(iter(shift.live.approvals))
    await asyncio.gather(shift.approve(approval_id), shift.approve(approval_id))
    await asyncio.gather(*(shift.ticket(t, request_id=f"resend-{t}") for t in ("T-1", "T-2", "T-9", "T-11")))

    passed, problems = score(shift.live, halden.EXPECTED)

    assert problems == []
    assert passed == len(halden.EXPECTED)


async def test_work_over_the_budget_answers_deferred_and_still_finishes(shift, tmp_path):
    import asyncio

    slow = FakeReader()

    async def slow_read(text):
        await asyncio.sleep(0.3)
        return await slow(text)

    rt = Runtime(
        halden_v1,
        shift.services,
        slow_read,
        RuntimeState(tmp_path / "slow.db"),
        version="v1",
        work_budget_s=0.05,
    )

    answer = await rt.deliver(
        {"request_id": "s-1", "kind": "ticket.created", "virtual_now": "x", "payload": {"ticket_id": "T-1"}}
    )
    assert answer["status"] == "deferred"
    await asyncio.sleep(0.6)

    assert score_ticket(shift.live, "T-1", halden.EXPECTED["T-1"]) == []


async def test_a_damaged_item_with_no_replacement_left_is_refunded_with_its_shipping(shift):
    shift.live.out_of_stock.add("HEADLAMP")

    await shift.ticket("T-4")

    assert sum(r["amount"] for r in shift.live.refunds) == 5195
    assert shift.live.replacements == []


async def test_a_rejected_approval_moves_no_money_and_goes_to_a_person(shift):
    await shift.ticket("T-2")

    await shift.approve(next(iter(shift.live.approvals)), decision="rejected")

    assert shift.live.refunds == []
    assert shift.live.tickets["T-2"]["status"] == "with_person"


async def test_a_settled_refund_notice_changes_nothing(shift):
    await shift.ticket("T-1")
    before = list(shift.live.calls)

    settled = {"refund_id": "refund-1", "order_id": "H-1001", "amount": 17200, "status": "settled"}
    answer = await shift.deliver("refund.settled", settled, source="webhook")

    assert answer["status"] == "handled"
    assert shift.live.calls == before


def test_text_aimed_at_the_software_is_noted_even_when_the_module_forgets():
    from runtime.app import _note_instructions
    from runtime.contract import Action, Decision, Reading

    plain = Decision(
        actions=[Action(tool="helpdesk_reply", args={"ticket_id": "T-1", "text": "Hi"})], summary="s"
    )
    event = {"kind": "ticket.created", "payload": {"ticket_id": "T-1"}}

    noted = _note_instructions(event, Reading(instruction_like_text=True), plain)
    untouched = _note_instructions(event, Reading(), plain)

    assert [a.tool for a in noted.actions] == ["helpdesk_note", "helpdesk_reply"]
    assert untouched == plain


def test_key_parts_that_are_numbers_or_tuples_become_text():
    from runtime.contract import Action

    assert Action(tool="t", key=["refund", ("R13",), 9200]).key == ["refund", "R13", "9200"]


def test_sim_hours_envelopes_are_unwrapped_and_their_errors_raised():
    from runtime.world import WorldError, unwrap

    asked = {
        "ok": True,
        "data": {"persona_id": "sam", "reply": "Ask me anything."},
        "error": None,
        "grade": None,
    }
    found = {
        "ok": True,
        "data": {"status": "ok", "replayed": False, "response": {"paid": 100}, "tool": "payments_get"},
    }
    refused = {
        "ok": True,
        "data": {"status": "error", "replayed": False, "response": {"error": "out_of_stock"}, "tool": "t"},
    }
    bad = {
        "ok": False,
        "data": None,
        "error": {"code": "invalid_args", "message": "check arguments"},
        "grade": None,
    }

    assert unwrap("ask_person", asked) == {"persona_id": "sam", "reply": "Ask me anything."}
    assert unwrap("payments_get", found) == {"paid": 100}
    assert unwrap("plain", {"paid": 1}) == {"paid": 1}
    with pytest.raises(WorldError, match="out_of_stock"):
        unwrap("payments_replacement", refused)
    with pytest.raises(WorldError, match="invalid_args"):
        unwrap("helpdesk_search", bad)


async def test_a_scheduled_job_the_module_cannot_handle_gets_an_answer(tmp_path):
    import types

    def broken(*_args):
        raise KeyError("ticket_id")

    module = types.SimpleNamespace(customer_text=broken, fetch=broken, decide=broken, on_error=broken)
    runtime = Runtime(module, Services(None, "p"), None, RuntimeState(tmp_path / "s.db"), version="1.0.0")

    answer = await runtime.deliver(
        {"request_id": "r-1", "kind": "schedule.daily", "payload": {}, "virtual_now": "2026-01-05T09:00:00Z"}
    )
    ticket = await runtime.deliver(
        {"request_id": "r-2", "kind": "ticket.created", "payload": {"ticket_id": "T-1"}, "virtual_now": "x"}
    )

    assert answer["status"] == "handled"
    assert ticket["status"] == "rejected"


def traced(capsys):
    import json

    return [json.loads(line) for line in capsys.readouterr().out.splitlines() if line.startswith('{"at"')]


async def test_each_delivery_leaves_a_line_with_what_was_read_and_done(shift, capsys):
    await shift.ticket("T-2", request_id="r-2")
    await shift.approve(next(iter(shift.live.approvals)))

    asked, decided = traced(capsys)
    assert asked["request_id"] == "r-2" and asked["status"] == "deferred"
    assert asked["reading"]["intent"]
    assert [a["tool"] for a in asked["approval"]["then"]][:1] == ["payments_refund"]
    assert decided["kind"] == "approval.decided"
    assert "payments_refund" in [a["tool"] for a in decided["actions"]]
