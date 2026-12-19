"""What an unseen client's services and times need from the harness (E11)."""

import json

import pytest

from harness.build.examiner import _path, _value
from harness.build.samples import (
    guessed,
    known_answers,
    learned,
    probe,
    said_in_full,
    within_reading,
    written_examples,
)
from harness.build.services import as_text
from harness.discovery.mold import Mold
from harness.models.pool import Completion
from harness.verify.checks import FakeWorld
from runtime.contract import Reading
from runtime.executor import Services, shape
from runtime.helpers import cents, count_said, find, first_found, flat, line_of, moment, next_weekly, week_of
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
