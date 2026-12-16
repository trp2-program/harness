import hashlib
import re

from harness.store import Store


def new_product_id(client_name: str, order_id: str, run_id: str = "") -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", client_name.lower()).strip("-")[:30] or "product"
    return f"{slug}-{hashlib.sha256(f'{order_id}|{run_id}'.encode()).hexdigest()[:6]}"


class Orders:
    """Accepts orders once and hands new ones to the pipeline, which runs in the background."""

    def __init__(self, store: Store, start_pipeline=None):
        self.store = store
        self._start = start_pipeline or (lambda order: None)

    def submit(self, order: dict) -> tuple[dict, bool]:
        if order["kind"] == "change":
            product_id = order.get("product_id") or self.store.product_of_run(order["run_id"]) or "unknown"
        else:
            product_id = new_product_id(
                order.get("client_name") or "product", order["order_id"], order.get("run_id") or ""
            )
        earlier = self.store.get_order(order["order_id"])
        if earlier and earlier.get("run_id") != order.get("run_id"):
            # order ids repeat across runs; a new run's order is new work
            self.store.forget_order(order["order_id"])
        stored, created = self.store.add_order({**order, "product_id": product_id})
        if created:
            self._start(stored)
        return stored, created
