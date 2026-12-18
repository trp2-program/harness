from harness.watch import file_failures, group_failures


def delivery(request_id, status="handled", summary="refund of $12.00 sent", version="1.0.0", took=2.0,
             kind="ticket.created"):  # fmt: skip
    return {"request_id": request_id, "product_id": "p", "kind": kind, "status": status, "summary": summary,
            "served_by_version": version, "received_at": 100.0, "answered_at": 100.0 + took}  # fmt: skip


SHIFT = [
    delivery("r-1"),
    delivery("r-2", "rejected", "could not handle ticket.created: KeyError: 'T-12'"),
    delivery("r-3", "rejected", "could not handle ticket.created: KeyError: 'T-40'"),
    delivery("r-4", summary="a service refused an action; handed to a person"),
    delivery("r-5", took=95.0),
    delivery("r-6", "rejected", "could not handle ticket.created: KeyError: 'T-9'", version="1.1.0"),
    delivery(
        "r-7", kind="schedule.renewals", summary="no work for a schedule.renewals event: AttributeError"
    ),  # fmt: skip
]


def test_a_shifts_failures_are_grouped_by_what_went_wrong_and_ordinary_answers_are_left_out():
    groups = group_failures(SHIFT, "p", "1.0.0")

    assert sorted(sorted(d["request_id"] for d in g) for g in groups.values()) == [
        ["r-2", "r-3"], ["r-4"], ["r-5"], ["r-7"]
    ]  # fmt: skip


class Repo:
    def __init__(self):
        self.issues = []

    async def open_issue(self, title, body):
        self.issues.append((title, body))
        return len(self.issues)


async def test_each_group_is_filed_once_with_its_count_and_request_ids(tmp_path):
    repo, seen = Repo(), tmp_path / "watch" / "p-1.0.0.json"

    first = await file_failures(SHIFT, repo, "p", "1.0.0", seen)
    again = await file_failures(SHIFT, repo, "p", "1.0.0", seen)

    assert len(first) == len(repo.issues) == 4 and again == []
    title, body = repo.issues[0]
    assert title.startswith("1.0.0: 2 deliveries rejected")
    assert "r-2" in body and "r-3" in body


def test_a_delivery_waiting_on_an_approval_is_not_a_failure():
    from harness.deploy.router import HELD

    waiting = delivery("r-8", "deferred", "awaiting approval of $300.00")
    held = delivery("r-9", "deferred", HELD)
    groups = group_failures([waiting, held], "p", "1.0.0")

    assert [d["request_id"] for g in groups.values() for d in g] == ["r-9"]
