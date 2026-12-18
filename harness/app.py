import asyncio
import contextlib
import logging
from dataclasses import dataclass
from pathlib import Path

from mcp.server.mcpserver import MCPServer
from starlette.requests import Request
from starlette.responses import JSONResponse

from harness import __version__
from harness.deploy.router import Traffic
from harness.deploy.supervisor import ModelDesk, Supervisor
from harness.frontdoor.auth import SignatureVerifier
from harness.frontdoor.middleware import SignedCallsOnly
from harness.frontdoor.tools import build_server
from harness.models.config import build_pool, openrouter_spent, panel_seats
from harness.models.gateway import from_gateway, sandboxed
from harness.orders import Orders
from harness.records.ledger import Ledger
from harness.records.publish import RecordsRepo
from harness.relay import RelayLoop
from harness.repos.homes import GitHubHome, GitRemoteHome
from harness.settings import Settings
from harness.stages.pipeline import Pipeline
from harness.store import Store
from runtime.world import WorldClient

log = logging.getLogger("harness")


@dataclass
class HarnessServices:
    server: MCPServer
    orders: Orders
    traffic: Traffic
    store: Store
    pipeline: Pipeline | None = None
    supervisor: Supervisor | None = None


def choose_home(settings: Settings):
    """The sandbox's git remote if given, else GitHub, else local repos for rehearsals."""
    if settings.git_remote:
        return GitRemoteHome(settings.git_remote)
    if settings.github_org and settings.github_app_id and settings.github_key_path:
        return GitHubHome(settings.github_org, settings.github_app_id, Path(settings.github_key_path))
    log.warning("no GitHub App set: product repos stay on this machine")
    return GitRemoteHome(str(settings.state_dir.resolve() / "remotes"))


def build_services(settings: Settings) -> HarnessServices:
    store = Store(settings.state_dir)
    traffic = Traffic(store)
    pipeline = supervisor = None
    if settings.work_on_orders:
        ledger = Ledger(settings.state_dir / "ledger.jsonl")
        models = from_gateway() if sandboxed() else build_pool(spent_usd=openrouter_spent())
        supervisor = Supervisor(ModelDesk(models, settings.state_dir / "readings.jsonl"), settings.state_dir)
        home = choose_home(settings)
        records = None
        if settings.git_remote:
            records = RecordsRepo(store, ledger.path, settings.workdir, home, settings.state_dir / "records")
        pipeline = Pipeline(
            store, models, ledger, settings.workdir, home, traffic=traffic, supervisor=supervisor,
            state_dir=settings.state_dir, seats=panel_seats(), records=records, mutants=10,
        )  # fmt: skip
    orders = Orders(store, start_pipeline=pipeline and pipeline.start)
    server = build_server(settings, orders, traffic)
    return HarnessServices(server, orders, traffic, store, pipeline, supervisor)


def create_app(settings: Settings):
    services = build_services(settings)

    @services.server.custom_route("/health", methods=["GET"])
    async def health(_request: Request):
        return JSONResponse({"status": "ok", "version": __version__})

    app = services.server.streamable_http_app(json_response=True, stateless_http=True, host="0.0.0.0")
    app.add_middleware(SignedCallsOnly, verifier=SignatureVerifier(settings.signing_secret))
    if services.pipeline:
        serving = app.router.lifespan_context

        @contextlib.asynccontextmanager
        async def with_products(app):
            async with serving(app):
                await services.pipeline.restore()
                watching = asyncio.create_task(services.pipeline.watch())
                try:
                    yield
                finally:
                    watching.cancel()
                    if services.pipeline.records:
                        last_run = next(reversed(services.store.runs().values()), "none")
                        await services.pipeline.records.publish(last_run, "the shutdown")
                    services.supervisor.stop_all()

        app.router.lifespan_context = with_products
    if settings.relay_key:
        serve = app.router.lifespan_context

        @contextlib.asynccontextmanager
        async def with_relay(app):
            inbox = WorldClient(f"{settings.simhours_url}/api/mcp/relay", settings.relay_key, timeout_s=40)
            async with serve(app):
                task = asyncio.create_task(RelayLoop(inbox, services).run())
                try:
                    yield
                finally:
                    task.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await task
                    await inbox.aclose()

        app.router.lifespan_context = with_relay
    return app
