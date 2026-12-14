import time

from starlette.responses import JSONResponse

from harness.frontdoor.auth import AuthError, SignatureVerifier


class SignedCallsOnly:
    """ASGI middleware: every request under /mcp must carry a valid Sim Hours signature."""

    def __init__(self, app, verifier: SignatureVerifier, prefix: str = "/mcp"):
        self.app = app
        self.verifier = verifier
        self.prefix = prefix

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not scope["path"].startswith(self.prefix):
            return await self.app(scope, receive, send)
        body = await _read_body(receive)
        headers = {k.decode().lower(): v.decode() for k, v in scope["headers"]}
        try:
            self.verifier.verify(headers, body, now=int(time.time()))
        except AuthError as e:
            return await JSONResponse({"error": str(e)}, status_code=401)(scope, receive, send)
        await self.app(scope, _replay(body), send)


async def _read_body(receive) -> bytes:
    chunks = []
    while True:
        message = await receive()
        chunks.append(message.get("body", b""))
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
