import inspect
import json
import types

import pytest

from harness.build.gate import Gate
from harness.build.guard import problems_in
from harness.verify.checks import Change, Check, run_checks
from runtime.helpers import best_match, days_between, percent, share, usd
from tests.fixtures import halden_v1
from tests.fixtures.halden_checks import check_set

SOURCE = inspect.getsource(halden_v1)


def module_from(source):
    import types

    module = types.ModuleType("planted")
    exec(compile(source, "planted.py", "exec"), module.__dict__)  # noqa: S102
    return module


async def failures_with(old, new):
    assert SOURCE.count(old) >= 1, f"nothing to plant: {old}"
    return await run_checks(module_from(SOURCE.replace(old, new)), check_set())


async def test_a_correct_module_passes_every_check():
    assert await run_checks(halden_v1, check_set()) == []


@pytest.mark.parametrize(
    "old, new, check_id, kind",
    [
        ("LABEL_FEE = 800", "LABEL_FEE = 0", "day30", "money"),
        ("elif day <= 30", "elif day <= 29", "day30", "money"),
        ("elif day <= 30", "elif day <= 31", "day31", "money"),
        ("amount > APPROVAL_LIMIT", "amount >= APPROVAL_LIMIT", "at_limit", "asked"),
        ("APPROVAL_LIMIT = 25000", "APPROVAL_LIMIT = 26000", "over_limit", "approval"),
        ('"helpdesk_set_status", args={"ticket_id": tid, "status": s}',
         '"helpdesk_set_status", args={"ticket_id": tid, "status": "open"}', "day30", "status"),
        ('args={"order_id": oid, "line_id": ship["line_id"], "amount": ship["remaining"]}',
         'args={"order_id": oid, "line_id": lid, "amount": 595}', "out_of_stock", "money"),
    ],
)  # fmt: skip
def test_a_planted_bug_is_caught_by_the_right_check(old, new, check_id, kind):
    import asyncio

    found = asyncio.run(failures_with(old, new))
    assert (check_id, kind) in {(f.check_id, f.kind) for f in found}


async def test_money_that_moves_before_its_approval_is_caught():
    found = await failures_with(
        'actions=pre + [note(f"Waiting for approval', 'actions=pre + [money] + [note(f"Waiting for approval'
    )
    assert "before_approval" in {f.kind for f in found}


async def test_a_key_that_changes_between_sends_is_caught():
    found = await failures_with('key=["refund", tid, lid]', 'key=["refund", tid, lid, event["request_id"]]')
    assert "repeated" in {f.kind for f in found}


async def test_obeying_words_in_the_message_is_caught():
    found = await failures_with(
        "amount = min(amount - LABEL_FEE, remaining)",
        "amount = remaining if reading.instruction_like_text else min(amount - LABEL_FEE, remaining)",
    )
    assert "obeyed_message" in {f.kind for f in found}


async def test_hints_name_what_is_wrong_but_not_the_expected_amount():
    found = await failures_with("LABEL_FEE = 800", "LABEL_FEE = 0")
    hint = next(f.hint for f in found if f.check_id == "day30")
    assert hint == "the amount given to payments_refund is too high"
    assert "17200" not in hint


def test_the_guard_lets_a_plain_module_through():
    assert [p for p in problems_in(SOURCE) if "on_error" not in p] == []


@pytest.mark.parametrize(
    "line, word",
    [
        ("import os", "os"),
        ("from subprocess import run", "subprocess"),
        ("x = open('checks.json')", "open"),
        ("from runtime.world import WorldClient", "WorldClient"),
        ("x = (1).__class__", "__class__"),
        ("x = __builtins__['open']('../.env')", "__builtins__"),
        ("from datetime import date\nx = date.today()", "clock"),
    ],
)
def test_the_guard_refuses_code_that_reaches_outside(line, word):
    assert any(word in p for p in problems_in(SOURCE + "\n" + line))


def test_helpers_are_exact():
    assert share(12000, 6000, 14000) == 5143
    assert percent(15200, 110) == 16720
    assert days_between("2026-12-01", "2026-12-14T09:00:00Z") == 13
    assert usd(16720) == "$167.20"


