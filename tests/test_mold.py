import json

import pytest

from harness.discovery.interview import Conversation
from harness.discovery.mold import MoldError, write_mold
from harness.models.pool import Completion, NoCapacity

TALK = Conversation(
    client_name="Halden Trail",
    brief="Automate our returns.",
    people=[{"id": "ivy", "name": "Ivy Chen", "role": "support team lead"}],
    entries=[
        {
            "id": "q1",
            "kind": "person",
            "persona_id": "ivy",
            "name": "Ivy Chen",
            "role": "support team lead",
            "topic": "time windows",
            "question": "Which window?",
            "answer": "Unused items get a full refund within 30 days of delivery. Day 30 is inside.",
        }
    ],
)


def rule(**changes):
    return {
        "id": "R1",
        "text": "Full refund for unused items up to day 30.",
        "params": [{"name": "window_days", "value": "30"}],
        "source_id": "q1",
        "quote": "full refund within 30 days of delivery",
        "default_reason": None,
        **changes,
    }


REST = {
    "money": [],
    "services": [{"name": "payments", "used_for": "refunds"}],
    "decisions": [
        {"decision": "Count days from delivery", "reason": "Ivy said day 30 is inside", "rule_ids": ["R1"]}
    ],
}
GOAL = {"measure": "policy breaches", "target": "zero", "source_id": "q1", "quote": "Day 30 is inside"}


class Writer:
    """Answers the rules call with each given list in turn, then the rest of the mold."""

    def __init__(self, *rule_lists, success=(), money=()):
        self.rule_lists = list(rule_lists)
        self.success = list(success)
        self.money = list(money)
        self.prompts = []

    async def complete(self, role, messages, schema=None, max_tokens=1024):
        self.prompts.append(messages)
        if "rules" in schema["properties"]:
            answer = self.rule_lists.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return Completion(json.dumps({"rules": answer, "success": self.success}), "fake", 10, 5)
        rest = {**REST, "money": self.money.pop(0)} if self.money else REST
        return Completion(json.dumps(rest), "fake", 10, 5)


async def no_wait(_seconds):
    pass


async def test_a_rule_names_the_person_and_question_it_came_from():
    mold = await write_mold(Writer([rule()]), TALK, "p-1", sleep=no_wait)

    assert mold.rules[0].source.model_dump() == {
        "person": "ivy",
        "question_id": "q1",
        "quote": "full refund within 30 days of delivery",
    }
    assert mold.rules[0].default is False


async def test_an_invented_quote_is_sent_back_and_the_corrected_rule_is_kept():
    writer = Writer([rule(quote="refunds are allowed for 90 days")], [rule()])

    mold = await write_mold(writer, TALK, "p-1", sleep=no_wait)

    assert "90 days" in json.dumps(writer.prompts[1])
    assert mold.rules[0].default is False


async def test_a_rule_that_never_traces_to_an_answer_is_marked_as_a_default():
    invented = rule(id="R9", text="Refund in gold.", quote="we pay in gold")

    mold = await write_mold(Writer(*[[rule(), invented]] * 3), TALK, "p-1", sleep=no_wait)

    marked = next(r for r in mold.rules if r.id == "R9")
    assert marked.default is True and marked.source is None
    assert "could not be traced" in marked.reason


async def test_a_default_the_writer_declares_keeps_its_reason():
    declared = rule(id="R2", source_id=None, quote=None, default_reason="Nobody mentioned partial refunds.")

    mold = await write_mold(Writer([rule(), declared]), TALK, "p-1", sleep=no_wait)

    assert (mold.rules[1].default, mold.rules[1].reason) == (True, "Nobody mentioned partial refunds.")


async def test_it_waits_and_tries_again_when_the_free_models_are_busy():
    mold = await write_mold(Writer(NoCapacity("busy"), [rule()]), TALK, "p-1", sleep=no_wait)

    assert [r.id for r in mold.rules] == ["R1"]


async def test_no_rules_at_all_is_an_error_not_an_empty_spec():
    with pytest.raises(MoldError):
        await write_mold(Writer([], [], []), TALK, "p-1", sleep=no_wait)


async def test_a_quote_filed_under_the_wrong_answer_gets_the_right_one():
    mold = await write_mold(Writer([rule(source_id="q7")]), TALK, "p-1", sleep=no_wait)

    assert mold.rules[0].source.question_id == "q1"


