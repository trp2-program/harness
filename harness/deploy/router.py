import asyncio
import time
from collections.abc import Awaitable, Callable

from harness.store import Store

HELD = "held until the client's change order is live; the new rules will answer it"
# decisions on approvals asked under the old rules go to the version that asked
NEVER_HELD = ("approval.decided",)


class NotLive(Exception):
    pass


class Traffic:
    """The traffic channel: each request_id of a product is answered once, by the product's live version."""

    def __init__(self, store: Store):
        self.store = store
        self._live: dict[str, Callable[[dict], Awaitable[dict]]] = {}
        self._inflight: dict[tuple[str, str], asyncio.Future] = {}
        self._held: set[str] = set()
        self._limits: dict[str, asyncio.TimerHandle] = {}
        self._draining: set[asyncio.Task] = set()

    def go_live(self, product_id: str, handler: Callable[[dict], Awaitable[dict]]) -> None:
        """Point a product's traffic at a version; requests already running finish where they started."""
        self._live[product_id] = handler
        self.release(product_id)

    def hold(self, product_id: str, at_most_s: float = 900) -> None:
        """A change order was accepted: new work waits for the version that follows the new rules (D56).

        A change that takes longer than at_most_s gives its held work to the old version after all."""
        self._held.add(product_id)
        if old := self._limits.pop(product_id, None):
            old.cancel()
        self._limits[product_id] = asyncio.get_running_loop().call_later(at_most_s, self.release, product_id)

    def release(self, product_id: str) -> None:
        """Serve held work with the version live now: the new one, or the old one if the change failed."""
        if limit := self._limits.pop(product_id, None):
            limit.cancel()
        if product_id not in self._held:
            return
        self._held.discard(product_id)
        task = asyncio.get_running_loop().create_task(self._drain(product_id))
        self._draining.add(task)
        task.add_done_callback(self._draining.discard)

    async def _drain(self, product_id: str) -> None:
        for held in self.store.deliveries_with(product_id, "deferred", HELD):
            event = {k: held[k] for k in ("product_id", "request_id", "kind", "virtual_now", "payload")}
            event["source"] = "webhook" if held["request_id"].startswith("webhook:") else "deliver"
            try:
                status, version, summary = await self._serve(event)
            except Exception as e:  # noqa: BLE001 - one held request failing must not keep the rest waiting
                status, version, summary = "rejected", None, f"{type(e).__name__}: {e}"[:500]
            self.store.finish_delivery(
                product_id, held["request_id"], status=status, served_by_version=version,
                summary=summary, answered_at=time.time(),
            )  # fmt: skip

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
        if event["product_id"] in self._held and event["kind"] not in NEVER_HELD:
            return "deferred", None, HELD
        live = self._live.get(event["product_id"])
        if live is None:
            return "rejected", None, f"no live version of product {event['product_id']}"
        answer = await live(event)
        return answer["status"], answer.get("served_by_version"), answer.get("summary", "")
