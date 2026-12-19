"""What an unseen client's services and times need from the harness (E11)."""

import json
from types import SimpleNamespace

import pytest

from harness.build.examiner import _args, _change, _item_named, _path, _value
from harness.build.guard import unknown_tools
from harness.build.samples import (
    guessed,
    known_answers,
    learned,
    line_cases,
    probe,
    said_in_full,
    wish_cases,
    within_reading,
    written_examples,
)
from harness.build.services import as_text
from harness.discovery.mold import Mold
from harness.models.pool import Completion
from harness.verify.checks import Check, FakeWorld, situation_for
from runtime.contract import Reading
from runtime.executor import Services, shape
from runtime.helpers import (
    asked_for,
    asked_price,
    cents,
    count_said,
    find,
    first_found,
    flat,
    line_of,
    moment,
    next_weekly,
    week_of,
)
from runtime.world import WorldError


def test_a_weekly_cutoff_is_found_in_the_shops_own_time():
    sunday_evening = moment("2026-03-08T18:30:00Z")

    assert next_weekly("sun 18:00", "Europe/Dublin", sunday_evening) == moment("2026-03-15T18:00:00Z")
    assert next_weekly("tue 18:00", "Europe/Dublin", sunday_evening) == moment("2026-03-10T18:00:00Z")
    assert next_weekly("sun 18:30", "Europe/Dublin", sunday_evening) == sunday_evening


def test_a_local_time_without_an_offset_compares_with_one_that_has_it():
    assert moment("2026-07-01T10:00:00", "Europe/Dublin") == moment("2026-07-01T09:00:00Z")


def test_a_record_inside_one_key_reads_like_a_plain_one():
    assert flat({"order": {"id": "o-1", "total": 5}})["total"] == 5
    assert flat({"id": "o-1", "total": 5})["total"] == 5
    assert flat({"order_id": "o-1", "order": {"total": 5}}) == {
        "order_id": "o-1",
        "total": 5,
        "order": {"total": 5},
    }


def test_a_reading_without_an_intent_is_other():
    assert Reading(intent=None).intent == "other"


def test_the_starting_reading_names_every_detail_a_case_may_set():
    mold = Mold.model_construct(reading={"claims": [], "details": [{"name": "week"}, {"name": "meal"}]})

    assert within_reading({"details": {"week": "2026-03-09"}}, mold)["details"] == {
        "week": "2026-03-09",
        "meal": None,
    }


class Searchable:
    async def call(self, tool, **arguments):
        assert tool == "orders_search"
        return {"order_ids": []}


def _read(name, *needed):
    schema = {"properties": {a: {"type": "string"} for a in needed}, "required": list(needed)}
    return {"name": name, "description": "", "inputSchema": schema}


async def test_a_search_is_probed_without_a_known_customer():
    tools = [_read("orders_search", "customer"), _read("orders_get", "order_id")]

    assert await probe(Searchable(), tools, "2026-03-08") == {"orders_search": {"order_ids": []}}


def test_builders_are_told_which_answers_are_guesses():
    tools = guessed([_read("orders_get", "order_id")], {"orders_get": {"total": 5}})

    assert "GUESSED" in as_text(tools)
    assert "GUESSED" not in as_text([_read("orders_get", "order_id")])


def test_an_id_is_found_wherever_a_service_puts_it():
    assert find("subscription_id", {"order": {"total": 5, "subscription_id": "s-1"}}) == "s-1"
    assert find("subscription_id", {"order": {"subscription": "s-1"}}) == "s-1"
    assert find("subscription_id", {"a": 1}, {"orders": [{"subscription": {"id": "s-1"}}]}) == "s-1"
    assert find("subscription_id", {"order": {"total": 5}}) is None


class Live:
    async def list_tools(self):
        return [{**_read("orders_get", "order_id"), "description": "One order."}]

    async def call(self, tool, **arguments):
        return {"order": {"customer": "Ann", "total": 4599, "delivered_at": "2026-03-07T10:00:00"}}