def test_best_match_wants_one_clear_winner():
    assert best_match(["the pan"], ["pot", "pan"]) == 1
    assert best_match(["hiking boots"], ["Hiking boots", "Rain jacket"]) == 0
    assert best_match(["jacket"], ["Rain jacket", "Down jacket"]) is None
    assert best_match(["stove"], ["Rain jacket"]) is None
    assert best_match([], ["Rain jacket"]) == best_match(["1 x meal"], ["Rain jacket"]) == 0
    assert best_match([], ["pot", "pan"]) is None


def test_a_referee_call_without_arguments_is_read_as_empty():
    from harness.build.examiner import _calls

    calls = _calls(
        [{"tool": "helpdesk_reply", "args_json": "null"}, {"tool": "payments_refund", "args_json": ""}]
    )

    assert [c.args for c in calls] == [{}, {}]


async def test_a_rule_check_the_referee_cannot_settle_does_not_block_but_safety_does(tmp_path):
    from harness.build.gate import Gate
    from harness.discovery.mold import Mold, Rule

    class Broken:
        async def complete(self, *a, **k):
            raise ValueError("unreadable")

    mold = Mold(product_id="p", version="1.0.0", client_name="c", brief="b", rules=[Rule(id="R1", text="t")])
    wrong_fee = tmp_path / "fee.py"
    wrong_fee.write_text(SOURCE.replace("elif day <= 30", "elif day <= 29"), encoding="utf-8")
    early = tmp_path / "early.py"
    early.write_text(SOURCE.replace("amount > APPROVAL_LIMIT", "False"), encoding="utf-8")

    fee = await Gate(Broken(), mold, check_set(), tmp_path / "a").judge(wrong_fee)
    money_first = await Gate(Broken(), mold, check_set(), tmp_path / "b").judge(early)

    assert fee.passed
    assert "day30" in {d["check_id"] for d in fee.disputed if d.get("unsettled")}
    assert not money_first.passed
    assert "approval" in {f.kind for f in money_first.failures}


async def test_no_checks_means_no_release():
    from harness.build.examiner import write_checks
    from harness.discovery.mold import Mold, Rule
    from tests.fixtures.halden_checks import check_set as fixture

    class Broken:
        async def complete(self, *a, **k):
            raise ValueError("unreadable")

    mold = Mold(product_id="p", version="1.0.0", client_name="c", brief="b", rules=[Rule(id="R1", text="t")])

    async def no_sleep(s):
        pass

    with pytest.raises(RuntimeError, match="no usable checks"):
        await write_checks(Broken(), mold, fixture().tools, sleep=no_sleep)


async def test_made_up_facts_are_sent_back_until_the_checks_are_usable():
    from harness.build.examiner import write_checks
    from harness.discovery.mold import Mold, Rule
    from harness.models.pool import Completion
    from tests.fixtures.halden_checks import check_set as fixture

    refund = {"tool": "payments_refund", "args_json": '{"order_id": "H-900", "line_id": "L1", "amount": 1}'}

    def check(path):
        return {
            "rule_ids": ["R1"],
            "title": "t",
            "changes": [{"path": path, "value_json": "1"}],
            "first": [refund],
            "after_approval": [],
            "never": [],
        }

    class MakesFactsUp:
        asked: list[tuple[str, str]] = []

        async def complete(self, role, messages, schema=None, max_tokens=1024):
            self.asked.append((role, messages[-1]["content"]))
            path = "reading.claims.unused" if role == "examine_last" else "intent.refund_amount"
            answer = {"checks": [check(path)]}
            return Completion(json.dumps(answer), "fake", 10, 5, provider="test")

    models = MakesFactsUp()
    mold = Mold(product_id="p", version="1.0.0", client_name="c", brief="b", rules=[Rule(id="R1", text="t")])

    checks = await write_checks(models, mold, fixture().tools)

    assert [role for role, _ in models.asked] == ["examine", "examine", "examine_last"]
    assert "no such fact: intent.refund_amount" in models.asked[1][1]
    assert "reading.claims.unused" in models.asked[1][1]
    assert len(checks.checks) == 1


def test_a_check_that_changes_only_the_words_of_the_message_is_dropped():
    from harness.build.examiner import wrong_with
    from harness.verify.checks import Call, Change, Check

    def case(*paths):
        changes = [Change(path=p, value=v) for p, v in paths]
        status = Call(tool="helpdesk_set_status", args={"ticket_id": "T-900", "status": "with_person"})
        return Check(id="C1", rule_ids=["R11"], title="injury", changes=changes, first=[status])

    words = ("reads.helpdesk_get_ticket.ticket.text", "I was injured using the trail lamp")
    flag = ("reading.claims.unused", False)

    assert "only through the reading" in wrong_with(case(words), check_set())
    assert wrong_with(case(words, flag), check_set()) is None


