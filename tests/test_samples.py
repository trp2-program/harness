import inspect
import json

from harness.build.gate import Verdict
from harness.build.samples import client_situation, probe, schedule_cases, with_examples
from harness.build.services import as_text, read_example
from harness.discovery.mold import Mold, Rule
from harness.models.pool import Completion
from harness.verify.checks import Failure
from standin import corvo

TODAY = "2026-12-14T09:00:00Z"


def corvo_tools() -> list[dict]:
    tools = []
    for name in corvo.TOOLS:
        params = [
            p
            for p in inspect.signature(getattr(corvo.CorvoWorld, name)).parameters.values()
            if p.name != "self"
        ]
        tools.append({
            "name": name,
            "description": (getattr(corvo.CorvoWorld, name).__doc__ or "").strip(),
            "inputSchema": {"properties": {p.name: {"type": "string"} for p in params},
                            "required": [p.name for p in params if p.default is inspect.Parameter.empty]},
        })  # fmt: skip
    return tools


class PracticeCopy:
    def __init__(self):
        self.world, self.called = corvo.CorvoWorld(), []

    async def call(self, tool, **args):
        self.called.append(tool)
        return getattr(self.world, tool)(**args)


def corvo_mold() -> Mold:
    rules = [Rule(id=r, text=t, quote=t, params={}) for r, t in corvo.RULES.items()]
    return Mold(product_id="corvo", version="1.0.0", client_name=corvo.NAME, brief=corvo.REQUEST, rules=rules)


async def test_the_practice_copy_answers_every_unknown_read_starting_from_the_date_alone():
    """Renewals due today give account ids, an account gives an email, and the email finds the account."""
    practice = PracticeCopy()

    found = await probe(practice, corvo_tools(), TODAY)

    assert set(found) == {"billing_due_renewals", "billing_get_account", "billing_find_accounts"}
    assert found["billing_due_renewals"]["renewals"][0]["card_expires"]
    assert found["billing_find_accounts"]["accounts"]
    assert not {c for c in practice.called if not c.startswith("billing_")}


async def test_a_real_answer_is_what_the_builders_are_shown():
    tools = with_examples(corvo_tools(), await probe(PracticeCopy(), corvo_tools(), TODAY))
    due = next(t for t in tools if t["name"] == "billing_due_renewals")

    assert read_example(due)["renewals"][0]["account_id"].startswith("CN-")
    assert '"card_expires"' in as_text(tools)


def test_a_scheduled_delivery_the_spec_names_gets_a_case_and_a_line_for_the_builders():
    mold = corvo_mold()
    mold.rules.append(
        Rule(id="R10", text="The renewal job arrives as schedule.renewals at 06:00.", quote="x", params={})
    )

    cases = schedule_cases(mold)

    assert [(c.id, c.changes[0].value["kind"]) for c in cases] == [("S1", "schedule.renewals")]
    assert 'event["kind"] == "schedule.renewals"' in as_text(corvo_tools(), ["schedule.renewals"])


def test_a_crash_on_scheduled_work_is_not_safe_but_one_on_a_ticket_is():
    def crashed(check_id):
        failure = Failure(check_id=check_id, rule_ids=[], kind="caught", detail="x", hint="x")
        return Verdict(passed=False, checks=1, failures=[failure])

    assert crashed("C1").safe
    assert not crashed("S1").safe


class Writes:
    def __init__(self, answer):
        self.answer = answer

    async def complete(self, role, messages, schema, max_tokens=0):
        return Completion(text=json.dumps(self.answer), model="m", input_tokens=1, output_tokens=1)


async def test_the_starting_case_is_this_clients_own_and_keeps_every_example_shape():
    tools = with_examples(corvo_tools(), await probe(PracticeCopy(), corvo_tools(), TODAY))
    account = read_example(next(t for t in tools if t["name"] == "billing_get_account"))
    mine = {**account, "account": {**account["account"], "account_id": "CN-7", "email": "zoe@example.com"}}
    answer = {
        "event_payload_json": json.dumps({"ticket_id": "T-7", "order_id": ""}),
        "reading_json": json.dumps({"intent": "refund", "email": "zoe@example.com"}),
        "reads": [
            {"tool": "billing_get_account", "answer_json": json.dumps(mine)},
            {"tool": "billing_due_renewals", "answer_json": json.dumps({"wrong": "shape"})},
        ],
    }

    situation = await client_situation(Writes(answer), corvo_mold(), tools, TODAY)

    assert situation["reads"]["billing_get_account"]["account"]["account_id"] == "CN-7"
    assert "renewals" in situation["reads"]["billing_due_renewals"]
    assert situation["event"]["payload"] == {"ticket_id": "T-7", "order_id": ""}
    assert situation["reading"]["email"] == "zoe@example.com"
    assert situation["virtual_now"] == TODAY


