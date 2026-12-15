import asyncio
import contextlib
from dataclasses import dataclass

from mcp.server.mcpserver import MCPServer
from starlette.requests import Request
from starlette.responses import JSONResponse

from harness import __version__
from harness.deploy.router import Traffic
from harness.frontdoor.auth import SignatureVerifier
from harness.frontdoor.middleware import SignedCallsOnly
from harness.frontdoor.tools import build_server
from harness.models.config import build_pool
from harness.orders import Orders
from harness.records.ledger import Ledger
from harness.relay import RelayLoop
from harness.settings import Settings
from harness.stages.pipeline import Pipeline
from harness.store import Store
from runtime.world import WorldClient


@dataclass
class HarnessServices:
    server: MCPServer
    orders: Orders
    traffic: Traffic
    store: Store


def build_services(settings: Settings) -> HarnessServices:
    store = Store(settings.state_dir)
    pipeline = None
    if settings.work_on_orders:
        ledger = Ledger(settings.state_dir / "ledger.jsonl")
        pipeline = Pipeline(store, build_pool(), ledger, settings.workdir)
    orders, traffic = Orders(store, start_pipeline=pipeline and pipeline.start), Traffic(store)
    return HarnessServices(build_server(settings, orders, traffic), orders, traffic, store)


def create_app(settings: Settings):
    services = build_services(settings)

    @services.server.custom_route("/health", methods=["GET"])
    async def health(_request: Request):
        return JSONResponse({"status": "ok", "version": __version__})

    app = services.server.streamable_http_app(json_response=True, stateless_http=True, host="0.0.0.0")
    app.add_middleware(SignedCallsOnly, verifier=SignatureVerifier(settings.signing_secret))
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