async def test_a_success_goal_nobody_stated_is_left_out():
    invented = {**GOAL, "measure": "tickets closed", "target": ">=90%", "quote": "ninety percent closed"}

    mold = await write_mold(Writer(*[[rule()]] * 3, success=[GOAL, invented]), TALK, "p-1", sleep=no_wait)

    assert [g["measure"] for g in mold.success] == ["policy breaches"]


FEE_RULE = rule(id="R5", text="An $8 label fee is deducted and a 15% cut applies.")
FEE = {
    "rule_id": "R5",
    "kind": "flat_fee",
    "value": 800,
    "value_to": None,
    "unit": "cents",
    "condition": "return",
    "outcome": "",
    "step": 1,
}
CUT = {**FEE, "kind": "percent_deduction", "value": 15, "unit": "percent", "step": 2}


async def test_an_amount_missing_from_the_money_rules_is_asked_for_again():
    writer = Writer([FEE_RULE], money=[[CUT], [CUT, FEE]])

    mold = await write_mold(writer, TALK, "p-1", sleep=no_wait)

    assert "$8" in json.dumps(writer.prompts[-1])
    assert {m["value"] for m in mold.money} == {800, 15}


async def test_an_amount_that_stays_missing_is_reported_as_a_finding():
    mold = await write_mold(Writer([FEE_RULE], money=[[CUT]] * 3), TALK, "p-1", sleep=no_wait)

    assert [f.rule_ids for f in mold.findings if f.kind == "amount_missing"] == [["R5"]]


async def test_a_goal_whose_number_was_changed_is_left_out():
    changed = {**GOAL, "target": ">=90%"}

    mold = await write_mold(Writer(*[[rule()]] * 3, success=[changed]), TALK, "p-1", sleep=no_wait)

    assert mold.success == []


async def test_a_person_is_cited_over_the_policy_page_when_both_said_it():
    page = {
        "id": "p1",
        "kind": "policy",
        "page_id": "returns",
        "title": "Returns",
        "answer": TALK.entries[0]["answer"],
    }
    talk = Conversation(TALK.client_name, TALK.brief, TALK.people, [page, *TALK.entries])

    mold = await write_mold(Writer([rule(source_id="p1")]), talk, "p-1", sleep=no_wait)

    assert (mold.rules[0].source.person, mold.rules[0].source.question_id) == ("ivy", "q1")


async def test_a_numbered_clause_the_model_lost_is_sent_back_then_put_back_in_the_clients_words():
    kits = "Kits. A returned kit part is refunded at its share of the kit price."
    page = {
        "id": "p1",
        "kind": "policy",
        "page_id": "returns",
        "title": "Returns",
        "answer": f"With tax.\n\nR1 Window. Unused items get a full refund within 30 days.\nR2 {kits}",
    }
    talk = Conversation(TALK.client_name, TALK.brief, TALK.people, [page, *TALK.entries])
    took_its_number = rule(id="R2", text="Day 30 counts as inside.", quote="Day 30 is inside")
    writer = Writer(*[[rule(), took_its_number]] * 3)

    mold = await write_mold(writer, talk, "p-1", sleep=no_wait)

    assert kits in writer.prompts[1][-1]["content"]
    texts = {r.id: r.text for r in mold.rules}
    assert texts["R2"] == kits
    assert texts["R3"] == "Day 30 counts as inside."
    assert next(r for r in mold.rules if r.id == "R2").source.question_id == "p1"


async def test_a_time_window_missing_from_the_money_rules_is_reported():
    windowed = rule(
        text="Store credit from day 31 to day 60; more than 3 returns in 90 days goes to a person."
    )
    window = {**FEE, "rule_id": "R1", "kind": "window", "unit": "days", "value": 31, "value_to": 60}

    without = await write_mold(Writer([windowed]), TALK, "p-1", sleep=no_wait)
    complete = await write_mold(Writer([windowed], money=[[window]]), TALK, "p-1", sleep=no_wait)

    assert [f.kind for f in without.findings] == ["amount_missing"] * 2
    assert complete.findings == []


def test_a_new_limit_is_recognised_as_the_rule_it_changes():
    from harness.discovery.mold import _same_rule

    limit = "Any single refund or credit above $250 waits for approval in #approvals; $250 exactly does not."
    late = (
        "Late returns on day 31 to day 60 get store credit or exchange, not refund; after day 60, no return."
    )
    bonus = "Store credit for late returns gets a 10% bonus on the credit amount, after the label fee."
    assert _same_rule(limit, limit.replace("250", "150"))
    assert not _same_rule(late, bonus)
    assert not _same_rule(limit, bonus)
