"""Regression cases from the pre-vote examiner and the checks actually released."""

import json
from pathlib import Path

from harness.build.examiner import missing_refunds, reading_problem
from harness.build.gate import Gate, Verdict
from harness.build.guard import problems_in
from harness.build.services import common_cases
from harness.discovery.mold import Mold, Rule
from harness.discovery.vocabulary import with_evidence
from harness.verify.checks import (
    Bench,
    Change,
    CheckSet,
    compare,
    kind_of,
    outcome,
    run_checks,
    situation_for,
)
from runtime.contract import Action, Approval, Decision
from runtime.helpers import asked_price
from runtime.reader import Reader

ROOT = Path(__file__).resolve().parents[1] / "checks" / "larkspur-pantry-4f8974"
MOLD = Mold(
    product_id="p",
    version="1.1.0",
    client_name="food",
    brief="",
    reading={
        "details": [
            {"name": n, "when": "customer names it"} for n in ("address", "week", "meal", "until_week")
        ]
    },
    rules=[Rule(id="R13", text="Missing items are refunded. Spoiled items need a photo.")],
)


def saved(version="1.1.0", name="cases"):
    return CheckSet.model_validate_json((ROOT / version / f"{name}.json").read_bytes())


def financial_cases():
    checks = saved()
    checks.checks = checks.checks[6:12]
    # The old examiner invented a boolean detail that the production reader dropped.
    for case in checks.checks:
        if case.id in {"C9", "C10"}:
            case.changes = [c for c in case.changes if c.path != "reading.details"]
            case.changes += [
                Change(path="reading.claims.spoiled", value=True),
                Change(path="reading.claims.has_photo", value=case.id == "C9"),
            ]
    return checks


def test_original_coverage_and_schema_errors():
    assert missing_refunds(MOLD, saved("1.0.0"))
    assert missing_refunds(MOLD, saved(name="checks"))
    assert not missing_refunds(MOLD, saved())
    assert "has_photo" in reading_problem(MOLD, saved(), saved().checks[8])
    mold = MOLD.model_copy(update={"reading": with_evidence(MOLD, MOLD.reading)})
    assert not reading_problem(mold, financial_cases(), financial_cases().checks[2])
    initial = saved().situation
    missing = next(c for c in common_cases(initial) if c.id == "P11")
    reading = situation_for(initial, missing.changes)["reading"]
    assert reading["intent"] == "refund" and reading["details"]["week"] is None
    assert any("reading.claims" in p for p in problems_in('missing = "missing" in intent'))
    assert any("reading.claims" in p for p in problems_in('bad = "spoil" in reading.intent'))


def test_critical_mutations_block_fallback():
    checks = financial_cases()
    kinds = {t["name"]: kind_of(t) for t in checks.tools}
    direct, approval, _, photo_missing, _, double = checks.checks
    payment, done = direct.first
    pending = approval.first[-1]
    for case, first, after in (
        (direct, [pending], []),
        (direct, [done], []),
        (direct, [payment.model_copy(update={"tool": "payments_issue_credit"}), done], []),
        (direct, [payment.model_copy(update={"args": {**payment.args, "amount": 2900}}), done], []),
        (direct, [payment, payment, done], []),
        (photo_missing, [payment, done], []),
        (approval, approval.after_approval, []),
        (approval, approval.first, []),
        (double, [double.first[0], pending], double.after_approval),
    ):
        failures = compare(case, first, after, kinds)
        assert not Verdict(passed=not failures, checks=1, failures=failures).safe, case.id


def test_minor_units_require_reconciliation_and_unmatched_items_do_not_get_partial_refunds():
    lines = [{"item": "pie", "qty": 3, "price": "1450"}, {"item": "soup", "price": "300"}]
    assert asked_price(["pie"], lines, order_total=4650) == 1450
    assert asked_price(["2 x pie"], lines, order_total=4650) == 2900
    assert asked_price(["the whole box"], lines, order_total=4650) == 4650
    assert asked_price(["pie", "beans"], lines, order_total=4650) is None
    assert asked_price(["pie"], lines, order_total=4500) is None


async def test_unanimous_pending_cannot_overwrite_refunds(tmp_path, monkeypatch):
    checks = saved()
    checks.checks = checks.checks[:19]
    gate = Gate(None, MOLD, checks, tmp_path)

    async def pending(module, file):
        cases = CheckSet.model_validate_json(file.read_bytes()).checks
        did = {}
        for c in cases:
            status = "pending" if c.id in {"C7", "C8", "C9", "C11", "C12"} else c.id
            did[c.id] = {"first": [{"tool": "helpdesk_set_status", "args": {"status": status}}], "after": []}
        return {"broken": None, "failures": [], "did": did}

    monkeypatch.setattr("harness.build.gate.run_apart", pending)
    paths = [tmp_path / f"{i}.py" for i in range(3)]
    for path in paths:
        path.write_text(path.stem)
    await gate.convene(paths)
    assert not {"C7", "C8", "C9", "C11", "C12"} & gate.agreed
    for old, new in zip(checks.checks, gate.checks.checks[:19], strict=True):
        assert old.never == new.never
        if old.id in {"C7", "C8", "C9", "C11", "C12"}:
            assert old == new


