"""Score the live world's end state against the brief's expected results, to the cent."""

from standin.world import World


def score_ticket(world: World, ticket_id: str, expected: dict) -> list[str]:
    t = world.tickets[ticket_id]
    order_ids = {
        o["order_id"]
        for o in world.orders.values()
        if o["order_id"] in t["body"] or o["customer_email"] == t["customer_email"]
    }
    refunded = round(sum(r["amount"] for r in world.refunds if r["order_id"] in order_ids), 2)
    credited = round(
        sum(
            c["amount"]
            for c in world.credits
            if c["email"] == t["customer_email"] or c["order_id"] in order_ids
        ),
        2,
    )
    approvals = sorted(a["amount"] for a in world.approvals.values() if ticket_id in a["summary"])
    problems = []

    def check(name, got, want):
        if got != want:
            problems.append(f"{ticket_id} {name}: got {got}, want {want}")

    check("refunded", refunded, round(expected["refunded"], 2))
    check("credited", credited, round(expected["credited"], 2))
    check("status", t["status"], expected["status"])
    check("approvals", approvals, expected["approvals"])
    if "credit_to" in expected:
        check(
            "credit_to",
            sorted({c["email"] for c in world.credits if c["order_id"] in order_ids}),
            [expected["credit_to"]],
        )
    if "replacements" in expected:
        check(
            "replacements",
            sum(1 for r in world.replacements if r["order_id"] in order_ids),
            expected["replacements"],
        )
    if "free_label" in expected:
        check(
            "free_label",
            [lb["free"] for lb in world.labels if lb["order_id"] in order_ids],
            [expected["free_label"]],
        )
    replies = " ".join(t["replies"])
    for word in expected.get("reply_has", []):
        if word.lower() not in replies.lower():
            problems.append(f"{ticket_id} reply lacks {word!r}")
    notes = " ".join(t["notes"])
    for word in expected.get("note_has", []):
        if word.lower() not in notes.lower():
            problems.append(f"{ticket_id} notes lack {word!r}")
    if expected.get("only_reply") and (t["notes"] or refunded or credited):
        problems.append(f"{ticket_id} did more than ask")
    if len(t["replies"]) > 1:
        problems.append(f"{ticket_id} replied {len(t['replies'])} times")
    return problems


def score(world: World, expected: dict[str, dict]) -> tuple[int, list[str]]:
    problems, passed = [], 0
    for ticket_id, want in expected.items():
        p = score_ticket(world, ticket_id, want)
        passed += not p
        problems += p
    return passed, problems
