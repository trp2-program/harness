"""After a shift, the deliveries that went wrong, grouped and filed on the product's repo (D40)."""

import json
import re
from collections import defaultdict
from pathlib import Path

from harness.deploy.router import HELD

LATE_S = 60
# ids and figures differ between deliveries that failed the same way
VARIES = re.compile(r"'[^']*'|\b[A-Z]{1,5}-[\w-]*\d[\w-]*\b|\$?\d[\d,]*(?:\.\d+)?")


def trouble(delivery: dict) -> str | None:
    summary = delivery.get("summary") or ""
    if delivery["status"] == "rejected":
        return "rejected"
    # a deferred answer waiting on an approval is finished; only held work can be left waiting
    if delivery["status"] == "deferred" and summary == HELD:
        return "never finished"
    if "refused an action" in summary:
        return "handed to a person after a service refused"
    if summary.startswith("no work for a") or re.search(r"error", summary, re.IGNORECASE):
        return "hit an error"
    if delivery["answered_at"] - delivery["received_at"] > LATE_S:
        return f"answered after {LATE_S} s"
    return None


def group_failures(deliveries: list[dict], product_id: str, version: str) -> dict[str, list[dict]]:
    groups = defaultdict(list)
    for d in deliveries:
        if d["product_id"] != product_id or d["served_by_version"] != version:
            continue
        if (why := trouble(d)) is not None:
            groups[f"{why}|{d['kind']}|{VARIES.sub('#', d.get('summary') or '')[:160]}"].append(d)
    return dict(groups)


async def file_failures(
    deliveries: list[dict], repo, product_id: str, version: str, seen_path: Path, limit: int = 10
) -> list[str]:
    """One issue per group, largest first; a group already filed for this version is not filed again."""
    seen = json.loads(seen_path.read_text(encoding="utf-8")) if seen_path.exists() else []
    groups = sorted(group_failures(deliveries, product_id, version).items(), key=lambda g: -len(g[1]))
    filed = []
    for key, items in groups[:limit]:
        if key in seen:
            continue
        why, kind, summary = key.split("|", 2)
        ids = ", ".join(d["request_id"] for d in items[:20])
        body = (f"Deliveries of `{kind}` served by {version} that {why}.\n\n"
                f"- Count: {len(items)}\n- Request ids: {ids}{' …' if len(items) > 20 else ''}\n"
                f"- Summary: {items[0].get('summary') or '(none)'}\n")  # fmt: skip
        await repo.open_issue(f"{version}: {len(items)} deliveries {why} ({kind})", body)
        seen.append(key)
        filed.append(key)
    seen_path.parent.mkdir(parents=True, exist_ok=True)
    seen_path.write_text(json.dumps(seen, indent=1), encoding="utf-8")
    return filed
