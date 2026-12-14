"""Stand-in Sim Hours world: Halden Trail's services as MCP tools, a practice and a live copy (D35)."""

import copy
from datetime import datetime, timedelta

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from standin import halden


class ServiceError(ToolError):
    pass


class World:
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
        self.out_of_stock: set[tuple[str, str]] = set()
        self.helpdesk_outage = 0
        self.calls: list[str] = []
        self._done: dict[tuple[str, str], dict] = {}

    def _once(self, tool: str, key: str | None, effect) -> dict:
        if not key:
            raise ServiceError(f"{tool}: idempotency_key is required")
        if (tool, key) in self._done:
            return self._done[(tool, key)]
        result = effect()
        self._done[(tool, key)] = result
        return result

    def _helpdesk(self, tool):
        self.calls.append(tool)
        if self.helpdesk_outage > 0:
            self.helpdesk_outage -= 1
            raise ServiceError("503 Service Unavailable: help desk is down, retry later")

    def _ticket(self, ticket_id):
        if ticket_id not in self.tickets:
            raise ServiceError(f"no ticket {ticket_id}")
        return self.tickets[ticket_id]

    def _order(self, order_id):
        if order_id not in self.orders:
            raise ServiceError(f"no order {order_id}")
        return self.orders[order_id]

    def _line(self, order_id, line_id):
        for line in self._order(order_id)["lines"]:
            if line["line_id"] == line_id:
                return line
        raise ServiceError(f"no line {line_id} on {order_id}")

    # help desk
    def helpdesk_get_ticket(self, ticket_id: str) -> dict:
        self._helpdesk("helpdesk_get_ticket")
        t = self._ticket(ticket_id)
        return {k: t[k] for k in ("ticket_id", "customer_email", "created_at", "subject", "body", "status")}

    def helpdesk_reply(self, ticket_id: str, body: str, idempotency_key: str) -> dict:
        self._helpdesk("helpdesk_reply")
        return self._once(
            "helpdesk_reply",
            idempotency_key,
            lambda: (self._ticket(ticket_id)["replies"].append(body), {"ok": True})[1],
        )

    def helpdesk_note(self, ticket_id: str, body: str, idempotency_key: str) -> dict:
        self._helpdesk("helpdesk_note")
        return self._once(
            "helpdesk_note",
            idempotency_key,
            lambda: (self._ticket(ticket_id)["notes"].append(body), {"ok": True})[1],
        )

    def helpdesk_set_status(self, ticket_id: str, status: str, idempotency_key: str) -> dict:
        self._helpdesk("helpdesk_set_status")
        if status not in {"waiting_on_customer", "with_person", "solved"}:
            raise ServiceError(f"unknown status {status}")

        def effect():
            self._ticket(ticket_id)["status"] = status
            return {"ok": True}

        return self._once("helpdesk_set_status", idempotency_key + status, effect)

    def helpdesk_customer_returns(self, email: str, days: int = 90) -> dict:
        self._helpdesk("helpdesk_customer_returns")
        return {"email": email, "days": days, "count": self.returns_90.get(email, 0)}

    # payments and orders
    def payments_get_order(self, order_id: str) -> dict:
        self.calls.append("payments_get_order")
        return copy.deepcopy(self._order(order_id))

    def payments_find_orders(self, email: str) -> dict:
        self.calls.append("payments_find_orders")
        return {"orders": [o["order_id"] for o in self.orders.values() if o["customer_email"] == email]}

    def payments_refund(
        self,
        order_id: str,
        amount: float,
        idempotency_key: str,
        line_id: str = "",
        shipping: bool = False,
        reason: str = "",
    ) -> dict:
        self.calls.append("payments_refund")

        def effect():
            if shipping:
                order = self._order(order_id)
                if amount > order["shipping_fee"] + 1e-9:
                    raise ServiceError("refund exceeds the shipping fee")
            else:
                line = self._line(order_id, line_id)
                if amount > line["price_paid"] - line["refunded"] + 1e-9:
                    raise ServiceError("refund exceeds the line's remaining paid amount")
                line["refunded"] = round(line["refunded"] + amount, 2)
            refund = {
                "refund_id": f"R-{len(self.refunds) + 1}",
                "order_id": order_id,
                "line_id": line_id,
                "amount": round(amount, 2),
                "shipping": shipping,
            }
            self.refunds.append(refund)
            return refund

        return self._once("payments_refund", idempotency_key, effect)

    def payments_credit(self, email: str, amount: float, idempotency_key: str, order_id: str = "") -> dict:
        self.calls.append("payments_credit")

        def effect():
            credit = {
                "credit_id": f"C-{len(self.credits) + 1}",
                "email": email,
                "amount": round(amount, 2),
                "order_id": order_id,
            }
            self.credits.append(credit)
            return credit

        return self._once("payments_credit", idempotency_key, effect)

    def payments_exchange(self, order_id: str, line_id: str, idempotency_key: str) -> dict:
        self.calls.append("payments_exchange")
        return self._once(
            "payments_exchange",
            idempotency_key,
            lambda: (self.exchanges.append({"order_id": order_id, "line_id": line_id}), {"ok": True})[1],
        )

    def payments_replacement(self, order_id: str, line_id: str, idempotency_key: str) -> dict:
        self.calls.append("payments_replacement")

        def effect():
            if (order_id, line_id) in self.out_of_stock:
                return {"ok": False, "out_of_stock": True}
            self.replacements.append({"order_id": order_id, "line_id": line_id})
            return {"ok": True, "out_of_stock": False}

        return self._once("payments_replacement", idempotency_key, effect)

    def payments_label(self, order_id: str, free: bool, idempotency_key: str) -> dict:
        self.calls.append("payments_label")
        return self._once(
            "payments_label",
            idempotency_key,
            lambda: (self.labels.append({"order_id": order_id, "free": free}), {"ok": True})[1],
        )

    # team chat
    def teamchat_request_approval(
        self, channel: str, amount: float, summary: str, idempotency_key: str
    ) -> dict:
        self.calls.append("teamchat_request_approval")

        def effect():
            approval_id = f"A-{len(self.approvals) + 1}"
            self.approvals[approval_id] = {"channel": channel, "amount": round(amount, 2), "summary": summary}
            return {"approval_id": approval_id}

        return self._once("teamchat_request_approval", idempotency_key, effect)

    def teamchat_post(self, channel: str, text: str, idempotency_key: str) -> dict:
        self.calls.append("teamchat_post")
        return self._once(
            "teamchat_post",
            idempotency_key,
            lambda: (self.posts.append({"channel": channel, "text": text}), {"ok": True})[1],
        )


