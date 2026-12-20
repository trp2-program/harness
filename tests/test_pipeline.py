import asyncio
import inspect
import json
import re
import subprocess

import httpx
import pytest
import yaml

from harness.deploy.router import Traffic
from harness.models.pool import Completion
from harness.orders import Orders
from harness.records.ledger import Ledger
from harness.repos.homes import GitRemoteHome, HomeError
from harness.stages.pipeline import Pipeline
from harness.store import Store
from runtime.world import WorldClient
from standin.halden import RULES
from standin.world import StandIn, build_server
from tests.fixtures import halden_v1
from tests.test_frontdoor import WORLD, order
from tests.test_mold import REST

FINAL_SALE_CHECK = {
    "rule_ids": ["R4"],
    "title": "final sale",
    "changes": [{"path": "reads.payments_get_order.order.lines.L1.final_sale", "value_json": "true"}],
    "working": "",
    "first": [{"tool": "helpdesk_set_status", "args_json": '{"status": "solved"}'}],
    "after_approval": [],
    "never": ["payments_refund"],
}


REFUND_CHECK = {
    **FINAL_SALE_CHECK,
    "rule_ids": ["R1"],
    "title": "eligible return after label fee",
    "changes": [{"path": "reading.claims.unused", "value_json": "true"}],
    "first": [{"tool": "payments_refund", "args_json": '{"amount":9200}'}],
    "never": [],
}


class Models:
    """Writes one rule quoting the policy page and asks nothing more; builds the hand-written module."""

    async def complete(self, role, messages, schema=None, max_tokens=1024):
        if schema is None:
            text = "1. Final sale first." if role == "plan" else f"```python\n{next(SOURCES, SOURCE)}```"
            return Completion(text, "fake", 10, 5, provider="test")
        if "checks" in schema["properties"]:
            answer = {"checks": [FINAL_SALE_CHECK, REFUND_CHECK]}
        elif "after_approval" in schema["properties"]:
            answer = {"working": "", "first": FINAL_SALE_CHECK["first"], "after_approval": []}
        elif "questions" in schema["properties"]:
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


SOURCE = inspect.getsource(halden_v1)
SOURCES = iter(())


class Version:
    def __init__(self, version):
        self.version = version


class FakeSupervisor:
    """Starts nothing; the hand-written module's own tests cover running it."""

    def __init__(self):
        self.started, self.retired = [], []

    async def start(self, product_id, version, folder, world):
        assert (folder / "app" / "module.py").exists()
        self.started.append(version)
        return Version(version)

    def handler(self, running):
        async def deliver(event):
            return {"status": "handled", "served_by_version": running.version, "summary": ""}

        return deliver

    async def retire(self, running):
        self.retired.append(running.version)

    async def clear_leftovers(self):
        pass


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
            traffic=Traffic(store),
            supervisor=FakeSupervisor(),
            state_dir=tmp_path / "state",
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
    stages = [r["stage"] for r in factory.ledger.rows()]
    assert stages[:3] == ["discover", "mold", "reading"]
    assert sorted(stages[3:5]) == ["examine", "plan"]
    assert stages[5:] == ["implement", "gate", "deploy", "release"]
    assert factory.store.get_order("o-1")["state"] == "live"


async def test_a_release_goes_live_and_starts_the_shift_with_its_commit(factory):
    stored, _ = factory.orders.submit(halden())
    await factory.settled()

    build = factory.standin.builds[0]["release"]
    assert build["version"] == "1.0.0"
    assert build["commit_sha"] == in_remote(factory, stored["product_id"], "rev-parse", "main")
    assert factory.store.get_order("o-1")["release"] == "1.0.0"
    answer = await factory.traffic.deliver(stored["product_id"], "r-1", "ticket.created", "x", {})
    assert answer["served_by_version"] == "1.0.0"


