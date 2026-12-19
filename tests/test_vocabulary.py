import json

from harness.discovery.mold import Mold
from harness.discovery.vocabulary import reading_for, tidy
from harness.models.pool import Completion


def tool(name, *args):
    return {
        "name": name,
        "description": "",
        "inputSchema": {"properties": {a: {} for a in (*args, "idempotency_key")}},
    }


LARKSPUR_TOOLS = [
    tool("helpdesk_reply", "ticket_id", "text"),
    tool("orders_subscription_skip", "week", "subscription_id"),
    tool("orders_subscription_cancel", "subscription_id"),
    tool("orders_update_address", "address", "order_id"),
    tool("payments_refund", "amount", "reason", "order_id"),
]
MOLD = Mold(product_id="p", version="1.0.0", client_name="Larkspur", brief="meal kits", rules=[])


class Answers:
    def __init__(self, answer):
        self.answer, self.schemas = answer, []

    async def complete(self, role, messages, schema=None, max_tokens=0):
        self.schemas.append(schema)
        if isinstance(self.answer, Exception):
            raise self.answer
        return Completion(json.dumps(self.answer), "fake", 1, 1)


async def test_a_client_gets_the_intents_claims_and_customer_given_details_its_rules_need():
    models = Answers(
        {
            "intents": [
                {"name": "Skip Week", "when": "skip a box"},
                {"name": "refund", "when": "money back"},
            ],
            "claims": [{"name": "allergen_in_box", "when": "an allergen they declared"}],
            "details": [{"name": "week", "when": "the week"}, {"name": "amount", "when": "what they want"}],
        }
    )

    added = await reading_for(models, MOLD, LARKSPUR_TOOLS)

    assert added == {
        "intents": [{"name": "skip_week", "when": "skip a box"}],
        "claims": [{"name": "allergen_in_box", "when": "an allergen they declared"}],
        "details": [{"name": "week", "when": "the week"}],
    }
    assert models.schemas[0]["properties"]["details"]["items"]["properties"]["name"]["enum"] == [
        "address",
        "week",
    ]


async def test_without_an_answer_the_fixed_reading_stays():
    async def no_wait(_s):
        return None

    assert await reading_for(Answers(RuntimeError("down")), MOLD, LARKSPUR_TOOLS, sleep=no_wait) == {}


def test_builders_are_told_what_the_reading_adds_for_this_client():
    from harness.build.builder import mold_as_text

    mold = MOLD.model_copy(update={"reading": {"details": [{"name": "week", "when": "the week they name"}]}})

    assert 'reading.details.get("week")' in mold_as_text(mold)
    assert "READING" not in mold_as_text(MOLD)


def test_a_starting_reading_holds_no_amount_or_field_the_clients_reading_lacks():
    from harness.build.samples import within_reading

    written = {
        "intent": "refund",
        "claims": {"defective": True, "angry": True},
        "details": {"requested_amount": "5000"},
    }

    kept = within_reading(written, MOLD)

    assert "details" not in kept
    assert kept["claims"] == {"defective": True}


def test_only_a_client_with_details_has_builders_ask_the_customer_for_a_missing_one():
    from harness.build.builder import PROMPT, mold_as_text

    with_details = MOLD.model_copy(update={"reading": {"details": [{"name": "week", "when": "the week"}]}})

    assert "ask the customer for it" in mold_as_text(with_details)
    assert "ask the customer for it" not in mold_as_text(MOLD) + PROMPT


def test_a_fact_the_software_looks_up_is_never_asked_of_the_reader():
    names = ["spoiled", "within_7_days", "after_cutoff", "large_refund", "office_customer", "photo_provided"]
    raw = {"claims": [{"name": n, "when": ""} for n in names]}

    assert [c["name"] for c in tidy(raw, [])["claims"]] == ["spoiled", "photo_provided"]
