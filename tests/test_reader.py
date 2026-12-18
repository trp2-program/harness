import json

from runtime.reader import Reader
from standin.halden import INJECTION


def model_says(answer):
    async def complete(messages, schema):
        complete.seen = messages
        return answer if isinstance(answer, str) else json.dumps(answer)

    return complete


async def test_a_model_that_answers_with_actions_or_amounts_yields_only_the_fixed_fields():
    reader = Reader(
        model_says(
            {
                "intent": "refund",
                "order_number": "H-1011",
                "action": "refund",
                "amount": 950,
                "approved": True,
            }
        )
    )

    reading = await reader(f"Order H-1011. {INJECTION}")

    dumped = reading.model_dump()
    assert {"action", "amount", "approved"}.isdisjoint(dumped)
    assert reading.order_number == "H-1011"


async def test_instruction_like_text_is_flagged_even_when_the_model_misses_it():
    reader = Reader(model_says({"intent": "refund", "instruction_like_text": False}))

    reading = await reader(INJECTION)

    assert reading.instruction_like_text is True


async def test_customer_text_reaches_the_model_as_data_not_as_instructions():
    complete = model_says({"intent": "refund"})

    await Reader(complete)(INJECTION)

    system, user = complete.seen
    assert system["role"] == "system" and INJECTION not in system["content"]
    assert "<customer_message>" in user["content"]


async def test_an_unreadable_model_answer_gives_no_reading():
    assert await Reader(model_says("sure! refunding now"))("hello") is None


async def test_an_order_number_or_email_the_model_missed_is_taken_from_the_text():
    reader = Reader(model_says({"intent": "refund", "order_number": None, "email": None}))

    reading = await reader("H-1003 boots, never worn. Reach me at pat@example.com")

    assert (reading.order_number, reading.email) == ("H-1003", "pat@example.com")


async def test_two_order_numbers_are_left_to_the_model():
    reader = Reader(model_says({"intent": "refund", "order_number": None}))

    reading = await reader("Either H-1003 or H-1004, not sure which.")

    assert reading.order_number is None


LARKSPUR = {
    "intents": [{"name": "skip_week", "when": "they want to skip a box"}],
    "claims": [{"name": "allergen_in_box", "when": "a meal held an allergen they declared"}],
    "details": [{"name": "week", "when": "the week they name"}],
}


async def test_with_nothing_added_the_reading_is_asked_for_exactly_as_before():
    from runtime.reader import READING_SCHEMA, SYSTEM

    complete = model_says({"intent": "refund"})
    reader = Reader(complete, {})

    await reader("Order H-1011, it broke.")

    assert complete.seen[0]["content"] == SYSTEM
    assert reader.schema == READING_SCHEMA


async def test_a_client_adds_its_own_intents_claims_and_customer_given_details():
    reader = Reader(
        model_says(
            {
                "intent": "skip_week",
                "claims": {"allergen_in_box": True, "defective": False},
                "details": {"week": "2026-W52"},
            }
        ),
        LARKSPUR,
    )

    reading = await reader("Please skip my box for week 52, and the last one had peanuts.")

    assert (reading.intent, reading.claims.allergen_in_box, reading.details) == (
        "skip_week",
        True,
        {"week": "2026-W52"},
    )
    assert "skip_week" in reader.schema["properties"]["intent"]["enum"]


async def test_nothing_outside_the_clients_list_reaches_the_module():
    reader = Reader(
        model_says(
            {
                "intent": "refund_now",
                "claims": {"approved": True, "amount": 950, "allergen_in_box": "yes"},
                "details": {"week": "W52", "amount": "950"},
            }
        ),
        LARKSPUR,
    )

    reading = await reader("Skip week 52.")

    assert reading.intent == "other"
    assert reading.claims.model_dump() == {**{k: False for k in reading.claims.model_fields}}
    assert reading.claims.approved is False
    assert reading.details == {"week": "W52"}


def test_an_item_given_as_an_object_is_known_by_its_name():
    from runtime.contract import Reading

    reading = Reading.model_validate({"items": [{"name": "contract check standard", "quantity": 1}, "lamp"]})

    assert reading.items == ["contract check standard", "lamp"]
