"""A whole Halden Trail run on the stand-in, through the real harness and real models, scored (D35).

uv run --env-file .env python scripts/rehearse.py [output folder]
"""

import asyncio
import json
import logging
import socket
import sys
import tempfile
import threading
import time
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

import uvicorn

from harness.app import build_services
from harness.settings import Settings
from standin import corvo, halden
from standin.score import score
from standin.world import HALDEN, StandIn, build_server

log = logging.getLogger("rehearse")
RUN = "rehearsal"
CLIENTS = {
    "halden": SimpleNamespace(
        world=HALDEN, NAME="Halden Trail", REQUEST=halden.REQUEST, CHANGE=halden.CHANGE, EXPECTED=halden.EXPECTED,
        CHANGED_EXPECTED=halden.CHANGED_EXPECTED, score=score, RESENDS=["T-1", "T-2", "T-9", "T-11"],
        AGAIN=["T-1", "T-7"], event_for=lambda key: ("ticket.created", {"ticket_id": key, "order_id": None}),
    ),
    "corvo": SimpleNamespace(
        world=corvo.CLIENT, NAME=corvo.NAME, REQUEST=corvo.REQUEST, CHANGE=corvo.CHANGE, EXPECTED=corvo.EXPECTED,
        CHANGED_EXPECTED=corvo.CHANGED_EXPECTED, score=corvo.score, RESENDS=corvo.RESENDS, AGAIN=["T-2", "T-7"],
        event_for=corvo.event_for,
    ),
}  # fmt: skip


def serve_world(standin: StandIn) -> str:
    app = build_server(standin).streamable_http_app(json_response=True, stateless_http=True, host="0.0.0.0")
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    server = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
    threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True).start()
    while not server.started:
        time.sleep(0.05)
    return f"http://127.0.0.1:{sock.getsockname()[1]}/mcp"


async def wait_for(what, check, timeout_s: float, services, order_id):
    started = time.time()
    while not check():
        order = services.store.get_order(order_id)
        if order["state"] == "failed":
            raise RuntimeError(f"{what}: order failed: {order['note']}")
        if time.time() - started > timeout_s:
            raise TimeoutError(f"{what}: still {order['state']}/{order['stage']} after {timeout_s:.0f} s")
        await asyncio.sleep(2)
    return time.time() - started


async def main(out: Path, client_name: str = "halden") -> None:
    client = CLIENTS[client_name]
    standin = StandIn(client=client.world)
    url = serve_world(standin)
    settings = Settings(
        signing_secret="", state_dir=out / "state", workdir=out / "work", work_on_orders=True,
        git_remote=str(out / "remotes"),
    )  # fmt: skip
    services = build_services(settings)
    world = {"mcp_url": url, "factory_token": "factory", "app_token": "app", "expires_at": ""}
    report: dict = {"client": client.NAME, "started": time.strftime("%H:%M:%S")}
    sent = Counter()

    async def deliver(key, request_id=None):
        sent["deliveries"] += 1
        kind, payload = client.event_for(key)
        answer = await services.traffic.deliver(
            product_id, request_id or f"d-{key}", kind, standin.virtual_now(), payload
        )
        sent[f"status {answer['status']}"] += 1
        return answer

    async def approve_all():
        for approval_id, asked in list(standin.copies["live"].approvals.items()):
            body = {"type": "approval.decided", "timestamp": standin.virtual_now(),
                    "data": {"approval_id": approval_id, "subject": asked["subject"], "amount": asked["amount"],
                             "decision": "approved", "by": "tomas"}}  # fmt: skip
            for _ in range(2):
                sent["approvals"] += 1
                await services.traffic.webhook(RUN, f"wh-{approval_id}", body)

    order = {"order_id": "o-new", "run_id": RUN, "kind": "new_product", "client_name": client.NAME,
             "request_text": client.REQUEST, "world": world, "virtual_now": standin.virtual_now()}  # fmt: skip
    stored, _ = services.orders.submit(order)
    product_id = stored["product_id"]
    report["build_s"] = round(await wait_for("build", lambda: standin.builds, 2400, services, "o-new"))
    live = standin.copies["live"]

    live.helpdesk_outage = 4
    await asyncio.gather(*(deliver(t) for t in client.EXPECTED))
    await approve_all()
    await asyncio.gather(*(deliver(t, f"again-{t}") for t in client.RESENDS))
    await asyncio.gather(*(deliver(t) for t in client.AGAIN))
    passed, problems = client.score(live, client.EXPECTED)
    report["policy_v1"] = f"{passed}/{len(client.EXPECTED)}"
    report["policy_v1_problems"] = problems
    log.info("policy v1: %s %s", report["policy_v1"], problems)

    change = {**order, "order_id": "o-change", "kind": "change", "product_id": product_id,
              "request_text": client.CHANGE}  # fmt: skip
    services.orders.submit(change)
    stand_in_traffic = asyncio.create_task(_keep_sending(deliver, list(client.EXPECTED)))
    report["change_s"] = round(await wait_for("change", lambda: standin.changes, 1200, services, "o-change"))
    stand_in_traffic.cancel()
    standin.advance(60 * 20)
    await asyncio.gather(*(deliver(t) for t in client.CHANGED_EXPECTED))
    await approve_all()
    passed, problems = client.score(live, client.CHANGED_EXPECTED)
    report["policy_v2"] = f"{passed}/{len(client.CHANGED_EXPECTED)}"
    report["policy_v2_problems"] = problems
    report["deliveries"] = dict(sent)
    report["questions"] = len(standin.questions)
    rows = services.pipeline.ledger.rows()
    report["ledger"] = [
        {k: r[k] for k in ("stage", "model", "calls", "seconds", "cost_usd", "outcome")} for r in rows
    ]
    report["cost_usd"] = round(sum(r["cost_usd"] for r in rows), 4)
    print(json.dumps(report, indent=1))
    (out / "report.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    services.supervisor.stop_all()


async def _keep_sending(deliver, tickets):
    """Tickets keep arriving while the change is built; each is a re-send, so it may move no new money."""
    n = 0
    while True:
        await deliver(tickets[n % len(tickets)], f"during-change-{n}")
        n += 1
        await asyncio.sleep(1.5)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    for noisy in ("httpx", "mcp", "uvicorn"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(tempfile.mkdtemp())
    asyncio.run(main(out, sys.argv[2] if len(sys.argv) > 2 else "halden"))
