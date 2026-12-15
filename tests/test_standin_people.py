import httpx
import pytest

from runtime.world import WorldClient, WorldError
from standin.world import StandIn, build_server


@pytest.fixture
async def factory():
    standin = StandIn()
    app = build_server(standin).streamable_http_app(json_response=True, stateless_http=True, host="0.0.0.0")
    async with app.router.lifespan_context(app):
        http = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://world.test")
        yield WorldClient("https://world.test/mcp", "factory", client=http)


async def test_the_brief_lists_the_request_and_the_four_people(factory):
    brief = await factory.call("view")

    assert "returns policy" in brief["brief"]
    assert {p["id"] for p in brief["people"]} == {"rosa", "tomas", "ivy", "sam"}


async def test_people_answer_only_about_what_they_own(factory):
    tomas = await factory.call(
        "ask_person", persona_id="tomas", question="What is the approval limit for refunds?"
    )
    ivy = await factory.call(
        "ask_person", persona_id="ivy", question="What is the approval limit for refunds?"
    )

    assert "$250" in tomas["answer"]
    assert "$250" not in ivy["answer"]


async def test_the_sixty_first_question_is_refused(factory):
    for _ in range(60):
        await factory.call("ask_person", persona_id="sam", question="How do retries work?")

    with pytest.raises(WorldError):
        await factory.call("ask_person", persona_id="sam", question="One more?")
