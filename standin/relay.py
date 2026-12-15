"""Stand-in for Sim Hours' relay: an inbox the harness polls, with the real item fields."""

import asyncio
import itertools
import time

from mcp.server.mcpserver import MCPServer


class Relay:
    def __init__(self):
        self._queue: asyncio.Queue = asyncio.Queue()
        self._ids = itertools.count(1)
        self._replies: dict[str, asyncio.Future] = {}
        self.reply_counts: dict[str, int] = {}
        self.acked: list[str] = []
        self.hung_replies = 0

    async def send(self, kind: str, *, message_id: str | None = None, timeout_s: float = 5, **fields) -> dict:
        """Offer one item and wait for the harness's reply."""
        message_id = message_id or f"m-{next(self._ids)}"
        item = {"message_id": message_id, "kind": kind, "sent_wall_ms": int(time.time() * 1000), **fields}
        self._replies[message_id] = asyncio.get_running_loop().create_future()
        self._queue.put_nowait(item)
        return await asyncio.wait_for(self._replies[message_id], timeout_s)

    async def call(self, tool: str, **arguments) -> dict:
        return (await self.send("call", tool=tool, args=arguments))["output"]


def build_relay_server(relay: Relay) -> MCPServer:
    server = MCPServer("standin-relay")

    @server.tool()
    async def endpoint_inbox_next(wait_s: float = 20) -> dict:
        try:
            return {"item": await asyncio.wait_for(relay._queue.get(), min(wait_s, 25))}
        except TimeoutError:
            return {"item": None}

    @server.tool()
    async def endpoint_inbox_ack(message_id: str) -> dict:
        relay.acked.append(message_id)
        return {"acked": True}

    @server.tool()
    async def endpoint_reply(message_id: str, output: dict | None = None, error: dict | None = None) -> dict:
        if relay.hung_replies > 0:
            relay.hung_replies -= 1
            await asyncio.sleep(60)
        relay.reply_counts[message_id] = relay.reply_counts.get(message_id, 0) + 1
        future = relay._replies.get(message_id)
        if future is None:
            return {"status": "unknown"}
        if future.done():
            return {"status": "duplicate"}
        future.set_result({"output": output, "error": error})
        return {"status": "accepted"}

    return server
