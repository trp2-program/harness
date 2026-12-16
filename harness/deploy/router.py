import asyncio
import time
from collections.abc import Awaitable, Callable

from harness.store import Store


class NotLive(Exception):
    pass


class Traffic:
    """The traffic channel: each request_id of a product is answered once, by the product's live version."""

    def __init__(self, store: Store):
        self.store = store
        self._live: dict[str, Callable[[dict], Awaitable[dict]]] = {}
        self._inflight: dict[tuple[str, str], asyncio.Future] = {}

    def go_live(self, product_id: str, handler: Callable[[dict], Awaitable[dict]]) -> None:
        """Point a product's traffic at a version; requests already running finish where they started."""
        self._live[product_id] = handler

    def is_live(self, run_id: str | None) -> bool:
        return self.store.product_of_run(run_id) in self._live

    async def webhook(self, run_id: str | None, webhook_id: str, envelope: dict) -> dict:
        """Pass a world event to the run's product once. Raises NotLive, so the sender tries again."""
        product_id = self.store.product_of_run(run_id)
        if product_id not in self._live:
            raise NotLive(f"nothing live for run {run_id}")
        return await self.deliver(
            product_id,
            f"webhook:{webhook_id}",
            envelope["type"],
            envelope.get("timestamp", ""),
            envelope.get("data", {}),
            source="webhook",
        )

    async def deliver(
        self,
        product_id: str,
        request_id: str,
        kind: str,
        virtual_now: str,
        payload: dict,
        source: str = "deliver",
    ) -> dict:
        done = self.store.get_delivery(product_id, request_id)
        if done:
            return done
        key = (product_id, request_id)
        if key in self._inflight:
            return await asyncio.shield(self._inflight[key])
        fut = asyncio.get_running_loop().create_future()
        self._inflight[key] = fut
        try:
            received = time.time()
            status, version, summary = await self._serve(
                {
                    "product_id": product_id,
                    "request_id": request_id,
                    "kind": kind,
                    "source": source,
                    "virtual_now": virtual_now,
                    "payload": payload,
                }
            )
            stored = self.store.add_delivery(
                {
                    "request_id": request_id,
                    "product_id": product_id,
                    "kind": kind,
                    "virtual_now": virtual_now,
                    "payload": payload,
                    "status": status,
                    "served_by_version": version,
                    "summary": summary,
                    "received_at": received,
                    "answered_at": time.time(),
                }
            )
            fut.set_result(stored)
            return stored
        except BaseException as e:
            fut.set_exception(e)
            raise
        finally:
            self._inflight.pop(key, None)

    async def _serve(self, event: dict) -> tuple[str, str | None, str]:
        live = self._live.get(event["product_id"])
        if live is None:
            return "rejected", None, f"no live version of product {event['product_id']}"
        answer = await live(event)
        return answer["status"], answer.get("served_by_version"), answer.get("summary", "")