SERVICE_TOOLS = [name for name in vars(World) if name.split("_")[0] in {"helpdesk", "payments", "teamchat"}]


class StandIn:
    """Holds the practice and live copies and the virtual clock; tokens pick the copy."""

    def __init__(self, factory_token="factory", app_token="app", start="2026-12-14T09:00:00Z"):
        self.tokens = {factory_token: "practice", app_token: "live"}
        self.copies = {"practice": World(), "live": World()}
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

    for name in SERVICE_TOOLS:
        method = getattr(World, name)

        def make(name=name, method=method):
            async def tool(ctx, **kwargs):
                return getattr(standin.world_for(token_of(ctx)), name)(**kwargs)

            return tool

        _register(server, name, method, make())

    @server.tool()
    def world_brief() -> dict:
        """The client's request and the people you can ask."""
        return {
            "client_name": "Halden Trail",
            "request": halden.REQUEST,
            "people": [{"id": pid, "name_and_role": p[0]} for pid, p in halden.PEOPLE.items()],
        }

    @server.tool()
    def world_ask(person_id: str, question: str) -> dict:
        """Ask one person one question. Up to 60 questions per order."""
        if len(standin.questions) >= 60:
            raise ServiceError("question limit reached (60 per order)")
        if person_id not in halden.PEOPLE:
            raise ServiceError(f"no person {person_id}")
        reply = halden.answer(person_id, question)
        standin.questions.append({"person_id": person_id, "question": question, "answer": reply})
        return {"person_id": person_id, "answer": reply}

    @server.tool()
    def world_clock() -> dict:
        """The virtual time."""
        return {"virtual_now": standin.virtual_now(), "phase": "shift"}

    @server.tool()
    def mark_build_complete(order_id: str, release: dict) -> dict:
        """Record a release and start the shift."""
        standin.builds.append({"order_id": order_id, "release": release})
        return {"ok": True}

    @server.tool()
    def report_change_live(order_id: str, version: str, commit_sha: str) -> dict:
        """Record that a change order is live."""
        standin.changes.append({"order_id": order_id, "version": version, "commit_sha": commit_sha})
        return {"ok": True}

    return server


def _register(server: MCPServer, name: str, method, impl) -> None:
    """Expose World.<name> as a tool with the method's own parameters plus the request context."""
    import inspect

    from mcp.server.mcpserver import Context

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