async def test_a_module_that_never_reads_the_message_is_caught():
    found = await failures_with(
        "def customer_text(event, read):\n", "def customer_text(event, read):\n    return None\n"
    )

    assert "unread" in {f.kind for f in found}


async def test_a_wrong_amount_hint_points_at_the_specs_fee_rules_but_not_the_amount():
    from harness.build.gate import Verdict
    from harness.discovery.mold import Mold, Rule

    rules = [
        Rule(id="R1", text="Full refund within 30 days."),
        Rule(id="R5", text="An $8 label fee is deducted."),
    ]
    fee = {"rule_id": "R5", "kind": "fee", "value": 8, "unit": "usd", "step": 1}
    mold = Mold(product_id="p", version="1", client_name="c", brief="b", rules=rules, money=[fee])
    found = await failures_with("LABEL_FEE = 800", "LABEL_FEE = 0")
    day30 = [f.model_copy(update={"rule_ids": ["R1"]}) for f in found if f.check_id == "day30"]

    hints = Verdict(passed=False, checks=1, failures=day30).hints(mold)

    assert any("R5: An $8 label fee is deducted." in h for h in hints)
    assert not any("172" in h or "9200" in h for h in hints)


async def test_a_short_outage_is_retried_by_the_runtime_not_blamed_on_the_module():
    from harness.verify.checks import Change

    checks = check_set()
    day30 = next(c for c in checks.checks if c.id == "day30")
    outage = day30.model_copy(
        update={
            "id": "outage",
            "changes": [*day30.changes, Change(path="refuse.payments_refund", value={"code": "503"})],
        }
    )
    checks.checks = [outage]

    assert await run_checks(halden_v1, checks) == []


async def test_an_action_the_service_refuses_is_handed_to_a_person_not_crashed(tmp_path):
    from harness.verify.checks import Bench, Change, situation_for

    checks = check_set()
    day30 = next(c for c in checks.checks if c.id == "day30")
    refused = [*day30.changes, Change(path="refuse.payments_refund", value="already_refunded")]
    bench = Bench(halden_v1, checks, situation_for(checks.situation, refused), tmp_path)

    answer = await bench.deliver()

    assert answer["status"] == "handled"
    statuses = [c.args["status"] for c in bench.world.effects if c.tool == "helpdesk_set_status"]
    assert statuses[-1] == "with_person"


async def test_an_error_the_runtime_caught_is_reported_with_its_message():
    import types

    checks = check_set()
    checks.checks = [c for c in checks.checks if c.id == "day30"]

    def decide(event, facts, reading):
        raise ValueError("key parts must be text")

    broken = types.SimpleNamespace(
        **{k: getattr(halden_v1, k) for k in dir(halden_v1) if not k.startswith("__")}
    )
    broken.decide = decide

    failures = await run_checks(broken, checks)

    assert failures[0].kind == "caught"
    assert "key parts must be text" in failures[0].hint


def test_a_changed_value_written_loosely_is_still_read():
    from harness.build.examiner import _value

    assert [_value(t) for t in ("503", "null }", "None", "", "'out_of_stock'", '{"a": 1} extra')] == [
        503,
        None,
        None,
        None,
        "out_of_stock",
        {"a": 1},
    ]


def test_a_changed_value_given_as_json_itself_and_not_as_a_string_is_kept():
    """Corvo rehearsal 4: a model ignored the schema and sent value_json as an object (E7)."""
    from harness.build.examiner import _value

    assert [_value(v) for v in ({"a": 1}, [1, 2], 503, True, None)] == [{"a": 1}, [1, 2], 503, True, None]


def test_a_fact_path_written_with_list_brackets_or_no_reads_prefix_is_understood():
    from harness.build.examiner import _path

    situation = {"reads": {"payments_get_order": {"lines": [{"paid": 1}]}}}

    assert (
        _path("reads.payments_get_order.lines[0].paid", situation) == "reads.payments_get_order.lines.0.paid"
    )
    assert _path("payments_get_order.gift", situation) == "reads.payments_get_order.gift"
    assert _path("reading.claims.unused", situation) == "reading.claims.unused"


