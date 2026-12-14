from starlette.requests import Request
from starlette.responses import JSONResponse

from harness import __version__
from harness.deploy.router import Traffic
from harness.frontdoor.auth import SignatureVerifier
from harness.frontdoor.middleware import SignedCallsOnly
from harness.frontdoor.tools import build_server
from harness.orders import Orders
from harness.settings import Settings
from harness.store import Store


def create_app(settings: Settings):
    store = Store(settings.state_dir)
    orders = Orders(store)
    server = build_server(settings, orders, Traffic(store))

    @server.custom_route("/health", methods=["GET"])
    async def health(_request: Request):
        return JSONResponse({"status": "ok", "version": __version__})

    app = server.streamable_http_app(json_response=True, stateless_http=True, host="0.0.0.0")
    app.add_middleware(SignedCallsOnly, verifier=SignatureVerifier(settings.registration_secret))
    return app