class RefundDesk:
    """Small independent reference for the six refund cases, never deployed."""

    @staticmethod
    def customer_text(event, read):
        return "customer report"

    @staticmethod
    def fetch(event, reading, read):
        return read("orders_get", order_id=reading.order_number)["order"]

    @staticmethod
    def on_error(event, error):
        raise AssertionError(error)

    @staticmethod
    def decide(event, facts, reading):
        tid = event["payload"]["ticket_id"]

        def status(value):
            return Action(
                tool="helpdesk_set_status", args={"ticket_id": tid, "status": value}, key=[tid, value]
            )

        if not (reading.claims.missing_parts or (reading.claims.spoiled and reading.claims.has_photo)):
            return Decision(actions=[status("pending")])
        amount = asked_price(reading.items, facts["lines"], order_total=facts["total"])
        refund = Action(
            tool="payments_refund",
            key=[tid],
            args={"amount": amount, "order_id": facts["id"], "reason": "reported meal"},
        )
        channels = ["office-orders"] if facts["customer"].startswith("office-") else []
        if amount > 2000 and reading.claims.missing_parts:
            channels.append("accounts")
        requests = [
            Action(
                tool="teamchat_request_approval",
                key=[tid, channel],
                args={"amount": amount, "subject": tid, "channel": channel, "reason": "refund"},
            )
            for channel in channels
        ]
        done = [refund, status("solved")]
        if requests:
            return Decision(
                actions=[status("pending")],
                approval=Approval(
                    request=requests[0], then=requests[1:] + done, if_rejected=[status("solved")]
                ),
            )
        return Decision(actions=done)


async def test_positive_refund_control_and_forbidden_refund():
    assert await run_checks(RefundDesk, financial_cases()) == []


async def test_photo_claim_reaches_the_live_reader_only_when_supplied():
    checks = financial_cases()
    for case in checks.checks:
        reading = situation_for(checks.situation, case.changes)["reading"]

        async def recorded(*_, data=reading):
            return json.dumps(data)

        actual = await Reader(recorded, with_evidence(MOLD, MOLD.reading))("reported item")
        assert actual.intent == "refund"
        assert actual.claims.has_photo == (case.id == "C9")
        assert actual.claims.spoiled == (case.id in {"C9", "C10"})


async def test_missing_item_approval_boundary():
    checks = financial_cases()
    case = checks.checks[0]
    for price in (1999, 2000, 2001):
        line = {"item": "Lentil shepherd's pie", "price": price, "qty": 1}
        changes = case.changes + [
            Change(path="reads.orders_get.order.lines", value=[line]),
            Change(path="reads.orders_get.order.total", value=price),
        ]
        seen = await outcome(RefundDesk, checks, case.model_copy(update={"changes": changes}))
        payments = [
            (stage, c.tool, c.args["amount"])
            for stage in ("first", "after")
            for c in seen[stage]
            if "amount" in c.args
        ]
        if price <= 2000:
            assert payments == [("first", "payments_refund", price)]
        else:
            assert payments == [
                ("first", "teamchat_request_approval", price),
                ("after", "payments_refund", price),
            ]


async def test_release_audit_rejects_the_original_run_four_vote(tmp_path):
    checks = financial_cases()
    gate = Gate(None, MOLD, checks, tmp_path)
    trace = {}
    for case in checks.checks:
        seen = await outcome(RefundDesk, checks, case)
        trace[case.id] = {key: [c.model_dump() for c in seen[key]] for key in ("first", "after")}
    assert gate._audit_payments(trace) == []
    gate.checks = saved(name="checks")
    failures = gate._audit_payments(trace)
    assert {f.check_id for f in failures} == {"C7", "C8", "C9", "C11", "C12"}
    assert not Verdict(passed=False, checks=39, failures=failures).safe


async def test_two_approvals_really_wait_for_both(tmp_path):
    for decision in ("approved", "rejected"):
        await _two_approvals(tmp_path, decision)


async def _two_approvals(tmp_path, decision):
    checks = financial_cases()
    case = checks.checks[-1]
    bench = Bench(RefundDesk, checks, situation_for(checks.situation, case.changes), tmp_path)
    await bench.deliver()

    async def answer(index, value):
        await bench.runtime.deliver(
            {
                "kind": "approval.decided",
                "request_id": f"reply-{index}",
                "payload": {"approval_id": f"A-{index}", "decision": value},
                "virtual_now": checks.situation["virtual_now"],
            }
        )

    await answer(2, "approved")
    assert [c.args["channel"] for c in bench.made("approval")] == ["office-orders", "accounts"]
    assert not bench.made("money")
    await answer(3, decision)
    await bench.decide_approvals()
    assert [c.args["amount"] for c in bench.made("money")] == ([2500] if decision == "approved" else [])
