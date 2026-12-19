"""What an unseen client's services and times need from the harness (E11)."""

from harness.build.samples import guessed, learned, probe, within_reading
from harness.build.services import as_text
from harness.discovery.mold import Mold
from runtime.contract import Reading
from runtime.executor import Services
from runtime.helpers import find, flat, moment, next_weekly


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

    order = {"customer": "text", "total": 1, "delivered_at": "2026-03-07T10:00:00"}
    assert known == {"orders_get": {"order": order}}
    assert "Ann" not in said and "4599" not in said
    assert learned(tmp_path, [{**_read("orders_get", "order_id"), "description": "Another order."}]) == {}