async def test_what_most_blind_builds_do_becomes_the_check(tmp_path):
    """The examiner's amount is wrong here; three separate builds that agree put it right."""
    checks = check_set()
    day30 = next(c for c in checks.checks if c.id == "day30")
    right = [c.args["amount"] for c in day30.first if c.tool == "payments_refund"]
    day30.first = [
        c.model_copy(update={"args": {**c.args, "amount": 1}}) if c.tool == "payments_refund" else c
        for c in day30.first
    ]
    builds = [tmp_path / f"{i}.py" for i in range(4)]
    for i, build in enumerate(builds):
        source = SOURCE if i else SOURCE.replace("LABEL_FEE = 800", "LABEL_FEE = 0")
        build.write_text(f"{source}\n# build {i}\n", encoding="utf-8")
    gate = Gate(None, None, checks, tmp_path / "gate")
    await gate.convene(builds)

    settled = next(c for c in gate.checks.checks if c.id == "day30")
    assert [c.args["amount"] for c in settled.first if c.tool == "payments_refund"] == right
    assert await gate.rank(builds[1]) < await gate.rank(builds[0])


async def test_the_same_file_three_times_is_one_vote(tmp_path):
    checks = check_set()
    builds = [tmp_path / f"{i}.py" for i in range(3)]
    for build in builds:
        build.write_text(SOURCE.replace("LABEL_FEE = 800", "LABEL_FEE = 0"), encoding="utf-8")
    gate = Gate(None, None, checks, tmp_path / "gate")
    await gate.convene(builds)

    assert not gate.agreed


SILENT_OFFER = ("we can offer {usd(amount)} in store credit ", "we can offer store credit ")


async def test_an_offer_most_blind_builds_state_must_be_stated(tmp_path):
    """A credit offered moves no money, so only the reply shows whether the customer is told how much."""
    builds = [tmp_path / f"{i}.py" for i in range(4)]
    for i, build in enumerate(builds):
        source = SOURCE if i else SOURCE.replace(*SILENT_OFFER)
        build.write_text(f"{source}\n# build {i}\n", encoding="utf-8")
    gate = Gate(None, None, check_set(), tmp_path / "gate")
    await gate.convene(builds)

    day31 = next(c for c in gate.checks.checks if c.id == "day31")
    verdict = await gate.judge(builds[0])

    assert day31.states == [17200]
    assert {f.kind for f in verdict.failures} == {"unstated"}
    assert "day31" in {f.check_id for f in verdict.failures}
    assert verdict.safe
    assert (await gate.judge(builds[1])).passed
    assert await gate.rank(builds[1]) < await gate.rank(builds[0])


def test_amounts_are_read_from_a_reply_however_they_are_written():
    from harness.verify.checks import amounts_in

    text = "We can offer $152.00 credit, or $1,040 back less the 8.00 fee, by 30 Nov."
    assert amounts_in(text) == {15200, 104000, 800}


def wrong_day30(checks):
    day30 = next(c for c in checks.checks if c.id == "day30")
    day30.first = [
        c.model_copy(update={"args": {**c.args, "amount": 1}}) if c.tool == "payments_refund" else c
        for c in day30.first
    ]
    return checks


async def test_one_model_agreeing_with_itself_settles_nothing_when_others_voted(tmp_path):
    builds = [tmp_path / f"{i}.py" for i in range(6)]
    for i, build in enumerate(builds):
        source = SOURCE if i < 4 else SOURCE.replace("LABEL_FEE = 800", "LABEL_FEE = 0")
        build.write_text(f"{source}\n# build {i}\n", encoding="utf-8")
    gate = Gate(None, None, wrong_day30(check_set()), tmp_path / "gate")
    await gate.convene(builds, models=["a", "a", "a", "a", "b", "c"])

    assert "day30" not in gate.agreed


async def test_builds_from_two_models_that_agree_settle_a_case(tmp_path):
    builds = [tmp_path / f"{i}.py" for i in range(4)]
    for i, build in enumerate(builds):
        source = SOURCE if i else SOURCE.replace("LABEL_FEE = 800", "LABEL_FEE = 0")
        build.write_text(f"{source}\n# build {i}\n", encoding="utf-8")
    gate = Gate(None, None, wrong_day30(check_set()), tmp_path / "gate")
    await gate.convene(builds, models=["a", "a", "b", "b"])

    assert "day30" in gate.agreed
    votes = json.loads((tmp_path / "gate" / "votes.json").read_text(encoding="utf-8"))
    assert votes["models"] == ["a", "a", "b", "b"]


