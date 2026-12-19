import json

import httpx
import pytest

from harness.discovery.interview import Interview
from harness.models.pool import NoCapacity
from runtime.world import WorldClient, WorldError
from standin.halden import RULES
from standin.world import StandIn, build_server


class FollowUps:
    """Stands in for the model pool: proposes the given follow-up questions, or has no quota left."""

    def __init__(self, *questions, empty=False):
        self.questions = list(questions)
        self.empty = empty

    async def complete(self, role, messages, schema=None, max_tokens=1024):
        from harness.models.pool import Completion

        if self.empty:
            raise NoCapacity("no model available")
        asked, self.questions = self.questions, []
        return Completion(json.dumps({"questions": asked}), "fake", 10, 5)


@pytest.fixture
async def client_side(tmp_path):
    standin = StandIn()
    app = build_server(standin).streamable_http_app(json_response=True, stateless_http=True, host="0.0.0.0")
    async with app.router.lifespan_context(app):
        http = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://world.test")
        standin.world = WorldClient("https://world.test/mcp", "factory", client=http)
        standin.log = tmp_path / "conversation.jsonl"
        yield standin


async def test_every_rule_the_people_know_is_heard_without_any_model(client_side):
    talk = await Interview(client_side.world, FollowUps(empty=True), client_side.log).run()

    heard = " ".join(e["answer"] for e in talk.entries if e["kind"] == "person")
    missing = [r for r, text in RULES.items() if text not in heard]
    assert missing == []


async def test_questions_stay_within_the_limit_so_some_are_left_for_the_change_order(client_side):
    many = [{"persona_id": "ivy", "question": f"What is the return rule number {i}?"} for i in range(100)]

    await Interview(client_side.world, FollowUps(*many), client_side.log, limit=45).run()

    assert len(client_side.questions) == 45


async def test_a_follow_up_the_model_proposes_is_asked_once_and_to_a_real_person(client_side):
    good = {"persona_id": "tomas", "question": "Does the $8 label fee apply per item or per return?"}
    nobody = {"persona_id": "zed", "question": "Who are you?"}

    await Interview(client_side.world, FollowUps(good, good, nobody), client_side.log).run()

    asked = [(q["persona_id"], q["question"]) for q in client_side.questions]
    assert asked.count((good["persona_id"], good["question"])) == 1
    assert "zed" not in {p for p, _ in asked}


async def test_the_log_keeps_every_question_and_the_policy_page_with_ids(client_side):
    talk = await Interview(client_side.world, FollowUps(empty=True), client_side.log).run()

    logged = [json.loads(line) for line in client_side.log.read_text(encoding="utf-8").splitlines()]
    assert logged == talk.entries
    assert len({e["id"] for e in logged}) == len(logged)
    assert [e["page_id"] for e in logged if e["kind"] == "policy"] == ["returns-policy"]
    assert sum(e["kind"] == "person" for e in logged) == len(client_side.questions)


async def test_an_interview_cut_short_goes_on_from_its_log_without_asking_again(client_side):
    await Interview(client_side.world, FollowUps(empty=True), client_side.log).run()
    asked = len(client_side.questions)

    again = await Interview(client_side.world, FollowUps(empty=True), client_side.log).run()

    assert len(client_side.questions) == asked
    assert len([e for e in again.entries if e["kind"] == "person"]) == asked


@pytest.fixture
async def corvo_side(tmp_path):
    from standin import corvo

    standin = StandIn(client=corvo.CLIENT)
    app = build_server(standin).streamable_http_app(json_response=True, stateless_http=True, host="0.0.0.0")
    async with app.router.lifespan_context(app):
        http = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://world.test")
        standin.world = WorldClient("https://world.test/mcp", "factory", client=http)
        standin.log = tmp_path / "conversation.jsonl"
        yield standin


