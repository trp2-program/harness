from harness.verify.z3check import check_money


def money(rule_id, kind, value, **extra):
    base = {"unit": "cents", "value_to": None, "condition": "unused item", "outcome": "", "step": 1}
    return {"rule_id": rule_id, "kind": kind, "value": value, **base, **extra}


LABEL_FEE = money("R5", "flat_fee", 800)
CAP = money("R6", "cap", 100, unit="percent", step=9)
HOLIDAY_BONUS = money("H2", "percent_bonus", 10, unit="percent", step=2)
REFUND = money("R1", "window", 0, value_to=30, unit="days", outcome="refund")
CREDIT = money("R2", "window", 31, value_to=60, unit="days", outcome="store credit")


def of_kind(findings, kind):
    return [f for f in findings if f.kind == kind]


def test_the_holiday_bonus_can_pay_back_more_than_was_paid():
    [clash] = of_kind(check_money([LABEL_FEE, CAP, HOLIDAY_BONUS]), "over_cap")

    assert set(clash.rule_ids) == {"R5", "R6", "H2"}
    # the brief's own example: a $160.00 item gives (160 - 8) x 1.10 = $167.20
    assert clash.example["paid"] > 8800
    assert clash.example["amount"] > clash.example["paid"]


def test_halden_without_the_bonus_never_passes_the_cap():
    assert of_kind(check_money([LABEL_FEE, CAP]), "over_cap") == []


def test_a_fee_larger_than_the_item_is_reported():
    [finding] = of_kind(check_money([LABEL_FEE, CAP]), "below_zero")

    assert finding.example["paid"] < 800


def test_two_different_approval_limits_for_the_same_case_clash():
    rules = [money("R10", "approval_above", 25000), money("H3", "approval_above", 15000)]

    assert set(of_kind(check_money(rules), "two_limits")[0].rule_ids) == {"R10", "H3"}


def test_windows_that_touch_do_not_clash_but_windows_that_share_a_day_do():
    assert check_money([REFUND, CREDIT]) == []

    [clash] = of_kind(check_money([REFUND, {**CREDIT, "value": 30}]), "windows_overlap")
    assert clash.example == {"day": 30}


def test_days_no_window_covers_are_reported():
    [gap] = of_kind(check_money([REFUND, {**CREDIT, "value": 35}]), "window_gap")

    assert 31 <= gap.example["day"] <= 34