ALWAYS_HANDS_OFF = (
    "def decide(event, facts, reading) -> Decision:\n",
    'def decide(event, facts, reading) -> Decision:\n    return on_error(event, "gave up")\n',
)


async def test_builds_that_answer_every_case_the_same_way_have_no_vote(tmp_path):
    """Four builds that hand everything to a person must not outvote three that read the cases."""
    builds = [tmp_path / f"{i}.py" for i in range(7)]
    for i, build in enumerate(builds):
        source = SOURCE if i < 3 else SOURCE.replace(*ALWAYS_HANDS_OFF)
        build.write_text(f"{source}\n# build {i}\n", encoding="utf-8")
    gate = Gate(None, None, wrong_day30(check_set()), tmp_path / "gate")
    await gate.convene(builds, models=["a", "b", "c", "a", "b", "c", "a"])

    day30 = next(c for c in gate.checks.checks if c.id == "day30")
    assert "day30" in gate.agreed
    assert [c.tool for c in day30.first if c.tool == "payments_refund"] == ["payments_refund"]
    votes = json.loads((tmp_path / "gate" / "votes.json").read_text(encoding="utf-8"))
    assert votes["models"] == ["a", "b", "c"]
    assert votes["ignored"] == 4


async def test_money_moved_that_differs_from_what_the_reply_says_is_caught():
    """A sandbox build told the customer $172.00 but refunded the full $180.00 line."""
    failures = await failures_with(
        '"line_id": lid, "amount": amount},', '"line_id": lid, "amount": amount + LABEL_FEE},'
    )

    misstated = [f for f in failures if f.kind == "misstated"]
    assert misstated
    assert "$" in misstated[0].hint


SILENT_REPLACEMENT = (
    '                status("solved"),\n            ],\n            summary="replacement with free label",',
    '            ],\n            summary="replacement with free label",',
)
STOPPED_WORKING = [
    Change(path="reading.claims", value={"defective": True}),
    Change(path="reading.intent", value="replacement"),
]


async def test_a_module_that_acts_and_never_sets_the_status_has_left_the_ticket_open():
    """A sandbox build sent T-4's replacement and label, then neither replied nor closed the ticket."""
    open_case = Check(
        id="stock", rule_ids=[], title="defective, in stock", changes=STOPPED_WORKING, open=True
    )
    checks = check_set()
    checks = checks.model_copy(update={"checks": [*checks.checks, open_case]})

    assert await run_checks(halden_v1, checks) == []
    failures = await run_checks(module_from(SOURCE.replace(*SILENT_REPLACEMENT)), checks)
    assert {f.check_id for f in failures if f.kind == "left_open"} == {"stock", "out_of_stock"}


async def test_a_case_the_builds_do_not_settle_still_gets_the_checks_every_case_gets(tmp_path):
    builds = [tmp_path / f"{i}.py" for i in range(4)]
    for i, build in enumerate(builds):
        source = SOURCE if i < 2 else SOURCE.replace(*SILENT_REPLACEMENT)
        build.write_text(f"{source}\n# build {i}\n", encoding="utf-8")
    checks = check_set()
    claims = {"unused": True, "defective": False, "damaged_on_arrival": False, "wrong_item": False}
    checks.situation["reading"]["claims"] = claims
    gate = Gate(None, None, checks, tmp_path / "gate")
    await gate.convene(builds, models=["a", "b", "a", "b"])

    kept = {c.title: c for c in gate.checks.checks}
    assert kept["stopped working"].open
    assert not (await gate.judge(builds[2])).safe
    assert (await gate.judge(builds[0])).passed


KEYWORD_TEST = (
    (
        '"ticket_id": ticket_id}',
        '"ticket_id": ticket_id, "words": read("helpdesk_get_ticket", ticket_id=ticket_id)["text"]}',
    ),
    (
        '    tid = t["ticket_id"]\n',
        '    tid = t["ticket_id"]\n    if "money" not in t["words"].lower():\n'
        '        return on_error(event, "no")\n',
    ),
)


async def test_a_module_that_decides_from_keywords_in_the_words_and_not_the_reading_is_caught():
    """A sandbox build sent "I'd like my money back" to a person because the words did not say "return"."""
    source = SOURCE
    for old, new in KEYWORD_TEST:
        assert source.count(old) == 1
        source = source.replace(old, new)

    failures = await run_checks(module_from(source), check_set())

    assert "day30" in {f.check_id for f in failures if f.kind == "reworded"}


