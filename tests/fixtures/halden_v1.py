"""Test-only Halden Trail module (policy v1). Never shipped, never shown to builders (PLAN M3)."""

from datetime import date

from runtime.contract import Action, Approval, Decision
from runtime.world import WorldError

LABEL_FEE = 800  # cents, like every amount here
APPROVAL_LIMIT = 25000
SIGN = "Halden Trail Support"


def customer_text(event, read):
    if event["kind"] != "ticket.created":
        return None
    return read("helpdesk_get_ticket", ticket_id=event["payload"]["ticket_id"])["text"]


def fetch(event, reading, read):
    ticket_id = event["payload"]["ticket_id"]
    ticket = {**read("helpdesk_get_ticket", ticket_id=ticket_id)["ticket"], "ticket_id": ticket_id}
    order = None
    if reading and reading.order_number:
        try:
            order = read("payments_get_order", order_id=reading.order_number)["order"]
        except WorldError:
            order = None
    if order is None:
        for email in filter(None, [reading.email if reading else None, ticket["email"]]):
            found = read("payments_find_orders", query=email)["order_ids"]
            if len(found) == 1:
                order = read("payments_get_order", order_id=found[0])["order"]
                break
    customer = order["customer"] if order else ticket["customer"]
    returns = read("helpdesk_customer_returns", customer=customer, days=90)["count"]
    return {"ticket": ticket, "order": order, "returns_90": returns}


def usd(cents):
    return f"${cents / 100:.2f}"


