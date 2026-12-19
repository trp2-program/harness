"""The graded records, one file per run: deliveries/, ledger/, conversations/ and RELEASES.md (D18)."""

import json
import shutil
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path

from harness.store import Store


def export_records(store: Store, ledger_path: Path, workdir: Path, out: Path) -> Path:
    # a later run can reuse an order id, so a released product's run comes from its release
    runs = store.runs() | {r["product_id"]: r["run_id"] for r in store.releases()}
    by_run: dict[str, list[str]] = defaultdict(list)
    for d in store.deliveries():
        by_run[runs.get(d["product_id"], "unknown")].append(json.dumps(d, sort_keys=True))
    _write_all(out / "deliveries", by_run)

    stages: dict[str, list[str]] = defaultdict(list)
    if ledger_path.exists():
        for line in ledger_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                stages[json.loads(line).get("run_id") or "unknown"].append(line)
    _write_all(out / "ledger", stages)

    for product in runs:
        talk = workdir / product / "conversations"
        if talk.is_dir():
            shutil.copytree(talk, out / "conversations" / product, dirs_exist_ok=True)

    rows = ["| Product | Version | Run | Commit | Repository | Released (UTC) |", "|---|---|---|---|---|---|"]
    for r in store.releases():
        at = datetime.fromtimestamp(r["released_at"], UTC).strftime("%Y-%m-%d %H:%M")
        cells = [r["product_id"], r["version"], r["run_id"], r["commit_sha"], r["repo_url"], at]
        rows.append("| " + " | ".join(cells) + " |")
    (out / "RELEASES.md").write_text(
        "# Releases\n\n" + "\n".join(rows) + "\n", encoding="utf-8", newline="\n"
    )
    return out


def _write_all(folder: Path, groups: dict[str, list[str]]) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for run, lines in groups.items():
        (folder / f"{run}.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