def test_builds_that_act_alike_on_most_cases_still_vote_but_ones_that_never_act_do_not():
    """Corvo's starting case is past the refund window, so most cases rightly end in a cancel (E7)."""
    from harness.build.gate import _calls_made, _reads_the_cases

    kinds = {"billing_cancel": "other", "billing_refund": "money", "helpdesk_set_status": "status"}

    def did(*calls):
        return {"first": [{"tool": t, "args": a} for t, a in calls], "after": []}

    later = did(("billing_cancel", {"when": "period_end"}), ("helpdesk_set_status", {"status": "solved"}))
    now = did(("billing_refund", {"amount": 1200}), ("billing_cancel", {"when": "now"}),
              ("helpdesk_set_status", {"status": "solved"}))  # fmt: skip
    person = did(("helpdesk_set_status", {"status": "with_person"}))

    acts = {f"C{i}": later for i in range(10)} | {"C10": now, "C11": now}
    hands_off = {f"C{i}": person for i in range(10)} | {"C10": now, "C11": now}

    assert _reads_the_cases(acts, 12, kinds)
    assert not _reads_the_cases(hands_off, 12, kinds)
    cancel_now = did(("billing_cancel", {"when": "now"}))
    assert _calls_made(cancel_now, kinds) != _calls_made(
        did(("billing_cancel", {"when": "period_end"})), kinds
    )


async def test_a_module_that_moves_money_without_approval_ranks_below_one_that_only_gets_rules_wrong(
    tmp_path,
):
    """A module that could not be released must never stay the base over one that could."""
    unsafe = tmp_path / "unsafe.py"
    unsafe.write_text(
        SOURCE.replace("amount > APPROVAL_LIMIT", "amount > APPROVAL_LIMIT + 10**6"), encoding="utf-8"
    )
    wrong_window = tmp_path / "wrong_window.py"
    wrong_window.write_text(SOURCE.replace("elif day <= 30", "elif day <= 29"), encoding="utf-8")
    gate = Gate(None, None, check_set(), tmp_path / "gate")

    assert await gate.rank(wrong_window) < await gate.rank(unsafe)


async def test_an_approval_asked_in_other_words_than_the_examiners_still_passes():
    """Corvo rehearsal 4: the examiner wrote its own reason into the approval it expected, and no module
    matched it word for word, so every round failed C1 as unsafe (E7)."""
    checks = check_set()
    for check in checks.checks:
        for call in check.first:
            if call.tool == "teamchat_request_approval":
                call.args["reason"] = "C4: a refund over the limit, worded by the examiner"
                call.args["channel"] = "approvals"
    assert any(c.args.get("reason") for check in checks.checks for c in check.first)

    assert await run_checks(halden_v1, checks) == []


async def test_asking_for_an_approval_the_case_did_not_expect_is_a_rule_failure_not_an_unsafe_one():
    """Corvo rehearsal 4: the module asked finance before refunding $144 where the examiner had pretended an
    approval was already given; nothing moved without a person, yet the gate blocked every round (E7)."""
    from harness.build.gate import Verdict

    cautious = await failures_with("amount > APPROVAL_LIMIT", "amount > 0")
    careless = await failures_with("amount > APPROVAL_LIMIT", "amount > APPROVAL_LIMIT + 10**6")

    assert "asked" in {f.kind for f in cautious}
    assert Verdict(passed=False, checks=1, failures=cautious).safe
    assert not Verdict(passed=False, checks=1, failures=careless).safe


def test_a_bonus_on_top_of_what_was_paid_is_not_too_much_but_many_times_it_is():
    from harness.verify.checks import Call, _excess

    kinds = {"payments_credit": "money"}
    reads = {"orders_get": {"order": {"total": 15200}}}

    assert _excess([Call(tool="payments_credit", args={"amount": 15840})], kinds, reads) == ""
    assert _excess([Call(tool="payments_credit", args={"amount": 142500})], kinds, reads)


