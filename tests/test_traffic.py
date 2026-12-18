import asyncio

from harness.deploy.router import Traffic
from harness.store import Store


def version(name, served):
    async def handle(event):
        served.append((name, event["request_id"]))
        return {"status": "handled", "served_by_version": name, "summary": f"{name} did it"}

    return handle


async def settle():
    for _ in range(20):
        await asyncio.sleep(0.01)


async def test_work_arriving_during_a_change_is_served_by_the_new_version(tmp_path):
    served = []
    traffic = Traffic(Store(tmp_path))
    traffic.go_live("p", version("1.0.0", served))
    traffic.hold("p")

    held = await traffic.deliver("p", "t-1", "ticket.created", "now", {"ticket_id": "T-1"})
    approval = await traffic.deliver("p", "a-1", "approval.decided", "now", {"approval_id": "A-1"})
    traffic.go_live("p", version("1.1.0", served))
    await settle()

    assert held["status"] == "deferred"
    assert approval["served_by_version"] == "1.0.0"
    assert served == [("1.0.0", "a-1"), ("1.1.0", "t-1")]
    assert traffic.store.get_delivery("p", "t-1")["served_by_version"] == "1.1.0"
    assert (await traffic.deliver("p", "t-1", "ticket.created", "now", {}))["status"] == "handled"


async def test_when_a_change_fails_the_old_version_serves_what_was_held(tmp_path):
    served = []
    traffic = Traffic(Store(tmp_path))
    traffic.go_live("p", version("1.0.0", served))
    traffic.hold("p")
    await traffic.deliver("p", "t-1", "ticket.created", "now", {"ticket_id": "T-1"})

    traffic.release("p")
    await settle()

    assert served == [("1.0.0", "t-1")]


async def test_work_held_before_a_restart_is_held_again(tmp_path):
    served = []
    traffic = Traffic(Store(tmp_path))
    traffic.go_live("p", version("1.0.0", served))
    traffic.hold("p")
    await traffic.deliver("p", "t-1", "ticket.created", "now", {"ticket_id": "T-1"})

    restarted = Traffic(Store(tmp_path))
    restarted.go_live("p", version("1.0.0", served))
    restarted.hold("p")
    restarted.go_live("p", version("1.1.0", served))
    await settle()

    assert served == [("1.1.0", "t-1")]


async def test_an_earlier_changes_time_limit_does_not_release_a_later_hold(tmp_path):
    traffic = Traffic(Store(tmp_path / "state"))
    traffic.hold("p", at_most_s=0.05)
    traffic.release("p")
    traffic.hold("p", at_most_s=60)

    await asyncio.sleep(0.1)

    assert "p" in traffic._held
