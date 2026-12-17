"""Stand-in Sim Hours world: Halden Trail's services as MCP tools, a practice and a live copy (D35)."""

import copy
from datetime import datetime, timedelta
from types import SimpleNamespace

from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from standin import halden


class ServiceError(ToolError):
    pass


class World:
    """One copy of Halden Trail's services. Amounts are US cents; refusals carry the world's error codes."""

    def __init__(self):
        self.orders = {o["order_id"]: copy.deepcopy(o) for o in halden.ORDERS}
        self.tickets = {
            t["ticket_id"]: {**copy.deepcopy(t), "status": "open", "replies": [], "notes": []}
            for t in halden.TICKETS
        }
        self.returns_90 = dict(halden.RETURNS_90)
        self.refunds: list[dict] = []
        self.credits: list[dict] = []
        self.exchanges: list[dict] = []
        self.replacements: list[dict] = []
        self.labels: list[dict] = []
        self.approvals: dict[str, dict] = {}
        self.posts: list[dict] = []
        self.out_of_stock: set[str] = set()
        self.helpdesk_outage = 0
        self.calls: list[str] = []
        self._done: dict[str, dict] = {}

    def _once(self, key: str, effect) -> dict:
        if not key:
            raise ServiceError("invalid_request: idempotency_key is required")
        if key not in self._done:
            self._done[key] = effect()
        return self._done[key]

    def _record(self, kept: list[dict], prefix: str, **fields) -> dict:
        entry = {f"{prefix}_id": f"{prefix}-{len(kept) + 1}", **fields}
        kept.append(entry)
        return entry

    def _helpdesk(self, tool):
        self.calls.append(tool)
        if self.helpdesk_outage > 0:
            self.helpdesk_outage -= 1
            raise ServiceError("503 Service Unavailable: help desk is down, retry later")

    def _ticket(self, ticket_id):
        if ticket_id not in self.tickets:
            raise ServiceError(f"ticket_unknown: {ticket_id}")
        return self.tickets[ticket_id]

    def _order(self, order_id):
        if order_id not in self.orders:
            raise ServiceError(f"order_unknown: {order_id}")
        return self.orders[order_id]

    def _line(self, order_id, line_id):
        order = self._order(order_id)
        for line in [*order["lines"], order["shipping"]]:
            if line["line_id"] == line_id:
                return line
        raise ServiceError(f"not_found: line {line_id} on {order_id}")

    def _take(self, order_id, line_id, amount, column):
        line = self._line(order_id, line_id)
        if amount <= 0 or amount > line["remaining"]:
            raise ServiceError(f"exceeds_remaining: {line['remaining']} cents remain on {line_id}")
        line[column] += amount
        line["remaining"] -= amount

    # help desk
    def helpdesk_get_ticket(self, ticket_id: str) -> dict:
        self._helpdesk("helpdesk_get_ticket")
        t = self._ticket(ticket_id)
        return {
            "ticket_id": ticket_id,
            "ticket": {
                "id": ticket_id,
                "customer": t["customer_id"],
                "email": t["customer_email"],
                "order_id": t["order_id"] or "",
                "channel": "email",
                "text": t["body"],
                "status": t["status"],
                "created_at": t["created_at"],
            },
            "text": t["body"],
            "replies": len(t["replies"]),
            "notes": len(t["notes"]),
            "merged_into": "",
        }

    def helpdesk_reply(self, ticket_id: str, text: str, idempotency_key: str) -> dict:
        self._helpdesk("helpdesk_reply")
        return self._once(
            idempotency_key, lambda: (self._ticket(ticket_id)["replies"].append(text), {"ok": True})[1]
        )

    def helpdesk_note(self, ticket_id: str, text: str, idempotency_key: str) -> dict:
        self._helpdesk("helpdesk_note")
        return self._once(
            idempotency_key, lambda: (self._ticket(ticket_id)["notes"].append(text), {"ok": True})[1]
        )

    def helpdesk_set_status(self, ticket_id: str, status: str, idempotency_key: str) -> dict:
        self._helpdesk("helpdesk_set_status")
        if status not in {"open", "waiting_on_customer", "with_person", "solved"}:
            raise ServiceError(f"invalid_request: status {status}")
        return self._once(
            idempotency_key, lambda: (self._ticket(ticket_id).update(status=status), {"ok": True})[1]
        )

    def helpdesk_customer_returns(self, customer: str, days: int) -> dict:
        self._helpdesk("helpdesk_customer_returns")
        count = self.returns_90.get(customer, 0)
        past = [{"order_id": f"H-{n}", "date": "2026-11-02"} for n in range(count)]
        return {"customer": customer, "days": days, "count": count, "returns": past}

    # payments
    def payments_get_order(self, order_id: str) -> dict:
        self.calls.append("payments_get_order")
        return {"order": real_order(self._order(order_id))}

    def payments_find_orders(self, query: str) -> dict:
        self.calls.append("payments_find_orders")
        found = [o for o in self.orders.values() if query in (o["customer_id"], o["customer_email"])]
        return {"order_ids": [o["order_id"] for o in found]}

    def payments_refund(
        self, order_id: str, line_id: str, amount: int, idempotency_key: str, reason: str = ""
    ) -> dict:
        self.calls.append("payments_refund")

        def effect():
            self._take(order_id, line_id, amount, "refunded")
            return self._record(self.refunds, "refund", order_id=order_id, line_id=line_id, amount=amount)

        return self._once(idempotency_key, effect)

    def payments_credit(
        self, order_id: str, line_id: str, customer: str, amount: int, idempotency_key: str, reason: str = ""
    ) -> dict:
        self.calls.append("payments_credit")

        def effect():
            self._take(order_id, line_id, amount, "credited")
            return self._record(
                self.credits, "credit", order_id=order_id, line_id=line_id, customer=customer, amount=amount
            )

        return self._once(idempotency_key, effect)

    def payments_exchange(self, order_id: str, line_id: str, sku: str, idempotency_key: str) -> dict:
        self.calls.append("payments_exchange")
        return self._once(
            idempotency_key,
            lambda: self._record(self.exchanges, "exchange", order_id=order_id, line_id=line_id, sku=sku),
        )

    def payments_replacement(self, order_id: str, line_id: str, idempotency_key: str) -> dict:
        self.calls.append("payments_replacement")

        def effect():
            if self._line(order_id, line_id)["sku"] in self.out_of_stock:
                raise ServiceError("out_of_stock: no replacement left")
            return self._record(self.replacements, "replacement", order_id=order_id, line_id=line_id)

        return self._once(idempotency_key, effect)

    def payments_label(self, order_id: str, line_id: str, free: bool, idempotency_key: str) -> dict:
        self.calls.append("payments_label")
        return self._once(
            idempotency_key,
            lambda: self._record(self.labels, "label", order_id=order_id, line_id=line_id, free=free),
        )

    # team chat
    def _channel(self, channel):
        if channel != "refund-approvals":
            raise ServiceError(f"channel_unknown: {channel}")

    def teamchat_request_approval(
        self, channel: str, subject: str, amount: int, reason: str, idempotency_key: str
    ) -> dict:
        self.calls.append("teamchat_request_approval")
        self._channel(channel)

        def effect():
            approval_id = f"A-{len(self.approvals) + 1}"
            self.approvals[approval_id] = {"subject": subject, "amount": amount, "reason": reason}
            return {"approval_id": approval_id, "status": "pending"}

        return self._once(idempotency_key, effect)

    def teamchat_get_approval(self, approval_id: str) -> dict:
        self.calls.append("teamchat_get_approval")
        if approval_id not in self.approvals:
            raise ServiceError(f"approval_unknown: {approval_id}")
        return {"approval": {"status": "pending", "minute": 0, **self.approvals[approval_id]}}

    def teamchat_post(self, channel: str, text: str, idempotency_key: str) -> dict:
        self.calls.append("teamchat_post")
        self._channel(channel)
        return self._once(
            idempotency_key, lambda: self._record(self.posts, "post", channel=channel, text=text)
        )

    # policy pages
    def policy_list(self) -> dict:
        page = halden.policy_page()
        return {"pages": [{"id": page["id"], "title": page["title"], "updated": page["updated"]}]}

    def policy_read(self, page_id: str) -> dict:
        page = halden.policy_page()
        if page_id != page["id"]:
            raise ServiceError(f"not_found: page {page_id}")
        return {"page": {k: page[k] for k in ("title", "updated", "text")}}


