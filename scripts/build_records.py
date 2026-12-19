"""Rebuilds deliveries/, ledger/, conversations/, checks/, RELEASES.md and the tables of RESULTS.md from state/."""
# ruff: noqa: E501

import json
import shutil
from collections import defaultdict
from pathlib import Path

import yaml

from harness.records.export import export_records
from harness.store import Store

STATE, WORK, OUT = Path("state"), Path("work"), Path(".")
KEPT = ("checks.json", "cases.json", "votes.json", "mutations.json")


def load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def lines(path: Path) -> list[dict]:
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def table(head: list[str], rows: list[list]) -> str:
    out = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    return "\n".join(out + ["| " + " | ".join(str(c) for c in r) + " |" for r in rows])


def gate_records() -> list[list]:
    shutil.rmtree(OUT / "checks", ignore_errors=True)
    rows = []
    for folder in sorted(p for p in (STATE / "checks").glob("*/*") if (p / "checks.json").exists()):
        product, version = folder.parts[-2:]
        out = OUT / "checks" / product / version
        out.mkdir(parents=True)
        for f in [*(folder / n for n in KEPT), *folder.glob("verdict-*.json")]:
            if f.exists():
                shutil.copy(f, out / f.name)
        checks = load(folder / "checks.json")["checks"]
        mold = STATE / "releases" / product / version / "mold" / "mold.yaml"
        rules = yaml.safe_load(mold.read_text(encoding="utf-8"))["rules"] if mold.exists() else []
        by_rule = {r["id"]: [c["id"] for c in checks if r["id"] in c["rule_ids"]] for r in rules}
        text = table(
            ["Rule", "Text", "Assumed", "Checks"],
            [
                [r["id"], r["text"].replace("|", "/"), "yes" if r.get("default") else "", ", ".join(by_rule[r["id"]]) or "**none**"]
                for r in rules
            ],
        )  # fmt: skip
        (out / "RULES.md").write_text(
            f"# {product} {version}: which checks cover each rule\n\n{text}\n", encoding="utf-8", newline="\n"
        )
        planted = load(folder / "mutations.json") if (folder / "mutations.json").exists() else None
        verdicts = sorted(folder.glob("verdict-*.json"), key=lambda p: p.stat().st_mtime)
        last = load(verdicts[-1]) if verdicts else {"failures": [], "disputed": []}
        rows.append([
            product, version, len(rules), sum(not c for c in by_rule.values()) if rules else "-", len(checks),
            len(verdicts), len({f["check_id"] for f in last["failures"]}), len(last["disputed"]),
            f"{planted['caught']} of {planted['planted']}" if planted else "not run",
        ])  # fmt: skip
    return rows


def results(gates: list[list]) -> str:
    store = Store(STATE)
    scores = {r["run_id"]: r for r in load(OUT / "results" / "scores.json")["runs"]}
    ledger, deliveries = lines(STATE / "ledger.jsonl"), store.deliveries()
    released = {(r["product_id"], r["version"]): r for r in store.releases()}
    run_of = {row["product"]: row["run_id"] for row in ledger}
    by_run, by_stage = defaultdict(list), defaultdict(list)
    for row in ledger:
        by_run[row["run_id"]].append(row)
        by_stage[row["run_id"], row["stage"]].append(row)

    runs, stages, changes, served = [], [], [], []
    for run, rows in by_run.items():
        product, cost = rows[0]["product"], sum(r["cost_usd"] for r in rows)
        score = scores.get(run, {})
        mine = [d for d in deliveries if d["product_id"] == product and d["kind"] != "refund.settled"]
        runs.append([
            run[-12:], score.get("scenario", "-"), score.get("score", "-"), product, len(mine), f"{cost:.4f}",
            f"{cost / len(mine):.5f}" if mine else "-", round(sum(r["seconds"] for r in rows)),
        ])  # fmt: skip
        for stage in dict.fromkeys(r["stage"] for r in rows):
            part = by_stage[run, stage]
            stages.append([
                run[-12:], stage, len(part), sum(r["calls"] for r in part), sum(r["input_tokens"] for r in part),
                sum(r["output_tokens"] for r in part), f"{sum(r['cost_usd'] for r in part):.4f}",
                round(sum(r["seconds"] for r in part)), sum(r["outcome"] != "ok" for r in part),
            ])  # fmt: skip
    for (product, version), r in released.items():
        if version == "1.0.0" or (product, "1.0.0") not in released:
            continue
        since = released[product, "1.0.0"]["released_at"]
        part = [x for x in ledger if x["product"] == product and since < x["started_at"] <= r["released_at"]]
        first = min(x["started_at"] for x in part if x["stage"] == "mold")
        part = [x for x in part if x["started_at"] >= first]
        changes.append([
            product, version, r["commit_sha"][:8], f"{sum(x['cost_usd'] for x in part):.4f}",
            round(r["released_at"] - first), run_of[product][-12:],
        ])  # fmt: skip
    groups = defaultdict(list)
    for d in deliveries:
        if d["served_by_version"] and d["kind"] != "refund.settled":
            groups[d["product_id"], d["served_by_version"]].append(d)
    for (product, version), ds in groups.items():
        took = sorted(d["answered_at"] - d["received_at"] for d in ds if d["answered_at"])
        kinds = [sum(d["status"] == s for d in ds) for s in ("handled", "deferred", "rejected")]
        middle, longest = (f"{took[len(took) // 2]:.1f}", f"{took[-1]:.1f}") if took else ("-", "-")
        served.append([product, version, len(ds), *kinds, middle, longest])
    reads = lines(STATE / "readings.jsonl") if (STATE / "readings.jsonl").exists() else []
    read_cost = sum(r["cost_usd"] for r in reads)
    shutil.copy(STATE / "readings.jsonl", OUT / "ledger" / "readings.jsonl")

    total = sum(r["cost_usd"] for r in ledger)
    return "\n\n".join([
        "## Runs on Sim Hours",
        table(["Run", "Scenario", "Score", "Product", "Deliveries", "Cost $", "Cost per delivery $", "Stage time s"], runs),
        f"Building cost ${total:.4f} over {len(ledger)} stage runs. Reading customers' messages cost ${read_cost:.4f} over "
        f"{len(reads)} readings (`ledger/readings.jsonl`). Runs are named by the last part of their id.",
        "## Per stage",
        table(["Run", "Stage", "Stage runs", "Model calls", "Tokens in", "Tokens out", "Cost $", "Seconds", "Failed"], stages),
        "## Per accepted change",
        table(["Product", "Version", "Commit", "Cost $", "Seconds, first stage to live", "Run"], changes),
        "## Per version served",
        table(["Product", "Version", "Deliveries", "Handled", "Deferred", "Rejected", "Middle s", "Longest s"], served),
        "Times run from receiving a delivery to finishing it, so work held for a change order counts its wait.",
        "## Gate",
        table(["Product", "Version", "Rules", "Rules without a check", "Checks", "Verdicts", "Upheld failures in the last",
               "Disputed in the last", "Planted bugs caught"], gates),
    ])  # fmt: skip


def main() -> None:
    for name in ("deliveries", "ledger", "conversations"):
        shutil.rmtree(OUT / name, ignore_errors=True)
    export_records(Store(STATE), STATE / "ledger.jsonl", WORK, OUT)
    head = (OUT / "results" / "ROUTING.md").read_text(encoding="utf-8").rstrip()
    built = results(gate_records())
    (OUT / "RESULTS.md").write_text(f"{head}\n\n{built}\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
