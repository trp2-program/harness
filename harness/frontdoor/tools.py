from mcp.server.mcpserver import MCPServer
from pydantic import BaseModel, ConfigDict, model_serializer

from harness import __version__
from harness.deploy.router import Traffic
from harness.orders import Orders
from harness.settings import Settings


class Answer(BaseModel):
    """Optional fields with no value are left out rather than sent as null."""

    @model_serializer(mode="wrap")
    def _without_nulls(self, handler):
        return {k: v for k, v in handler(self).items() if v is not None}


class Description(Answer):
    contract_version: str
    name: str
    version: str
    repo_url: str
    harnesses: list[str]
    models: list[str]


class World(BaseModel):
    model_config = ConfigDict(extra="allow")
    mcp_url: str
    factory_token: str
    app_token: str
    webhook_secret: str | None = None
    inbound_url: str | None = None
    inbound_secret: str | None = None
    expires_at: str | None = None


class Accepted(Answer):
    accepted: bool
    product_id: str
    message: str


class OrderStatus(Answer):
    order_id: str
    state: str
    stage: str | None = None
    note: str | None = None
    release: str | None = None


class DeliveryAnswer(Answer):
    request_id: str
    status: str
    served_by_version: str | None = None
    summary: str


def build_server(settings: Settings, orders: Orders, traffic: Traffic) -> MCPServer:
    server = MCPServer("delivery-harness")

    @server.tool()
    def describe() -> Description:
        """Factory contract v1: who this harness is and what it can route to."""
        return Description(
            contract_version="1",
            name="delivery-harness",
            version=__version__,
            repo_url=settings.repo_url,
            harnesses=settings.harnesses,
            models=settings.models,
        )

    @server.tool()
    async def submit_order(
        order_id: str,
        run_id: str,
        kind: str,
        client_name: str,
        request_text: str,
        world: World,
        virtual_now: str,
        product_id: str | None = None,
        model_gateway: dict | None = None,
    ) -> Accepted:
        """Factory contract v1: accept an order; the same order_id twice is one order."""
        stored, _ = orders.submit(
            {
                "order_id": order_id,
                "run_id": run_id,
                "kind": kind,
                "product_id": product_id,
                "client_name": client_name,
                "request_text": request_text,
                "world": world.model_dump(),
                "virtual_now": virtual_now,
                "model_gateway": model_gateway,
            }
        )
        return Accepted(
            accepted=True, product_id=stored["product_id"], message="accepted, working in the background"
        )

    @server.tool()
    def order_status(order_id: str) -> OrderStatus:
        """Factory contract v1: where an order is."""
        o = orders.store.get_order(order_id)
        if o is None:
            return OrderStatus(order_id=order_id, state="failed", note="unknown order_id")
        return OrderStatus(
            order_id=order_id, state=o["state"], stage=o["stage"], note=o["note"], release=o["release"]
        )

    @server.tool()
    async def deliver(
        product_id: str, request_id: str, kind: str, virtual_now: str, payload: dict
    ) -> DeliveryAnswer:
        """Factory contract v1: pass a live request to the product's live version; repeats change nothing."""
        d = await traffic.deliver(product_id, request_id, kind, virtual_now, payload)
        return DeliveryAnswer(
            request_id=d["request_id"],
            status=d["status"],
            served_by_version=d["served_by_version"],
            summary=(d["summary"] or "")[:2000],
        )

    return server
