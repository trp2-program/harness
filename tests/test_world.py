import json

import httpx
import pytest

from harness.world import PatientWorld
from runtime.executor import Services
from runtime.world import WorldClient, WorldError, transient

BUSY = httpx.Response(503, headers={"retry-after": "7"}, text="server is busy; retry shortly")
INTERNAL = {"ok": False, "data": None, "error": {"code": "internal", "message": "the call failed; try again"}}
ENDED = {"ok": False, "data": None, "error": {"code": "run_ended", "message": "the run has ended"}}
CLOSED = {"ok": False, "data": None, "error": {"code": "phase_closed", "message": "the build is complete"}}
FINE = {"ok": True, "data": {"title": "Larkspur"}, "error": None}


class Server:
    """Answers initialize, then gives each tool call the next planned answer; the last one repeats."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.calls = 0
        self.waits = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if body["method"] != "tools/call":
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": body.get("id"), "result": {}})
        self.calls += 1
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(answer, Exception):
            raise answer
        if isinstance(answer, httpx.Response):
            return answer
        result = {"structuredContent": answer}
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": body["id"], "result": result})

    async def sleep(self, seconds):
        self.waits.append(seconds)

    def client(self):
        return httpx.AsyncClient(transport=httpx.MockTransport(self))

    def patient(self):
        return PatientWorld("https://world.test/mcp", "factory", client=self.client(), sleep=self.sleep)


async def test_a_build_call_that_fails_for_a_moment_is_tried_again_with_growing_waits():
    server = Server(INTERNAL, httpx.ReadTimeout("slow"), httpx.Response(502, text="Bad Gateway"), FINE)

    assert await server.patient().call("view") == {"title": "Larkspur"}

    assert server.calls == 4
    assert server.waits[0] >= 2 and server.waits[1] >= 4 and server.waits[2] >= 8


async def test_a_wait_the_server_asks_for_is_respected():
    server = Server(BUSY, FINE)

    await server.patient().call("view")

    assert server.waits[0] >= 7


async def test_nothing_is_called_again_once_the_run_has_ended():
    for over in (ENDED, httpx.Response(401, text="expired token")):
        server = Server(over)
        with pytest.raises(WorldError):
            await server.patient().call("view")
        assert server.calls == 1


async def test_a_release_whose_first_answer_was_lost_counts_as_reported():
    server = Server(httpx.ReadTimeout("slow"), CLOSED)

    await server.patient().call("mark_build_complete", order_id="o-1", release={})

    assert server.calls == 2


async def test_a_release_refused_at_the_first_try_is_still_an_error():
    server = Server(CLOSED)

    with pytest.raises(WorldError):
        await server.patient().call("mark_build_complete", order_id="o-1", release={})


async def test_a_session_lost_in_a_server_restart_is_opened_again():
    server = Server(httpx.Response(404, text="unknown session"), FINE)
    world = server.patient()
    world._session = "old"

    assert await world.call("view") == {"title": "Larkspur"}


async def test_a_released_app_rides_through_a_bad_gateway():
    server = Server(httpx.Response(502, text="Bad Gateway"), FINE)
    world = WorldClient("https://world.test/mcp", "app", client=server.client())

    assert await Services(world, "p", backoff_s=0)._call("orders_get", {}) == {"title": "Larkspur"}


async def test_a_released_app_learns_its_tools_through_a_slow_moment():
    class SlowOnce:
        tries = 0

        async def list_tools(self):
            self.tries += 1
            if self.tries == 1:
                raise WorldError("unavailable: ReadTimeout")
            return [{"name": "payments_refund", "inputSchema": {"properties": {"idempotency_key": {}}}}]

    assert await Services(SlowOnce(), "p", backoff_s=0).mutating_tools() == {"payments_refund"}


def test_an_amount_in_a_refusal_is_not_taken_for_a_server_error():
    assert not transient(WorldError("exceeds_remaining: payments_refund: 502 is more than 500 remaining"))


async def test_a_build_call_outlasts_an_outage_of_several_minutes():
    server = Server(*[httpx.ReadTimeout("slow")] * 14, FINE)

    assert await server.patient().call("policy_read") == {"title": "Larkspur"}

    assert sum(server.waits) >= 300
