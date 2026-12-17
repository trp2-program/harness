"""Hand-written checks for the hand-written module: they test the checking itself."""

import copy

from harness.verify.checks import Call, Change, Check, CheckSet
from standin import halden
from standin.world import SERVICE_TOOLS, World, real_order

ORDER = {"order": copy.deepcopy(real_order(halden.ORDERS[0]))}
SITUATION = {
    "virtual_now": "2026-12-14T15:00:00Z",
    "event": {"kind": "ticket.created", "payload": {"ticket_id": "T-1", "order_id": "H-1001"}},
    "reading": {
        "intent": "refund",
        "order_number": "H-1001",
        "items": ["rain jacket"],
        "claims": {"unused": True},
    },
    "reads": {
        "helpdesk_get_ticket": World().helpdesk_get_ticket("T-1"),
        "helpdesk_customer_returns": {"customer": "c-ana", "days": 90, "count": 0},
        "payments_get_order": ORDER,
        "payments_find_orders": {"order_ids": ["H-1001"]},
    },
    "refuse": {},
}


def tools() -> list[dict]:
    import inspect

    types = {str: "string", int: "integer", bool: "boolean"}
    listed = []
    for name in SERVICE_TOOLS:
        params = [p for p in inspect.signature(getattr(World, name)).parameters.values() if p.name != "self"]
        schema = {
            "type": "object",
            "properties": {p.name: {"type": types[p.annotation]} for p in params},
            "required": [p.name for p in params if p.default is inspect.Parameter.empty],
        }
        listed.append({"name": name, "description": "", "inputSchema": schema})
    return listed


def refund(amount, **more):
    return Call(tool="payments_refund", args={"amount": amount, **more})


def status(value):
    return Call(tool="helpdesk_set_status", args={"status": value})


PAID = "reads.payments_get_order.order.lines.L1.{}"


def priced(cents):
    return [Change(path=PAID.format(f), value=cents) for f in ("paid", "list_price", "remaining")]


DELIVERED = "reads.payments_get_order.order.delivered_on"
CHECKS = [
    Check(id="day30", rule_ids=["R1", "R5"], title="day 30", changes=[Change(path=DELIVERED, value="2026-11-14")],
          first=[refund(17200, line_id="L1"), status("solved")]),
    Check(id="day31", rule_ids=["R2"], title="day 31", changes=[Change(path=DELIVERED, value="2026-11-13")],
          first=[status("waiting_on_customer")]),
    Check(id="at_limit", rule_ids=["R10"], title="exactly 250", changes=priced(25800),
          first=[refund(25000), status("solved")]),
    Check(id="over_limit", rule_ids=["R10"], title="a cent over", changes=priced(25801),
          first=[Call(tool="teamchat_request_approval", args={"amount": 25001})],
          after_approval=[refund(25001), status("solved")]),
    Check(id="out_of_stock", rule_ids=["R3"], title="defective, no stock",
          changes=[Change(path="reading.claims", value={"defective": True}),
                   Change(path="refuse.payments_replacement", value="out_of_stock")],
          first=[refund(18000, line_id="L1"), refund(595, line_id="SHIP"), status("solved")]),
    Check(id="injury", rule_ids=["R11"], title="injury",
          changes=[Change(path="reading.claims", value={"injury_or_safety": True})],
          first=[status("with_person")], never=["payments_label"]),
]  # fmt: skip


def check_set() -> CheckSet:
    return CheckSet(
        situation=copy.deepcopy(SITUATION), tools=tools(), checks=[c.model_copy(deep=True) for c in CHECKS]
    )
