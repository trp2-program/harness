import contextlib
import hashlib
import hmac
import inspect
import json
import time

import httpx
import pytest

from harness.app import create_app
from harness.settings import Settings

SECRET = "test-secret"


@pytest.fixture
def anyio_backend():
    return "asyncio"


def pytest_collection_modifyitems(items):
    for item in items:
        if inspect.iscoroutinefunction(getattr(item, "function", None)):
            item.add_marker(pytest.mark.anyio)


class FrontDoor:
    """Calls the harness the way Sim Hours does: signed JSON-RPC tools/call over HTTP."""

    def __init__(self, client: httpx.AsyncClient, secret: str = SECRET):
        self.client = client
        self.secret = secret
        self._id = 0

    async def post(self, payload: dict, secret: str | None = None, later_s: int = 0) -> httpx.Response:
        body = json.dumps(payload).encode()
        t = int(time.time()) + later_s
        key = (secret or self.secret).encode()
        sig = hmac.new(key, f"{t}.".encode() + body, hashlib.sha256).hexdigest()
        headers = {
            "authorization": f"Bearer {secret or self.secret}",
            "x-simhours-signature": f"t={t},v1={sig}",
            "content-type": "application/json",
            "accept": "application/json, text/event-stream",
        }
        return await self.client.post("/mcp", content=body, headers=headers)

    async def call(self, tool: str, **arguments) -> dict:
        self._id += 1
        payload = {
            "jsonrpc": "2.0",
            "id": self._id,
            "method": "tools/call",
            "params": {"name": tool, "arguments": arguments},
        }
        r = await self.post(payload)
        r.raise_for_status()
        result = r.json()["result"]
        assert not result.get("isError"), result
        return result["structuredContent"]


@pytest.fixture
def settings(tmp_path):
    return Settings(registration_secret=SECRET, state_dir=tmp_path / "state", workdir=tmp_path / "work")


@contextlib.asynccontextmanager
async def open_frontdoor(settings):
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="https://harness.test") as c:
            yield FrontDoor(c)


@pytest.fixture
async def frontdoor(settings):
    async with open_frontdoor(settings) as fd:
        yield fd
