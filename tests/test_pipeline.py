import asyncio
import json
import subprocess

import httpx
import pytest
import yaml

from harness.models.pool import Completion
from harness.orders import Orders
from harness.records.ledger import Ledger
from harness.repos.homes import GitRemoteHome, HomeError
from harness.stages.pipeline import Pipeline
from harness.store import Store
from runtime.world import WorldClient
from standin.halden import RULES
from standin.world import StandIn, build_server
from tests.test_frontdoor import WORLD, order
from tests.test_mold import REST


class Models:
    """Writes one rule quoting the policy page; asks nothing more."""

    async def complete(self, role, messages, schema=None, max_tokens=1024):
        if "questions" in schema["properties"]:
            answer = {"questions": []}
        elif "rules" in schema["properties"]:
            answer = {
                "rules": [
                    {
                        "id": "R4",
                        "text": RULES["R4"],
                        "params": [],
                        "source_id": "p1",
                        "quote": "Final-sale items cannot be returned unless defective",
                        "default_reason": None,
                    }
                ],
                "success": [],
            }
        else:
            answer = REST
        return Completion(json.dumps(answer), "fake", 10, 5, provider="test")


@pytest.fixture
async def factory(tmp_path):
    standin = StandIn()
    app = build_server(standin).streamable_http_app(json_response=True, stateless_http=True, host="0.0.0.0")
    async with app.router.lifespan_context(app):
        http = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://world.test")
        store = Store(tmp_path / "state")
        pipeline = Pipeline(
            store,
            Models(),
            Ledger(tmp_path / "ledger.jsonl"),
            tmp_path / "work",
            GitRemoteHome(str(tmp_path / "remotes")),
            connect=lambda world: WorldClient(world["mcp_url"], world["factory_token"], client=http),
        )
        pipeline.orders = Orders(store, start_pipeline=pipeline.start)
        pipeline.standin = standin
        pipeline.tmp = tmp_path
        yield pipeline


def halden(order_id="o-1", **world):
    return {**order(order_id), "world": {**WORLD, "factory_token": "factory", **world}}


async def test_an_order_becomes_a_conversation_a_mold_and_ledger_rows(factory):
    stored, _ = factory.orders.submit(halden())
    await factory.settled()

    product = factory.tmp / "work" / stored["product_id"]
    mold = yaml.safe_load((product / "mold" / "mold.yaml").read_text(encoding="utf-8"))
    assert mold["rules"][0]["source"]["person"] == "ivy"
    assert (product / "conversations" / "o-1.jsonl").exists()
    assert [r["stage"] for r in factory.ledger.rows()] == ["discover", "mold"]
    assert factory.store.get_order("o-1")["state"] == "building"


async def test_an_order_sent_twice_is_worked_on_once(factory):
    factory.orders.submit(halden())
    factory.orders.submit(halden())
    await factory.settled()

    assert len(factory.ledger.rows()) == 2


async def test_the_contract_checks_made_up_world_is_never_called(factory):
    factory.orders.submit(halden(mcp_url="check-mcp_url"))
    await factory.settled()

    assert factory.standin.questions == []
    assert factory.ledger.rows() == []


async def test_a_failure_is_shown_in_the_order_status(factory):
    factory.orders.submit(halden(factory_token="wrong"))
    await asyncio.wait_for(factory.settled(), 30)

    failed = factory.store.get_order("o-1")
    assert failed["state"] == "failed"
    assert failed["note"]


async def test_no_token_reaches_the_records(factory):
    factory.orders.submit(halden(app_token="app-token-9f2", webhook_secret="whsec_c2VjcmV0"))
    await factory.settled()

    written = [
        p.read_text(encoding="utf-8") for p in factory.tmp.rglob("*.*") if p.suffix in (".yaml", ".jsonl")
    ]
    assert len(written) == 3
    assert not any("app-token-9f2" in text or "whsec_" in text for text in written)


def in_remote(factory, product_id, *args):
    remote = factory.tmp / "remotes" / f"{product_id}.git"
    done = subprocess.run(
        ["git", "-C", str(remote), *args], capture_output=True, encoding="utf-8", check=True
    )
    return done.stdout.strip()


async def test_the_spec_is_committed_to_the_products_own_repo_under_the_orders_issue(factory):
    stored, _ = factory.orders.submit(halden())
    await factory.settled()

    product_id, mold_row = stored["product_id"], factory.ledger.rows()[-1]
    assert in_remote(factory, product_id, "log", "--format=%s", "main") == (
        "Add the spec from the client interviews (#1, run r-1)"
    )
    assert mold_row["commit"] == in_remote(factory, product_id, "rev-parse", "main")
    files = in_remote(factory, product_id, "ls-tree", "-r", "--name-only", "main").splitlines()
    assert files == ["conversations/o-1.jsonl", "issues/1.md", "mold/mold.yaml"]


async def test_a_repo_that_cannot_be_made_fails_the_order_before_any_question_is_spent(factory):
    class NoRepos(GitRemoteHome):
        async def create(self, name, description):
            raise HomeError("GitHub POST /orgs/acme/repos: 403 Resource not accessible")

    factory.home = NoRepos("unused")
    factory.retry_wait_s = 0
    factory.orders.submit(halden())
    await factory.settled()

    assert "403" in factory.store.get_order("o-1")["note"]
    assert factory.standin.questions == []


async def test_a_short_github_outage_does_not_fail_the_order(factory):
    class Flaky(GitRemoteHome):
        failures = 2

        async def create(self, name, description):
            if self.failures:
                self.failures -= 1
                raise HomeError("GitHub POST: 502")
            return await super().create(name, description)

    factory.home = Flaky(str(factory.tmp / "remotes"))
    factory.retry_wait_s = 0
    factory.orders.submit(halden())
    await factory.settled()

    assert factory.store.get_order("o-1")["state"] == "building"