async def test_a_rule_only_one_person_keeps_is_heard_by_asking_each_person_for_one(corvo_side):
    talk = await Interview(corvo_side.world, FollowUps(empty=True), corvo_side.log).run()

    said = " ".join(e["answer"] for e in talk.entries)
    assert "C7" in said
    assert sum(1 for q in corvo_side.questions if "only you apply" in q["question"]) == 3


class Cut:
    """The client's world with one tool out of order."""

    def __init__(self, world, tool, message):
        self.world, self.tool, self.message = world, tool, message

    async def call(self, tool, **arguments):
        if tool == self.tool:
            raise WorldError(self.message)
        return await self.world.call(tool, **arguments)

    async def list_tools(self):
        return await self.world.list_tools()


async def test_an_outage_while_reading_the_policies_stops_the_order_instead_of_dropping_them(client_side):
    cut = Cut(client_side.world, "policy_read", "HTTP 503: server is busy; retry shortly")

    with pytest.raises(WorldError):
        await Interview(cut, FollowUps(empty=True), client_side.log).run()

    assert not client_side.questions


async def test_a_world_without_policy_pages_is_still_interviewed(client_side):
    cut = Cut(client_side.world, "policy_list", "unknown tool: policy_list")

    talk = await Interview(cut, FollowUps(empty=True), client_side.log).run()

    assert [e for e in talk.entries if e["kind"] == "person"]


async def test_an_outage_during_the_interview_stops_the_order_and_keeps_what_was_heard(client_side):
    cut = Cut(client_side.world, "ask_person", "HTTP 503: server is busy; retry shortly")

    with pytest.raises(WorldError):
        await Interview(cut, FollowUps(empty=True), client_side.log).run()

    talk = await Interview(client_side.world, FollowUps(empty=True), client_side.log).run()
    assert len([e for e in talk.entries if e["kind"] == "policy"]) == 1
    assert [e for e in talk.entries if e["kind"] == "person"]


class Reserved:
    """A client whose people only answer about the subject a question names."""

    people = [
        {"id": "dee", "display_name": "Dee", "role": "Kitchen operations"},
        {"id": "tom", "display_name": "Tom", "role": "account-manager"},
        {"id": "ann", "display_name": "Ann", "role": "Accounts"},
    ]
    knows = {
        "dee": ("Ask me about the kitchen, cutoffs or what goes in a box.", {
            "cutoffs": "Tuesday's box closes on Sunday at 18:00.",
            "swap meal": "A swap may never bring in an allergen.",
            "out of date": "That page is old; the cutoff is per delivery day.",
        }),
        "tom": ("I look after our office customers.", {"Above which": "At 09:00: Numbers grew again."}),
        "ann": ("I look after refunds and credits; office invoices.", {
            "office invoices": "Office invoices are credited, never refunded.",
            "Above which exact amount": "Refunds of 300 or more need my approval.",
        }),
    }  # fmt: skip

    async def call(self, tool, **arguments):
        if tool == "view":
            return {"people": self.people, "brief": "A box service."}
        if tool == "policy_list":
            return {"pages": [{"page_id": "box"}]}
        if tool == "policy_read":
            return {"page": {"title": "Changing your box", "text": "Change your box up to 48 hours before."}}
        usual, rules = self.knows[arguments["persona_id"]]
        return {"answer": next((a for k, a in rules.items() if k in arguments["question"]), usual)}

    async def list_tools(self):
        text = {"type": "string"}
        schema = {"properties": {"account": text, "meal": text, "idempotency_key": text}}
        return [{"name": "kitchen_swap_meal", "description": "Swap a meal in a box.", "inputSchema": schema}]


async def test_people_are_asked_about_what_they_offer_what_the_services_do_and_old_pages(tmp_path):
    talk = await Interview(Reserved(), FollowUps(empty=True), tmp_path / "log.jsonl").run()

    heard = {e["answer"] for e in talk.entries}
    for _, rules in Reserved.knows.values():
        assert set(rules.values()) <= heard | {"At 09:00: Numbers grew again."}