async def test_the_next_build_knows_what_a_running_product_was_answered(tmp_path, capsys):
    await Services(Live(), "shop").read("orders_get", order_id="o-1")
    said = capsys.readouterr().out
    log = tmp_path / "shop" / "1.0.0.log"
    log.parent.mkdir()
    log.write_text(said, encoding="utf-8")

    known = learned(tmp_path, await Live().list_tools())

    order = {"customer": "Aaa", "total": 1, "delivered_at": "2026-03-07T10:00:00"}
    assert known == {"orders_get": {"order": order}}
    assert "Ann" not in said and "4599" not in said
    assert learned(tmp_path, [{**_read("orders_get", "order_id"), "description": "Another order."}]) == {}


class Forgetful:
    """Answers with no examples the first times it is asked."""

    def __init__(self, empty: int):
        self.empty = empty

    async def complete(self, role, messages, schema=None, max_tokens=None):
        self.empty -= 1
        found = [] if self.empty >= 0 else [{"tool": "orders_get", "answer_json": json.dumps({"total": 5})}]
        return Completion(text=json.dumps({"examples": found}), model="m", input_tokens=1, output_tokens=1)


async def test_a_forgotten_example_is_asked_for_again_and_never_left_empty():
    mold = Mold.model_construct(
        client_name="Shop",
        brief="",
        rules=[],
        money=[],
        services=[],
        decisions=[],
        success=[],
        findings=[],
        reading=None,
    )
    tools = [_read("orders_get", "order_id")]

    assert await written_examples(Forgetful(2), mold, tools, {}) == {"orders_get": {"total": 5}}
    with pytest.raises(RuntimeError, match="orders_get"):
        await written_examples(Forgetful(9), mold, tools, {})


def test_a_case_may_set_the_time_as_the_modules_see_it():
    assert _path("event.virtual_now", {"reads": {}}) == "virtual_now"


def test_a_logged_shape_shows_the_form_of_an_id_and_no_name():
    answer = {
        "id": "LKO-12",
        "customer": "office-hart",
        "kind": "meal",
        "price": "12.50",
        "address": "4 Quay Road",
    }

    assert shape(answer) == {
        "id": "AAA-99",
        "customer": "aaaaaa-aaaa",
        "kind": "meal",
        "price": "99.99",
        "address": "text",
    }


def test_each_possible_id_is_tried_until_the_service_knows_one():
    def read(tool, subscription_id):
        if subscription_id != "c-1":
            raise WorldError("subscription_unknown")
        return {"subscription": {"id": "s-1", "customer": subscription_id}}

    assert first_found(read, "get", "subscription_id", None, "o-1", "c-1")["subscription_id"] == "s-1"
    assert first_found(read, "get", "subscription_id", "o-1") is None


def test_prices_written_as_text_become_cents():
    assert [cents(p) for p in (1250, "12.50", "€12.5", "12", "free", None)] == [
        1250,
        1250,
        1250,
        1200,
        None,
        None,
    ]


def test_weeks_are_counted_from_the_moment_of_the_event():
    sunday = moment("2026-03-08T18:00:00Z")

    assert week_of(sunday) == "2026-W10"
    assert week_of(sunday, 1) == "2026-W11"
    assert week_of(moment("2026-12-31T10:00:00Z"), 1) == "2027-W01"


def test_the_starting_case_is_told_its_weekday_and_week():
    assert said_in_full("2026-03-08T18:00:00Z") == "Sunday 2026-03-08 18:00 UTC, in week 2026-W10"


def test_a_field_of_the_reading_is_found_where_the_examiner_misplaces_it():
    case = {"reads": {}, "reading": {"items": [], "details": {"week": None}, "claims": {}}}

    assert _path('reading.details.get("items")', case) == "reading.items"
    assert _path("reading.details.items[0]", case) == "reading.items.0"
    assert _path("reading.details.week", case) == "reading.details.week"


def test_the_line_a_customer_means_and_how_many_of_it():
    lines = [{"item": "Chicken tagine", "price": "12.50"}, {"item": "Fish pie", "price": "9.00"}]

    assert line_of(["the tagine"], lines) is lines[0]
    assert line_of(["meal"], lines) is None
    assert line_of(["meal"], lines[:1]) is lines[0]
    assert line_of(["meal"], []) is None
    said = (["3 x 12.50"], ["2 meals (at $9.00 each)"], ["two meals"], ["fish pie"], ["$12 curry"])
    assert [count_said(words) for words in said] == [3, 2, 2, 1, 1]