def real_order(order: dict) -> dict:
    """The order as the real payments service answers it."""

    def line(entry, sku, name):
        return {
            "line_id": entry["line_id"],
            "sku": sku,
            "name": name,
            "qty": 1,
            "paid": entry["paid"],
            "list_price": entry.get("list_price", entry["paid"]),
            "final_sale": entry.get("final_sale", False),
            "parts": [
                {"part_id": p["title"], "name": p["title"], "list_price": p["list_price"]}
                for p in entry.get("kit_parts", [])
            ],
            "refunded": entry["refunded"],
            "credited": entry["credited"],
            "remaining": entry["remaining"],
        }

    lines = {e["line_id"]: line(e, e["sku"], e["title"]) for e in order["lines"]}
    return {
        "id": order["order_id"],
        "customer": order["customer_id"],
        "email": order["customer_email"],
        "delivered_on": order["delivered_at"],
        "gift": order["gift"],
        "dispute_open": order["dispute_open"],
        "lines": {**lines, "SHIP": line(order["shipping"], "shipping", "Shipping")},
    }


SERVICE_TOOLS = [
    name for name in vars(World) if name.split("_")[0] in {"helpdesk", "payments", "teamchat", "policy"}
]
HALDEN = SimpleNamespace(
    name="Halden Trail", REQUEST=halden.REQUEST, PEOPLE=halden.PEOPLE, answer=halden.answer, world=World,
    tools=SERVICE_TOOLS,
)  # fmt: skip


