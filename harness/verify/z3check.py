"""Looks for money and time rules that contradict each other, with a worked example for each (D39)."""

from itertools import combinations

import z3
from pydantic import BaseModel, Field

AMOUNT_STEPS = ("flat_fee", "percent_deduction", "percent_bonus")
MAX_PAID = 1_000_000  # cents; the largest single item considered


class Finding(BaseModel):
    kind: str
    message: str
    rule_ids: list[str]
    example: dict = Field(default_factory=dict)


def check_money(rules: list[dict]) -> list[Finding]:
    steps = sorted((r for r in rules if r["kind"] in AMOUNT_STEPS), key=lambda r: r["step"])
    caps = [r for r in rules if r["kind"] == "cap"]
    return [*_over_cap(steps, caps), *_below_zero(steps), *_two_limits(rules), *_windows(rules)]


def _amount(paid, steps):
    amount = z3.ToReal(paid)
    for s in steps:
        value = z3.RealVal(str(s["value"]))
        if s["kind"] == "flat_fee":
            amount = amount - value
        elif s["kind"] == "percent_deduction":
            amount = amount * (100 - value) / 100
        else:
            amount = amount * (100 + value) / 100
    return amount


def _smallest(paid, condition) -> int | None:
    solver = z3.Optimize()
    solver.add(paid >= 1, paid <= MAX_PAID, condition)
    solver.minimize(paid)
    return solver.model()[paid].as_long() if solver.check() == z3.sat else None


def _example(steps, paid_cents: int) -> dict:
    value = z3.simplify(_amount(z3.IntVal(paid_cents), steps))
    return {"paid": paid_cents, "amount": round(value.numerator_as_long() / value.denominator_as_long())}


def _over_cap(steps, caps) -> list[Finding]:
    paid, found = z3.Int("paid"), []
    if not any(s["kind"] == "percent_bonus" for s in steps):
        return found
    for cap in caps:
        limit = z3.ToReal(paid) * z3.RealVal(str(cap["value"])) / 100
        # a whole cent over, so rounding alone is never reported
        low = _smallest(paid, _amount(paid, steps) >= limit + 1)
        if low is not None:
            example = _example(steps, low)
            found.append(
                Finding(
                    kind="over_cap",
                    message=f"With every step applied, an item paid at {example['paid']} cents gives back "
                    f"{example['amount']} cents, more than the cap allows.",
                    rule_ids=[*(s["rule_id"] for s in steps), cap["rule_id"]],
                    example=example,
                )
            )
    return found


def _below_zero(steps) -> list[Finding]:
    paid = z3.Int("paid")
    low = _smallest(paid, _amount(paid, steps) < 0) if steps else None
    if low is None:
        return []
    return [
        Finding(
            kind="below_zero",
            message="The fees can be larger than the item; the amount must stop at zero.",
            rule_ids=[s["rule_id"] for s in steps],
            example=_example(steps, low),
        )
    ]


def _two_limits(rules) -> list[Finding]:
    limits = [r for r in rules if r["kind"] == "approval_above"]
    return [
        Finding(
            kind="two_limits",
            message=f"Approval is needed above both {a['value']} and {b['value']} cents for the same case.",
            rule_ids=[a["rule_id"], b["rule_id"]],
        )
        for a, b in combinations(limits, 2)
        if a["condition"] == b["condition"] and a["value"] != b["value"]
    ]


def _windows(rules) -> list[Finding]:
    found, day = [], z3.Int("day")
    groups: dict[str, list[dict]] = {}
    for r in rules:
        if r["kind"] == "window" and r["value_to"] is not None:
            groups.setdefault(r["condition"], []).append(r)
    for windows in groups.values():
        windows.sort(key=lambda w: w["value"])
        for a, b in combinations(windows, 2):
            shared = _first_day(day, _inside(day, a), _inside(day, b))
            if shared is not None and a["outcome"] != b["outcome"]:
                found.append(
                    Finding(
                        kind="windows_overlap",
                        message=f"Day {shared} falls in two windows with different outcomes.",
                        rule_ids=[a["rule_id"], b["rule_id"]],
                        example={"day": shared},
                    )
                )
        last = max(w["value_to"] for w in windows)
        missed = _first_day(
            day,
            day >= int(windows[0]["value"]),
            day <= int(last),
            *(z3.Not(_inside(day, w)) for w in windows),
        )
        if missed is not None:
            found.append(
                Finding(
                    kind="window_gap",
                    message=f"No window covers day {missed}.",
                    rule_ids=[w["rule_id"] for w in windows],
                    example={"day": missed},
                )
            )
    return found


def _inside(day, window):
    return z3.And(day >= int(window["value"]), day <= int(window["value_to"]))


def _first_day(day, *conditions) -> int | None:
    solver = z3.Optimize()
    solver.add(*conditions)
    solver.minimize(day)
    return solver.model()[day].as_long() if solver.check() == z3.sat else None
