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