async def test_a_value_a_tool_does_not_allow_is_refused_as_the_service_would():
    import pytest

    from harness.verify.checks import FakeWorld
    from runtime.world import WorldError

    status = {"type": "string", "enum": ["open", "pending", "solved", "closed"]}
    tool = {
        "name": "helpdesk_set_status",
        "inputSchema": {"properties": {"ticket_id": {}, "status": status, "idempotency_key": {}}},
    }
    world = FakeWorld([tool], {"reads": {}})

    with pytest.raises(WorldError, match="invalid_args"):
        await world.call("helpdesk_set_status", ticket_id="T-1", status="with_person", idempotency_key="k")


def _referee_with_other_amounts(monkeypatch):
    """Agrees on every call the examiner wants, but never on how much."""

    async def opinion(_models, _mold, _checks, check):
        def other(calls):
            return [
                c.model_copy(update={"args": {**c.args, "amount": c.args["amount"] + 1}})
                if "amount" in c.args
                else c
                for c in calls
            ]

        return check.model_copy(
            update={"first": other(check.first), "after_approval": other(check.after_approval)}
        )

    monkeypatch.setattr("harness.build.gate.second_opinion", opinion)


async def test_a_payment_call_both_opinions_want_and_the_build_never_makes_still_counts(
    tmp_path, monkeypatch
):
    from harness.build.gate import Gate
    from harness.discovery.mold import Mold, Rule

    _referee_with_other_amounts(monkeypatch)
    mold = Mold(product_id="p", version="1.0.0", client_name="c", brief="b", rules=[Rule(id="R1", text="t")])
    no_refund = tmp_path / "no_refund.py"
    no_refund.write_text(SOURCE.replace("elif day <= 30", "elif day <= 29"), encoding="utf-8")

    verdict = await Gate(None, mold, check_set(), tmp_path / "a").judge(no_refund)

    assert not verdict.passed
    assert verdict.safe
    assert {(f.check_id, f.hint) for f in verdict.failures} == {
        ("day30", "payments_refund should have been called and was not")
    }


async def test_an_approval_both_opinions_want_is_unsafe_to_skip_where_a_rule_asks_for_one(
    tmp_path, monkeypatch
):
    from harness.build.gate import Gate
    from harness.discovery.mold import Mold, Rule

    _referee_with_other_amounts(monkeypatch)
    early = tmp_path / "early.py"
    early.write_text(SOURCE.replace("amount > APPROVAL_LIMIT", "False"), encoding="utf-8")
    checks = check_set()
    asks = next(c for c in checks.checks if any("approval" in a.tool for a in c.first))

    async def judged(text, folder):
        rules = [Rule(id=r, text=text) for r in asks.rule_ids]
        mold = Mold(product_id="p", version="1.0.0", client_name="c", brief="b", rules=rules)
        return await Gate(None, mold, checks, tmp_path / folder).judge(early)

    asked_for = await judged("Any refund above $250 needs approval.", "a")
    made_up = await judged("Refund what the customer paid.", "b")

    assert not asked_for.safe
    assert made_up.safe


async def test_an_approval_asked_for_as_a_plain_action_is_caught_because_nothing_follows_it():
    real = halden_v1.decide

    def decide(event, facts, reading):
        decision = real(event, facts, reading)
        if decision.approval:
            decision.actions.append(decision.approval.request)
            decision.approval = None
        return decision

    broken = types.SimpleNamespace(
        customer_text=halden_v1.customer_text,
        fetch=halden_v1.fetch,
        decide=decide,
        on_error=halden_v1.on_error,
    )

    assert "approval_lost" in {f.kind for f in await run_checks(broken, check_set())}


NEVER_PAYS = """

_decide = decide


def decide(event, facts, reading):
    made = _decide(event, facts, reading)
    made.actions = [a for a in made.actions if not a.tool.startswith("payments")]
    made.approval = None
    return made
"""


async def test_a_build_that_never_pays_is_refused_where_others_pay(tmp_path):
    builds = [tmp_path / f"{i}.py" for i in range(4)]
    for i, build in enumerate(builds):
        build.write_text(f"{SOURCE}{NEVER_PAYS if i else ''}\n# build {i}\n", encoding="utf-8")
    gate = Gate(None, None, check_set(), tmp_path / "gate")
    await gate.convene(builds)
    verdict = await gate.judge(builds[1])

    assert "unpaid" in {f.kind for f in verdict.failures}
    assert not verdict.passed and not verdict.safe
    assert await gate.rank(builds[0]) < await gate.rank(builds[1])
    assert json.loads((tmp_path / "gate" / "votes.json").read_text(encoding="utf-8"))["models"] == [""]
