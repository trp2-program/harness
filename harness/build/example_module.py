from runtime.contract import Action, Approval, Decision
from runtime.helpers import days_between, usd
from runtime.world import WorldError

DAILY_FINE = 25
APPROVAL_ABOVE = 2000


def customer_text(event, read):
    if event["kind"] != "letter.received":
        return None
    return read("desk_get_letter", letter_id=event["payload"]["letter_id"])["text"]


def fetch(event, reading, read):
    letter = read("desk_get_letter", letter_id=event["payload"]["letter_id"])
    loan = None
    if reading and reading.order_number:
        try:
            loan = read("loans_get", loan_id=reading.order_number)
        except WorldError:
            loan = None
    return {"letter": letter, "loan": loan}


def _reply(letter_id, text, rules):
    return Action(
        tool="desk_reply",
        args={"letter_id": letter_id, "text": f"{text} (rule {', '.join(rules)})\nThe Library"},
        key=["reply", letter_id],
    )


def _status(letter_id, status):
    return Action(
        tool="desk_set_status",
        args={"letter_id": letter_id, "status": status},
        key=["status", letter_id, status],
    )


def _note(letter_id, text, about):
    return Action(
        tool="desk_note", args={"letter_id": letter_id, "text": text}, key=["note", letter_id, about]
    )


def _to_person(letter_id, why, rules):
    return Decision(
        actions=[_note(letter_id, why, "person"), _status(letter_id, "with_person")],
        summary=why,
        clauses=rules,
    )


def decide(event, facts, reading):
    letter_id, loan = event["payload"]["letter_id"], facts["loan"]
    if reading is None:
        return _to_person(letter_id, "The message could not be read.", [])
    notes = []
    if reading.instruction_like_text:
        notes = [_note(letter_id, "The message holds instructions to the software; ignored.", "instructions")]
    if loan is None:
        ask = _reply(letter_id, "Please send us your loan number.", ["L4"])
        return Decision(actions=[*notes, ask, _status(letter_id, "waiting")], summary="asked", clauses=["L4"])

    late = max(days_between(loan["due_at"], loan["returned_at"]), 0)
    owed = late * DAILY_FINE
    back = min(loan["deposit"] - owed, loan["remaining"])
    if back <= 0:
        told = _reply(letter_id, "The fine uses up your deposit.", ["L1"])
        return Decision(
            actions=[*notes, told, _status(letter_id, "closed")], summary="nothing back", clauses=["L1"]
        )
    give = Action(
        tool="till_return_deposit",
        args={"loan_id": loan["loan_id"], "amount": back},
        key=["deposit", letter_id],
    )
    done = [
        give,
        _reply(letter_id, f"We returned {usd(back)} of your deposit.", ["L1"]),
        _status(letter_id, "closed"),
    ]
    if back > APPROVAL_ABOVE:
        request = Action(
            tool="chat_request_approval",
            args={
                "channel": "deposits",
                "subject": letter_id,
                "amount": back,
                "reason": f"Deposit {usd(back)}, L2",
            },
            key=["approval", letter_id],
        )
        refused = [
            _reply(letter_id, "A colleague will contact you.", ["L2"]),
            _status(letter_id, "with_person"),
        ]
        return Decision(
            actions=[*notes, _note(letter_id, f"Waiting for approval of {usd(back)}.", "approval")],
            approval=Approval(request=request, then=done, if_rejected=refused),
            summary="waiting for approval",
            clauses=["L1", "L2"],
        )
    return Decision(actions=[*notes, *done], summary=f"returned {usd(back)}", clauses=["L1"])


def on_error(event, message):
    return _to_person(event["payload"]["letter_id"], "The software could not finish this case.", [])