async def test_an_answer_left_out_of_the_starting_case_is_asked_for_again():
    class Forgets(Writes):
        async def complete(self, role, messages, schema, max_tokens=0):
            missed = "still missing" in messages[-1]["content"]
            reads = [{"tool": "billing_get_account", "answer_json": json.dumps(mine)}] if missed else []
            text = json.dumps({**self.answer, "reads": reads})
            return Completion(text=text, model="m", input_tokens=1, output_tokens=1)

    tools = with_examples(corvo_tools(), await probe(PracticeCopy(), corvo_tools(), TODAY))
    account = read_example(next(t for t in tools if t["name"] == "billing_get_account"))
    mine = {**account, "account": {**account["account"], "account_id": "CN-8"}}
    answer = {"event_payload_json": "{}", "reading_json": json.dumps({"intent": "refund"})}

    situation = await client_situation(Forgets(answer), corvo_mold(), tools, TODAY)

    assert situation["reads"]["billing_get_account"]["account"]["account_id"] == "CN-8"


def test_a_scheduled_delivery_heard_in_the_interview_is_kept_when_the_spec_paraphrases_it():
    """The spec writer turned "arrives as schedule.renewals each morning" into "each morning charge" (E7)."""
    from harness.discovery.mold import scheduled_in

    heard = scheduled_in("The renewal job arrives as schedule.renewals each morning. See schedule.renewals.")
    mold = corvo_mold().model_copy(update={"events": heard})

    assert heard == ["schedule.renewals"]
    assert [c.title for c in schedule_cases(mold)] == ["the schedule.renewals delivery"]


async def test_the_bench_refuses_a_call_naming_no_ticket_as_the_real_services_do():
    """The renewal job noted on no ticket; the live service refused it and nothing was charged (E7)."""
    import pytest

    from harness.verify.checks import FakeWorld
    from runtime.world import WorldError

    world = FakeWorld(corvo_tools(), {"reads": {}, "refuse": {}})

    with pytest.raises(WorldError, match="ticket_id"):
        await world.call("helpdesk_note", ticket_id="", text="renewals done", idempotency_key="k")
    assert await world.call("helpdesk_note", ticket_id="T-1", text="ok", idempotency_key="k2")


RENEWALS = """
from runtime.contract import Action, Decision

def customer_text(event, read):
    return None


def fetch(event, reading, read):
    if event["kind"] == "ticket.created":
        return {}
    return READ


def decide(event, facts, reading):
    actions = [
        Action(tool="billing_charge_renewal", args={"account_id": r["account_id"], "amount": r["price"]},
               key=["renewal", r["account_id"]])
        for r in facts.get("renewals", [])
    ]
    return Decision(status="handled", summary="renewals run", actions=actions)


def on_error(event, error):
    return None
"""


async def renewal_checks():
    from harness.verify.checks import CheckSet

    tools = with_examples(corvo_tools(), await probe(PracticeCopy(), corvo_tools(), TODAY))
    reads = {t["name"]: read_example(t) for t in tools if t["name"].startswith(("billing_", "helpdesk_get"))}
    situation = {"event": {"kind": "schedule.renewals", "payload": {}}, "reading": None, "reads": reads,
                 "virtual_now": TODAY}  # fmt: skip
    mold = corvo_mold().model_copy(update={"events": ["schedule.renewals"]})
    return CheckSet(situation=situation, tools=tools, checks=[c.model_copy(update={"open": True})
                                                              for c in schedule_cases(mold)])  # fmt: skip


LOOKED = RENEWALS.replace("READ", 'read("billing_due_renewals", date="x")')


async def test_scheduled_work_that_reads_nothing_has_done_nothing():
    """Corvo run 3 read nothing for the renewal job, charged nobody, and its open case passed it (E7)."""
    from harness.verify.checks import run_checks
    from tests.test_checks import module_from

    checks = await renewal_checks()

    blind = await run_checks(module_from(RENEWALS.replace("READ", "{}")), checks)
    looked = await run_checks(module_from(LOOKED), checks)

    assert [(f.check_id, f.kind) for f in blind] == [("S1", "idle")]
    assert looked == []


