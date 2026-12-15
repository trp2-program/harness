"""Connects out to Sim Hours' relay and answers what its inbox offers (docs/CONTRACT.md)."""

import asyncio
import json
import logging
from collections import OrderedDict

from mcp.server.mcpserver.exceptions import ToolError

from harness.deploy.router import NotLive
from runtime.world import WorldClient, WorldError

log = logging.getLogger("harness.relay")
MAX_REPLY_BYTES = 64 * 1024


class RelayLoop:
    def __init__(
        self, inbox: WorldClient, services, pollers: int = 3, wait_s: float = 20, remember: int = 2000
    ):
        self.inbox = inbox
        self.services = services
        self.pollers = pollers
        self.wait_s = wait_s
        self.remember = remember
        self._work: OrderedDict[str, asyncio.Task] = OrderedDict()
        self._replying: set[asyncio.Task] = set()

    async def run(self) -> None:
        async with asyncio.TaskGroup() as group:
            for _ in range(self.pollers):
                group.create_task(self._poll())

    async def _poll(self) -> None:
        delay = 1.0
        connected = False
        while True:
            try:
                item = (await self.inbox.call("endpoint_inbox_next", wait_s=self.wait_s)).get("item")
                delay = 1.0
                if not connected:
                    connected = True
                    log.info("polling the relay")
                if item:
                    await self._take(item)
            except (WorldError, OSError, ValueError) as e:
                log.warning("relay poll failed, retrying in %.0f s: %s", delay, e)
                connected = False
                self.inbox.reset()
                await asyncio.sleep(delay)
                delay = min(delay * 2, 30)

    async def _take(self, item: dict) -> None:
        message_id = item["message_id"]
        if message_id not in self._work:
            self._work[message_id] = asyncio.create_task(self.answer(item))
            while len(self._work) > self.remember:
                self._work.popitem(last=False)
        reply = asyncio.create_task(self._reply(message_id, self._work[message_id]))
        self._replying.add(reply)
        reply.add_done_callback(self._replying.discard)
        await self.inbox.call("endpoint_inbox_ack", message_id=message_id)

    async def _reply(self, message_id: str, work: asyncio.Task) -> None:
        answer = await asyncio.shield(work)
        for attempt in range(4):
            try:
                await self.inbox.call("endpoint_reply", message_id=message_id, **answer)
                return
            except (WorldError, OSError, ValueError) as e:
                log.warning("relay reply %s failed (attempt %d): %s", message_id, attempt + 1, e)
                await asyncio.sleep(0.5 * 2**attempt)

    async def answer(self, item: dict) -> dict:
        kind = item.get("kind")
        log.info("relay item: kind=%s tool=%s type=%s", kind, item.get("tool"), item.get("type"))
        try:
            if kind == "webhook":
                output = await self._webhook(item)
            elif kind == "probe":
                output = self._probe(item)
            else:
                output = await self._call(item.get("tool") or "describe", item.get("args") or {})
        except NotLive as e:
            return _error("not_live", e)
        except ToolError as e:
            return _error("invalid_call", e)
        except Exception as e:  # noqa: BLE001 - one bad item must not stop the loop
            # field names only: an item can carry run tokens
            log.exception("relay item of kind %s failed; its fields: %s", kind, sorted(item))
            return _error("internal_error", e)
        return {"output": _clean(output)}

    async def _call(self, tool: str, arguments: dict) -> dict:
        result = await self.services.server.call_tool(tool, arguments)
        if result.is_error:
            raise ToolError("".join(getattr(c, "text", "") for c in result.content))
        return result.structured_content

    async def _webhook(self, item: dict) -> dict:
        body = item.get("body") or {}
        if isinstance(body, str):
            body = json.loads(body)
        if "data" not in body:
            body = {"data": body}
        envelope = {"type": item.get("type"), **body}
        webhook_id = item.get("webhook_id") or item["message_id"]
        await self.services.traffic.webhook(item.get("run_id"), webhook_id, envelope)
        return {"received": True}

    def _probe(self, item: dict) -> dict:
        if self.services.traffic.is_live(item.get("run_id")):
            return {"status": 200, "body": {"status": "ok"}}
        return {"status": 503, "body": {"status": "not_live"}}


def _error(code: str, e: Exception) -> dict:
    return {"error": {"code": code, "message": str(e)[:500]}}


def _clean(output: dict) -> dict:
    raw = json.dumps(output).replace("\\u0000", "")
    if len(raw.encode()) > MAX_REPLY_BYTES:
        raise ValueError("reply is over the relay's 64 KiB limit")
    return json.loads(raw)