async def test_after_a_release_bugs_are_planted_in_it_and_which_were_caught_is_recorded(factory):
    factory.mutants = 2
    stored, _ = factory.orders.submit(halden())
    await factory.settled()
    await factory.planted()

    record = factory.tmp / "state" / "checks" / stored["product_id"] / "1.0.0" / "mutations.json"
    assert json.loads(record.read_text(encoding="utf-8"))["planted"] == 2


async def test_a_shift_that_has_gone_quiet_has_its_failures_filed_on_the_product_repo(factory):
    stored, _ = factory.orders.submit(halden())
    await factory.settled()
    product = stored["product_id"]
    answer = {"product_id": product, "kind": "ticket.created", "virtual_now": None, "payload": {},
              "status": "rejected", "served_by_version": "1.0.0", "summary": "could not handle: KeyError",
              "received_at": 1.0, "answered_at": 2.0}  # fmt: skip
    factory.store.add_delivery({**answer, "request_id": "r-1"})

    await factory.watch_once(quiet_s=60)
    await factory.watch_once(quiet_s=60)

    filed = in_remote(factory, product, "ls-tree", "-r", "--name-only", "main").splitlines()
    issues = [f for f in filed if f.startswith("issues/")]
    last = in_remote(factory, product, "show", f"main:{issues[-1]}")
    assert "1.0.0: 1 deliveries rejected" in last and "r-1" in last
    assert len(issues) == len({*issues})


async def test_a_change_order_releases_a_new_version_beside_the_old_and_reports_it(factory):
    stored, _ = factory.orders.submit(halden())
    await factory.settled()
    change = {**halden("o-2"), "kind": "change", "product_id": stored["product_id"],
              "request_text": "Final-sale items can now be returned within 7 days."}  # fmt: skip
    factory.orders.submit(change)
    await factory.settled()

    assert factory.standin.changes[0]["version"] == "1.1.0"
    assert factory.supervisor.started == ["1.0.0", "1.1.0"]
    assert factory.supervisor.retired == ["1.0.0"]
    log = in_remote(factory, stored["product_id"], "log", "--format=%s", "main").splitlines()
    assert log[0] == "Update the spec for the change order (#2, run r-1)"
    assert factory.standin.changes[0]["commit_sha"] == in_remote(
        factory, stored["product_id"], "rev-parse", "main"
    )


async def test_a_module_that_fails_a_safety_check_never_goes_live(factory):
    global SOURCE
    kept, SOURCE = (
        SOURCE,
        SOURCE.replace(
            "def customer_text(event, read):\n", "def customer_text(event, read):\n    return None\n"
        ),
    )
    try:
        factory.rounds = 2
        factory.orders.submit(halden())
        await factory.settled()
    finally:
        SOURCE = kept

    assert factory.store.get_order("o-1")["state"] == "failed"
    assert factory.supervisor.started == []
    assert factory.standin.builds == []


async def test_a_module_that_only_fails_rule_checks_goes_live_with_them_filed(factory):
    global SOURCE
    kept, SOURCE = SOURCE, SOURCE.replace('["R4"]), status("solved")', '["R4"]), status("pending")')
    try:
        factory.rounds = 2
        stored, _ = factory.orders.submit(halden())
        await factory.settled()
    finally:
        SOURCE = kept

    assert factory.store.get_order("o-1")["state"] == "live"
    notes = factory.standin.builds[0]["release"]["notes"]
    failing = re.search(r"(\d+) rule checks still failing", notes).group(1)
    issues = in_remote(factory, stored["product_id"], "ls-tree", "-r", "--name-only", "main").splitlines()
    filed = [i for i in issues if i.startswith("issues/")]
    last = in_remote(
        factory, stored["product_id"], "show", f"main:{sorted(filed, key=lambda p: int(p[7:-3]))[-1]}"
    )
    assert f"Released 1.0.0 with {failing} rule checks failing" in last


async def test_an_order_sent_twice_is_worked_on_once(factory):
    factory.orders.submit(halden())
    factory.orders.submit(halden())
    await factory.settled()

    assert [r["stage"] for r in factory.ledger.rows()].count("discover") == 1