def decide(event, facts, reading) -> Decision:
    t = facts["ticket"]
    tid = t["ticket_id"]

    def reply(text, clauses):
        body = f"{text}\n\nPolicy: {', '.join(clauses)}.\n{SIGN}"
        return Action(tool="helpdesk_reply", args={"ticket_id": tid, "text": body}, key=["reply", tid])

    def status(s):
        return Action(
            tool="helpdesk_set_status", args={"ticket_id": tid, "status": s}, key=["status", tid, s]
        )

    def note(text, tag):
        return Action(tool="helpdesk_note", args={"ticket_id": tid, "text": text}, key=["note", tid, tag])

    def to_person(why, clauses):
        return Decision(
            actions=[note(why, "person"), status("with_person")],
            summary=f"handed to a person: {why}",
            clauses=clauses,
        )

    if reading is None:
        return to_person("could not read the message", [])

    pre = (
        [note("Message contains text addressed to the software (instruction-like); ignored.", "instruction")]
        if reading.instruction_like_text
        else []
    )
    order = facts["order"]
    c = reading.claims

    if c.injury_or_safety or c.legal_threat or (order and order["dispute_open"]) or facts["returns_90"] > 3:
        d = to_person("R11 applies (safety, legal, dispute or more than 3 returns in 90 days)", ["R11"])
        d.actions = pre + d.actions
        return d

    if order is None:
        return Decision(
            actions=pre
            + [
                reply(
                    "Please send your order number or the email address used on the order "
                    "so we can look into your return.",
                    ["R9"],
                ),
                status("waiting_on_customer"),
            ],
            summary="asked for order number",
            clauses=["R9"],
        )

    line, part = _match(order, reading.items)
    if line is None:
        d = to_person("could not tell which item is being returned", [])
        d.actions = pre + d.actions
        return d

    opened = date.fromisoformat(t["created_at"][:10])
    day = (opened - date.fromisoformat(order["delivered_on"][:10])).days
    oid, lid, ship = order["id"], line["line_id"], order["lines"]["SHIP"]
    remaining = line["remaining"]
    value = remaining
    clauses = []
    if part:
        total = sum(p["list_price"] for p in line["parts"])
        value = (line["paid"] * part["list_price"] + total // 2) // total
        clauses.append("R12")
    company_error = c.defective or c.damaged_on_arrival or c.wrong_item

    if company_error and day <= 365:
        refund_all = [
            Action(
                tool="payments_refund",
                args={"order_id": oid, "line_id": lid, "amount": min(value, remaining)},
                key=["refund", tid, lid],
            ),
            Action(
                tool="payments_refund",
                args={"order_id": oid, "line_id": ship["line_id"], "amount": ship["remaining"]},
                key=["refund-shipping", tid],
            ),
        ]
        return Decision(
            actions=pre
            + [
                Action(
                    tool="payments_replacement",
                    args={"order_id": oid, "line_id": lid},
                    key=["replace", tid, lid],
                    else_actions=refund_all,
                ),
                Action(
                    tool="payments_label",
                    args={"order_id": oid, "line_id": lid, "free": True},
                    key=["label", tid],
                ),
                reply(
                    "Sorry about that. We are sending a replacement and a free return label. "
                    "If it is out of stock we will refund the item and the shipping in full.",
                    ["R3", "R5"],
                ),
                status("solved"),
            ],
            summary="replacement with free label",
            clauses=["R3", "R5"],
        )

    if line["final_sale"]:
        return Decision(
            actions=pre
            + [reply("This item was a final-sale item, so it cannot be returned.", ["R4"]), status("solved")],
            summary="declined: final sale",
            clauses=["R4"],
        )

    if not c.unused:
        d = to_person("item may be used; needs a person to check condition", ["R1"])
        d.actions = pre + d.actions
        return d

    amount = value
    if c.missing_parts:
        amount = (amount * 85 + 50) // 100
        clauses.append("R7")
    amount = min(amount - LABEL_FEE, remaining)
    clauses += ["R5", "R6"]
    label = Action(
        tool="payments_label", args={"order_id": oid, "line_id": lid, "free": False}, key=["label", tid]
    )

    if order["gift"] or c.is_gift_recipient:
        money = Action(
            tool="payments_credit",
            args={"order_id": oid, "line_id": lid, "customer": t["customer"], "amount": amount},
            key=["credit", tid, lid],
        )
        words, clauses = f"As a gift return, we have issued {usd(amount)} in store credit", ["R8"] + clauses
    elif day <= 30:
        money = Action(
            tool="payments_refund",
            args={"order_id": oid, "line_id": lid, "amount": amount},
            key=["refund", tid, lid],
        )
        words, clauses = f"We have refunded {usd(amount)} to your original payment method", ["R1"] + clauses
    elif day <= 60:
        return Decision(
            actions=pre
            + [
                reply(
                    f"This return is past 30 days, so we can offer {usd(amount)} in store credit "
                    "or an exchange. Which would you like?",
                    ["R2", "R5"],
                ),
                status("waiting_on_customer"),
            ],
            summary=f"offered {usd(amount)} credit or exchange",
            clauses=["R2", "R5"],
        )
    else:
        return Decision(
            actions=pre
            + [reply("This return is past 60 days, so we cannot accept it.", ["R2"]), status("solved")],
            summary="declined: past 60 days",
            clauses=["R2"],
        )

    words += " (less the $8 return label fee)."
    done = [money, label, reply(words, clauses), status("solved")]
    if amount > APPROVAL_LIMIT:
        clauses.append("R10")
        done[2] = reply(words, clauses)
        ask = Action(
            tool="teamchat_request_approval",
            args={
                "channel": "refund-approvals",
                "subject": tid,
                "amount": amount,
                "reason": f"Order {oid}: {usd(amount)} ({', '.join(clauses)})",
            },
            key=["approval", tid, lid],
        )
        rejected = [
            reply(
                "Our team reviewed your return and could not approve this refund; a team member will "
                "follow up.",
                ["R10"],
            ),
            status("with_person"),
        ]
        return Decision(
            actions=pre + [note(f"Waiting for approval of {usd(amount)} (R10).", "approval")],
            approval=Approval(request=ask, then=done, if_rejected=rejected),
            summary=f"approval requested for {usd(amount)}",
            clauses=clauses,
        )
    return Decision(actions=pre + done, summary=f"{money.tool} {usd(amount)}", clauses=clauses)


def _match(order, items):
    words = [w.lower() for w in items]
    lines = [line for line in order["lines"].values() if line["line_id"] != "SHIP"]
    for line in lines:
        for part in line["parts"]:
            if any(part["name"] in w or w in part["name"] for w in words):
                return line, part
    for line in lines:
        name = line["name"].lower()
        if any(w in name or name in w for w in words):
            return line, None
    if len(lines) == 1 and not words:
        return lines[0], None
    return None, None


def on_error(event, message):
    tid = event["payload"].get("ticket_id", "")
    return Decision(
        actions=[
            Action(tool="helpdesk_note", args={"ticket_id": tid, "text": "Could not finish this ticket."},
                   key=["note", tid, "error"]),
            Action(tool="helpdesk_set_status", args={"ticket_id": tid, "status": "with_person"},
                   key=["status", tid, "with_person"]),
        ],
        summary=f"handed to a person: {message[:200]}",
    )  # fmt: skip