def test_the_stand_in_takes_what_the_services_own_schema_takes():
    schema = {"amount": {"type": "integer", "minimum": 0}, "week": {"type": "string", "minLength": 1}}
    tools = [{"name": "ask", "description": "", "inputSchema": {"properties": schema, "required": []}}]
    world = FakeWorld(tools, {"reads": {}})

    world._validate("ask", {"amount": 0, "week": "2026-W11"})
    with pytest.raises(WorldError, match="0 or more"):
        world._validate("ask", {"amount": -1})
    with pytest.raises(WorldError, match="week is empty"):
        world._validate("ask", {"week": ""})


def test_a_real_answer_wins_over_an_outline_logged_by_an_earlier_version():
    probed = {"cutoffs": {"tue": "sun 18:00"}, "search": {"ids": []}}
    logged = {"cutoffs": {"tue": "aaa 99:99"}, "search": {"ids": ["text"]}, "order": {"total": 1}}

    assert known_answers(probed, logged) == {
        "cutoffs": {"tue": "sun 18:00"},
        "search": {"ids": ["text"]},
        "order": {"total": 1},
    }


def test_a_bare_time_in_a_case_stays_whole():
    assert _value("2026-03-10T18:00:00Z") == "2026-03-10T18:00:00Z"
    assert _value('["a"] as asked') == ["a"]
    assert _value("30000") == 30000


def test_a_read_whose_id_nothing_gives_is_shown_with_its_exact_call():
    plan = {**_read("get_plan", "plan_id"), "example": {"plan": {"status": "active"}}}
    order = {**_read("get_order", "order_id"), "example": {"order": {"id": "o-1"}}}

    assert 'first_found(read, "get_plan", "plan_id", find("plan_id", ticket, order)' in as_text([plan, order])
    order["example"]["order"]["plan_id"] = "p-1"
    assert "first_found(" not in as_text([plan, order])


def test_a_reported_problem_names_its_item_so_the_case_can_be_decided():
    lines = [{"item": "Curry"}, {"item": "Roast Chicken"}]
    base = {"reading": {"items": [], "claims": {}}, "reads": {"orders_get": {"order": {"lines": lines}}}}
    missing = {"path": "reading.claims.missing_parts", "value": True}
    words = {"path": "reads.helpdesk_get_ticket.text", "value": "My roast chicken was missing"}

    def named(*changes):
        case = Check(id="C1", rule_ids=[], title="", changes=list(changes), first=[], after_approval=[])
        return [c.value for c in _item_named(case, base)]

    assert named(missing, words) == [["Roast Chicken"]]
    assert named(missing) == [["Curry"]]
    assert named(missing, {"path": "reading.items", "value": ["pie"]}) == []
    assert named({"path": "reading.intent", "value": "skip"}) == []


def test_a_scrap_of_json_is_no_value():
    with pytest.raises(ValueError, match="not a value"):
        _value("},  2250")


def test_a_module_that_names_a_tool_this_client_lacks_is_sent_back():
    tools = [{"name": "reply"}, {"name": "get_plan"}]
    source = """def f(read):
    read("get_plan", plan_id="1")
    first_found(read, "get_box", "box_id", "1")
    return [Action(tool="reply", args={}, key=[]), Action(tool="note", args={}, key=[])]
"""

    assert [p.split("no tool ")[1].split(";")[0] for p in unknown_tools(source, tools)] == ["get_box", "note"]


def test_a_record_named_like_the_customer_counts_only_when_it_is_theirs():
    plans = {
        "sub-12": {"id": "sub-12", "customer": "cust-12"},
        "sub-13": {"id": "sub-13", "customer": "cust-99"},
    }

    def read(tool, subscription_id):
        if subscription_id not in plans:
            raise WorldError("not_found")
        return {"subscription": plans[subscription_id]}

    assert first_found(read, "get", "subscription_id", "cust-12", "LKO-4")["subscription_id"] == "sub-12"
    assert first_found(read, "get", "subscription_id", "cust-13") is None


