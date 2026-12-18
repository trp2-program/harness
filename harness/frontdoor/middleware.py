import asyncio
import time
from collections import OrderedDict

from starlette.responses import JSONResponse

from harness.frontdoor.auth import AuthError, SignatureVerifier


class SignedCallsOnly:
    """ASGI middleware: calls under /mcp must be signed; a repeated webhook-id gets the first response."""

    def __init__(self, app, verifier: SignatureVerifier, prefix: str = "/mcp", remember: int = 2000):
        self.app = app
        self.verifier = verifier
        self.prefix = prefix
        self.remember = remember
        self._answers: OrderedDict[str, asyncio.Task] = OrderedDict()

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not scope["path"].startswith(self.prefix):
            return await self.app(scope, receive, send)
        body = await _read_body(receive)
        if body is None:
            return await JSONResponse({"error": "body too large"}, status_code=413)(scope, receive, send)
        headers = {k.decode().lower(): v.decode() for k, v in scope["headers"]}
        try:
            msg_id = self.verifier.verify(headers, body, now=int(time.time()))
        except AuthError as e:
            return await JSONResponse({"error": str(e)}, status_code=401)(scope, receive, send)
        task = self._answers.get(msg_id)
        if task is None or (task.done() and not _succeeded(task)):
            task = self._answers[msg_id] = asyncio.create_task(self._answer(scope, body))
            while len(self._answers) > self.remember:
                self._answers.popitem(last=False)
        # shielded: a caller that times out must not cancel the work its retry will ask for
        for message in await asyncio.shield(task):
            await send(message)

    async def _answer(self, scope, body: bytes) -> list[dict]:
        sent: list[dict] = []

        async def collect(message):
            sent.append(message)

        await self.app(scope, _replay(body), collect)
        return sent


def _succeeded(task: asyncio.Task) -> bool:
    if task.cancelled() or task.exception():
        return False
    return bool(task.result()) and task.result()[0].get("status", 500) < 500


MAX_BODY = 1024 * 1024


async def _read_body(receive) -> bytes | None:
    """The whole body, or None past MAX_BODY: an unsigned caller must not fill memory."""
    chunks, size = [], 0
    while True:
        message = await receive()
        chunks.append(message.get("body", b""))
        size += len(chunks[-1])
        if size > MAX_BODY:
            return None
        if not message.get("more_body"):
            return b"".join(chunks)


def _replay(body: bytes):
    sent = False

    async def receive():
        nonlocal sent
        if not sent:
            sent = True
            return {"type": "http.request", "body": body, "more_body": False}
        return {"type": "http.disconnect"}

    return receive