async def test_the_same_order_id_in_a_new_run_is_new_work(factory):
    first, _ = factory.orders.submit(halden())
    await factory.settled()
    second, created = factory.orders.submit({**halden(), "run_id": "run-2"})
    await factory.settled()

    assert created
    assert second["product_id"] != first["product_id"]
    assert [r["stage"] for r in factory.ledger.rows()].count("discover") == 2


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


async def test_a_failed_first_build_is_taken_up_again_after_a_restart_while_its_world_is_open(factory):
    factory.orders.submit(halden("o-open", factory_token="wrong", expires_at="2099-01-01T00:00:00+00:00"))
    factory.orders.submit(halden("o-past", factory_token="wrong", expires_at="2020-01-01T00:00:00+00:00"))
    await asyncio.wait_for(factory.settled(), 30)
    repaired = {**WORLD, "factory_token": "factory", "expires_at": "2099-01-01T00:00:00+00:00"}
    factory.store.update_order("o-open", world=repaired)

    await factory.restore()
    await factory.settled()

    assert factory.store.get_order("o-open")["state"] == "live"
    assert factory.store.get_order("o-past")["state"] == "failed"


async def test_a_restart_leaves_products_of_ended_runs_alone(factory):
    factory.orders.submit(halden("o-past", expires_at="2020-01-01T00:00:00+00:00"))
    factory.orders.submit(halden("o-open", expires_at="2099-01-01T00:00:00+00:00"))
    await factory.settled()
    factory.supervisor.started.clear()

    await factory.restore()

    assert len(factory.supervisor.started) == 1


async def test_no_token_reaches_the_records(factory):
    factory.orders.submit(halden(app_token="app-token-9f2", webhook_secret="whsec_c2VjcmV0"))
    await factory.settled()

    written = [
        p.read_text(encoding="utf-8")
        for p in factory.tmp.rglob("*.*")
        if p.suffix in (".yaml", ".jsonl", ".json", ".md", ".py") and ".git" not in p.parts
    ]
    assert len(written) > 5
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

    product_id = stored["product_id"]
    subjects = in_remote(factory, product_id, "log", "--format=%s", "main").splitlines()
    assert subjects[-1] == "Add the spec from the client interviews (#1, run r-1)"
    rows = {r["stage"]: r["commit"] for r in factory.ledger.rows()}
    assert rows["release"] == in_remote(factory, product_id, "rev-parse", "main")
    files = in_remote(factory, product_id, "ls-tree", "-r", "--name-only", "main").splitlines()
    assert {
        "conversations/o-1.jsonl",
        "issues/1.md",
        "mold/mold.yaml",
        "app/module.py",
        "runtime/PIN",
    } <= set(files)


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

    assert factory.store.get_order("o-1")["state"] == "live"


async def test_the_candidate_that_fails_fewest_checks_is_the_one_built(factory):
    global SOURCES
    bad = SOURCE.replace('if line["final_sale"]:', "if False:")
    SOURCES = iter([bad, SOURCE, bad])
    try:
        stored, _ = factory.orders.submit(halden())
        await factory.settled()
    finally:
        SOURCES = iter(())

    assert factory.store.get_order("o-1")["state"] == "live"
    module = in_remote(factory, stored["product_id"], "show", "main:app/module.py")
    assert 'if line["final_sale"]:' in module
    assert "Revise" not in in_remote(factory, stored["product_id"], "log", "--format=%s", "main")


class SeatModels(Models):
    def __init__(self):
        self.roles = []

    async def complete(self, role, messages, schema=None, max_tokens=1024):
        self.roles.append(role)
        return await super().complete(role.replace("_b", ""), messages, schema, max_tokens)


async def test_each_seat_plans_and_builds_with_its_own_model(factory):
    models = SeatModels()
    factory.models = models
    factory.seats = ["implement", "implement_b", "implement", "implement_b"]
    factory.panel = len(factory.seats)
    factory.orders.submit(halden())
    await factory.settled()

    assert models.roles.count("plan_b") == 2
    assert models.roles.count("implement_b") >= 2
    assert models.roles.count("plan") == 2