async def test_asking_to_move_more_than_any_figure_the_services_show_blocks_a_release():
    """Corvo run 6 released a module that took a yearly price for a monthly one and asked for $1,137 (E7)."""
    from harness.build.gate import blocks
    from harness.verify.checks import run_checks
    from tests.test_checks import module_from

    inflated = LOOKED.replace(
        'return Decision(status="handled", summary="renewals run", actions=actions)',
        'ask = Action(tool="teamchat_request_approval", key=["big"], args={"channel": "billing", '
        '"subject": "renewals", "amount": 12 * max(r["price"] for r in facts["renewals"]), "reason": "r"})\n'
        '    return Decision(summary="renewals run", approval=Approval(request=ask, then=actions))',
    ).replace("import Action, Decision", "import Action, Approval, Decision")

    found = await run_checks(module_from(inflated), await renewal_checks())

    assert [(f.check_id, f.kind) for f in found] == [("S1", "excess")]
    assert blocks("excess", "S1")


async def test_a_summary_of_scheduled_work_gives_the_total_it_moved():
    """Corvo run 6 posted the renewal summary without the $156.00 it charged (E7)."""
    from harness.verify.checks import run_checks
    from tests.test_checks import module_from

    def posting(text):
        return LOOKED.replace(
            'return Decision(status="handled", summary="renewals run", actions=actions)',
            "total = sum(a.args['amount'] for a in actions)\n"
            '    post = Action(tool="teamchat_post", key=["summary"], '
            f'args={{"channel": "billing", "text": {text}}})\n'
            '    return Decision(summary="renewals run", actions=[*actions, post])',
        )

    checks = await renewal_checks()
    silent = await run_checks(module_from(posting('f"{len(actions)} renewals charged"')), checks)
    total = 'f"{len(actions)} charged, ${total / 100:,.2f} in all"'
    told = await run_checks(module_from(posting(total)), checks)

    assert [(f.check_id, f.kind) for f in silent] == [("S1", "unstated")]
    assert told == []


async def test_a_starting_case_sent_as_json_objects_and_not_strings_is_still_used():
    tools = with_examples(corvo_tools(), await probe(PracticeCopy(), corvo_tools(), TODAY))
    account = read_example(next(t for t in tools if t["name"] == "billing_get_account"))
    answer = {
        "event_payload_json": {"ticket_id": "T-7"},
        "reading_json": {"intent": "refund"},
        "reads": [{"tool": "billing_get_account", "answer_json": account}],
    }

    situation = await client_situation(Writes(answer), corvo_mold(), tools, TODAY)

    assert situation["event"]["payload"] == {"ticket_id": "T-7"}


async def test_scheduled_work_that_charges_is_checked_without_a_reading_to_reword():
    """Corvo rehearsal 5: the money reruns edited the reading, which a scheduled case does not have, so every
    build crashed on S1 and nothing was released (E7)."""
    from harness.verify.checks import CheckSet, run_checks
    from tests.test_checks import module_from

    tools = with_examples(corvo_tools(), await probe(PracticeCopy(), corvo_tools(), TODAY))
    reads = {t["name"]: read_example(t) for t in tools if t["name"].startswith(("billing_", "helpdesk_get"))}
    situation = {"event": {"kind": "ticket.created", "payload": {"ticket_id": "T-1"}},
                 "reading": {"intent": "refund"}, "reads": reads, "virtual_now": TODAY}  # fmt: skip
    mold = corvo_mold().model_copy(update={"events": ["schedule.renewals"]})
    checks = CheckSet(situation=situation, tools=tools, checks=[c.model_copy(update={"open": True})
                                                                for c in schedule_cases(mold)])  # fmt: skip
    charges = module_from(RENEWALS.replace("READ", 'read("billing_due_renewals", date="x")'))

    assert [(f.check_id, f.kind) for f in await run_checks(charges, checks) if f.check_id == "S1"] == []


def test_builders_see_the_values_a_clients_tool_allows_and_no_note_that_contradicts_them():
    from harness.build.services import as_text

    status = {"type": "string", "enum": ["open", "pending", "solved", "closed"]}
    tool = {
        "name": "helpdesk_set_status",
        "description": "Set a ticket's status: open, pending, solved or closed.",
        "inputSchema": {
            "properties": {"ticket_id": {"type": "string"}, "status": status, "idempotency_key": {}}
        },
    }

    [line] = [line for line in as_text([tool]).splitlines() if "set_status" in line]

    assert '"pending"' in line
    assert "with_person" not in line