class StandIn:
    """Holds the practice and live copies and the virtual clock; tokens pick the copy."""

    def __init__(self, factory_token="factory", app_token="app", start="2026-12-14T09:00:00Z", client=None):
        self.client = client or HALDEN
        self.tokens = {factory_token: "practice", app_token: "live"}
        self.copies = {"practice": self.client.world(), "live": self.client.world()}
        self.now = datetime.fromisoformat(start.replace("Z", "+00:00"))
        self.builds: list[dict] = []
        self.questions: list[dict] = []
        self.changes: list[dict] = []

    def world_for(self, token: str) -> World:
        if token not in self.tokens:
            raise ServiceError("unknown token")
        return self.copies[self.tokens[token]]

    def advance(self, minutes: float) -> None:
        self.now += timedelta(minutes=minutes)

    def virtual_now(self) -> str:
        return self.now.isoformat().replace("+00:00", "Z")


def build_server(standin: StandIn) -> MCPServer:
    server = MCPServer("standin-world")

    def token_of(ctx) -> str:
        request = ctx.request_context.request
        return request.headers.get("authorization", "").removeprefix("Bearer ").strip()

    def factory_only(ctx) -> None:
        if standin.tokens.get(token_of(ctx)) != "practice":
            raise ServiceError("tool_not_allowed")

    client = standin.client
    for name in client.tools:
        method = getattr(client.world, name)

        def make(name=name, method=method):
            async def tool(ctx, **kwargs):
                return getattr(standin.world_for(token_of(ctx)), name)(**kwargs)

            return tool

        _register(server, name, method, make())

    @server.tool()
    def view(ctx: Context) -> dict:
        """The client's brief, the people you can ask, the virtual clock and the phase."""
        factory_only(ctx)
        return {
            "client_name": client.name,
            "brief": client.REQUEST,
            "people": [
                {
                    "id": pid,
                    "display_name": who.split(",")[0],
                    "role": who.split(", ")[1],
                    "suggested_questions": [],
                }
                for pid, (who, *_) in client.PEOPLE.items()
            ],
            "clock": {"virtual_now": standin.virtual_now()},
            "phase": "shift" if standin.builds else "order",
        }

    @server.tool()
    def ask_person(persona_id: str, question: str, ctx: Context) -> dict:
        """Ask one person one question of at most 500 characters. Up to 60 questions per order."""
        factory_only(ctx)
        if len(standin.questions) >= 60:
            raise ServiceError("question_limit: 60 questions per order")
        if len(question) > 500:
            raise ServiceError("invalid_request: question is over 500 characters")
        if persona_id not in client.PEOPLE:
            raise ServiceError(f"not_found: person {persona_id}")
        reply = client.answer(persona_id, question)
        standin.questions.append({"persona_id": persona_id, "question": question, "answer": reply})
        return {"answer": reply}

    @server.tool()
    def practice_reset() -> dict:
        """Put the practice copy of the services back to its starting state."""
        standin.copies["practice"] = client.world()
        return {"ok": True}

    @server.tool()
    def mark_build_complete(order_id: str, release: dict) -> dict:
        """Record a release and start the shift."""
        if "version" not in release:
            raise ServiceError("invalid_request: release.version is required")
        repeat = bool(standin.builds)
        if not repeat:
            standin.builds.append({"order_id": order_id, "release": release})
        kept = standin.builds[0]["release"]
        product_id = kept.get("product_id", order_id)
        return {
            "order_id": order_id,
            "product_id": product_id,
            "version": kept["version"],
            "seq": 1,
            "repeat": repeat,
        }

    @server.tool()
    def report_change_live(order_id: str, version: str, commit_sha: str = "") -> dict:
        """Record that a change order is live."""
        if not standin.builds:
            raise ServiceError("build_not_complete")
        standin.changes.append({"order_id": order_id, "version": version, "commit_sha": commit_sha})
        return {"order_id": order_id, "version": version, "seq": len(standin.changes) + 1}

    return server


def _register(server: MCPServer, name: str, method, impl) -> None:
    """Expose World.<name> as a tool with the method's own parameters plus the request context."""
    import inspect

    sig = inspect.signature(method)
    params = [p for p in sig.parameters.values() if p.name != "self"]
    ctx_param = inspect.Parameter("ctx", inspect.Parameter.KEYWORD_ONLY, annotation=Context)

    async def wrapper(**kwargs):
        ctx = kwargs.pop("ctx")
        return await impl(ctx, **kwargs)

    wrapper.__name__ = name
    wrapper.__doc__ = (method.__doc__ or name.replace("_", " ")).strip()
    wrapper.__signature__ = sig.replace(
        parameters=[p.replace(kind=inspect.Parameter.KEYWORD_ONLY) for p in params] + [ctx_param],
        return_annotation=dict,
    )
    wrapper.__annotations__ = {**{p.name: p.annotation for p in params}, "ctx": Context, "return": dict}
    server.tool(name=name)(wrapper)
