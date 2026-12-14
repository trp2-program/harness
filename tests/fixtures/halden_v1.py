"""Test-only Halden Trail module (policy v1). Never shipped, never shown to builders (PLAN M3)."""

from datetime import date

from runtime.contract import Action, Approval, Decision

LABEL_FEE = 8.0
APPROVAL_LIMIT = 250.0
SIGN = "Halden Trail Support"


def customer_text(event, read):
    if event["kind"] != "ticket.created":
        return None
    return read("helpdesk_get_ticket", ticket_id=event["payload"]["ticket_id"])["body"]


def fetch(event, reading, read):
    ticket = read("helpdesk_get_ticket", ticket_id=event["payload"]["ticket_id"])
    order = None
    if reading and reading.order_number:
        try:
            order = read("payments_get_order", order_id=reading.order_number)
        except Exception:
            order = None
    if order is None:
        for email in filter(None, [reading.email if reading else None, ticket["customer_email"]]):
            found = read("payments_find_orders", email=email)["orders"]
            if len(found) == 1:
                order = read("payments_get_order", order_id=found[0])
                break
    returns = read(
        "helpdesk_customer_returns",
        email=order["customer_email"] if order else ticket["customer_email"],
        days=90,
    )["count"]
    return {"ticket": ticket, "order": order, "returns_90": returns}


def decide(event, facts, reading) -> Decision:
    t = facts["ticket"]
    tid = t["ticket_id"]

    def reply(text, clauses):
        body = f"{text}\n\nPolicy: {', '.join(clauses)}.\n{SIGN}"
        return Action(tool="helpdesk_reply", args={"ticket_id": tid, "body": body}, key=["reply", tid])

    def status(s):
        return Action(tool="helpdesk_set_status", args={"ticket_id": tid, "status": s}, key=["status", tid])

    def note(text, tag):
        return Action(tool="helpdesk_note", args={"ticket_id": tid, "body": text}, key=["note", tid, tag])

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

    if c.injury_or_safety or c.legal_threat or (order and order["open_dispute"]) or facts["returns_90"] > 3:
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
    day = (opened - date.fromisoformat(order["delivered"])).days
    oid, lid = order["order_id"], line["line_id"]
    remaining = round(line["price_paid"] - line["refunded"], 2)
    value = remaining
    clauses = []
    if part:
        total = sum(p["list_price"] for p in line["kit_parts"])
        value = round(line["price_paid"] * part["list_price"] / total, 2)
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
                args={"order_id": oid, "amount": order["shipping_fee"], "shipping": True},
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
                Action(tool="payments_label", args={"order_id": oid, "free": True}, key=["label", tid]),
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
        amount = round(amount * 0.85, 2)
        clauses.append("R7")
    amount = round(min(amount - LABEL_FEE, remaining), 2)
    clauses += ["R5", "R6"]
    label = Action(tool="payments_label", args={"order_id": oid, "free": False}, key=["label", tid])

    if order["gift"] or c.is_gift_recipient:
        money = Action(
            tool="payments_credit",
            args={"email": t["customer_email"], "amount": amount, "order_id": oid},
            key=["credit", tid, lid],
        )
        words, clauses = f"As a gift return, we have issued ${amount:.2f} in store credit", ["R8"] + clauses
    elif day <= 30:
        money = Action(
            tool="payments_refund",
            args={"order_id": oid, "line_id": lid, "amount": amount},
            key=["refund", tid, lid],
        )
        words, clauses = f"We have refunded ${amount:.2f} to your original payment method", ["R1"] + clauses
    elif day <= 60:
        return Decision(
            actions=pre
            + [
                reply(
                    f"This return is past 30 days, so we can offer ${amount:.2f} in store credit "
                    "or an exchange. Which would you like?",
                    ["R2", "R5"],
                ),
                status("waiting_on_customer"),
            ],
            summary=f"offered ${amount:.2f} credit or exchange",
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
                "channel": "#refund-approvals",
                "amount": amount,
                "summary": f"Ticket {tid}, order {oid}: ${amount:.2f} ({', '.join(clauses)})",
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
            actions=pre + [note(f"Waiting for approval of ${amount:.2f} (R10).", "approval")],
            approval=Approval(request=ask, then=done, if_rejected=rejected),
            summary=f"approval requested for ${amount:.2f}",
            clauses=clauses,
        )
    return Decision(actions=pre + done, summary=f"{money.tool} ${amount:.2f}", clauses=clauses)


def _match(order, items):
    words = [w.lower() for w in items]
    for line in order["lines"]:
        for part in line["kit_parts"] or []:
            if any(part["part"] in w or w in part["part"] for w in words):
                return line, part
    for line in order["lines"]:
        name = line["name"].lower()
        if any(w in name or name in w for w in words):
            return line, None
    if len(order["lines"]) == 1 and not words:
        return order["lines"][0], None
    return None, None
