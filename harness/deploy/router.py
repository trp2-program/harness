import asyncio
import time

from harness.store import Store


class Traffic:
    """The traffic channel: each request_id is answered once, by the product's live version."""

    def __init__(self, store: Store):
        self.store = store
        self._live: dict[str, object] = {}
        self._inflight: dict[str, asyncio.Future] = {}

    async def deliver(
        self, product_id: str, request_id: str, kind: str, virtual_now: str, payload: dict
    ) -> dict:
        done = self.store.get_delivery(request_id)
        if done:
            return done
        if request_id in self._inflight:
            return await asyncio.shield(self._inflight[request_id])
        fut = asyncio.get_running_loop().create_future()
        self._inflight[request_id] = fut
        try:
            received = time.time()
            status, version, summary = await self._serve(product_id, request_id, kind, virtual_now, payload)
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
            self._inflight.pop(request_id, None)

    async def _serve(self, product_id, request_id, kind, virtual_now, payload) -> tuple[str, str | None, str]:
        if product_id not in self._live:
            return "rejected", None, f"no live version of product {product_id}"
        raise NotImplementedError("live versions arrive in M5")