def test_each_request_of_this_client_is_a_case_in_the_customers_words():
    mold = SimpleNamespace(reading={"intents": [{"name": "swap_meal", "when": "wants another meal"}]})
    situation = {
        "reading": {
            "intent": "refund",
            "items": [],
            "details": {"meal": None, "week": None, "until_week": None},
        },
        "reads": {"orders_get": {"order": {"lines": [{"item": "Curry"}, {"item": "Stew"}]}}},
    }

    (case,) = wish_cases(mold, situation)

    assert {c.path: c.value for c in case.changes} == {
        "reading.intent": "swap_meal",
        "reading.items": ["Curry"],
        "reading.details.meal": "Stew",
        "reading.details.week": "next week",
        "reading.details.until_week": "three weeks",
    }


@pytest.mark.anyio
async def test_a_merged_ticket_takes_no_reply_and_none_merges_into_itself():
    ids = {
        "type": "object",
        "properties": {k: {"type": "string"} for k in ("ticket_id", "into", "text", "idempotency_key")},
    }
    tools = [
        {"name": n, "description": "", "inputSchema": ids, "annotations": {"readOnlyHint": False}}
        for n in ("helpdesk_merge", "helpdesk_reply")
    ]
    world = FakeWorld(tools, {"reads": {}})

    with pytest.raises(WorldError, match="into itself"):
        await world.call("helpdesk_merge", ticket_id="T-2", into="T-2", idempotency_key="a")
    await world.call("helpdesk_merge", ticket_id="T-2", into="T-1", idempotency_key="b")
    await world.call("helpdesk_reply", ticket_id="T-1", text="hi", idempotency_key="c")
    with pytest.raises(WorldError, match="ticket_merged"):
        await world.call("helpdesk_reply", ticket_id="T-2", text="hi", idempotency_key="d")


def test_what_a_customer_reports_is_priced_by_what_they_mean_and_not_by_the_whole_line():
    curry, bread = {"item": "Curry", "price": "12.50", "qty": 4}, {"item": "Bread", "price": "3.00", "qty": 1}

    assert asked_price(["1 x curry"], [curry, bread]) == 1250
    assert asked_price(["3 x meal"], [curry]) == 3750
    assert asked_price([], [curry]) == 1250
    assert asked_price(["2 x 9.50"], [curry]) == 2500
    assert asked_price(["the whole box"], [curry, bread]) == 5300
    assert asked_price(["curry", "bread"], [curry, bread]) == 1550
    assert asked_price(["two breads"], [curry, bread]) == 300
    assert asked_price([], [curry, bread]) is None
    assert asked_for(["soup"], [curry, bread]) == []


def test_an_order_with_quantities_is_tried_with_one_none_and_all_of_it_reported():
    order = {
        "id": "o-1",
        "total": 900,
        "lines": [{"item": "Curry", "kind": "meal", "price": "9.00", "qty": 1}],
    }
    situation = {
        "reading": {
            "intent": "skip",
            "items": [],
            "claims": {"missing_parts": False},
            "details": {"week": "x"},
        },
        "reads": {
            "orders_get": {"order": order},
            "payments_get": {"paid": 900, "refunded": 5, "remaining": 895},
        },
    }

    cases = line_cases(situation)

    assert [c.changes[-1].value for c in cases] == [["1 x Curry"], [], ["the whole box"]]
    case = situation_for(situation, cases[0].changes)
    assert case["reads"]["orders_get"]["order"]["lines"][0] == {
        **order["lines"][0],
        "price": "10.00",
        "qty": 3,
    }
    assert case["reads"]["payments_get"] == {"paid": 3000, "refunded": 0, "remaining": 3000}
    assert line_cases({"reading": {}, "reads": {}}) == []


def test_a_calls_arguments_are_read_however_the_model_brackets_them():
    asked = {"order_id": "H-1", "amount": 900}

    assert _args('{"order_id": "H-1", "amount": 900}') == asked
    assert _args('order_id": "H-1", "amount": 900}') == asked
    assert _args('order_id="H-1", amount=900') == asked
    with pytest.raises(ValueError, match="not a call's arguments"):
        _args("order_id")


def test_items_a_model_wrote_as_one_text_still_make_a_list():
    assert _change("reading.items", "Curry, Bread").value == ["Curry", "Bread"]
    assert _change("reading.items", ["Curry"]).value == ["Curry"]
    assert _change("reading.items", None).value == []
    assert _change("reading.intent", "refund").value == "refund"
