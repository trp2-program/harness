"""Bugs planted in a released module, and which of them the gate's checks catch (D23)."""

import ast
import json
from pathlib import Path

from harness.build.gate import run_apart

SWAP = {ast.Gt: ast.GtE, ast.GtE: ast.Gt, ast.Lt: ast.LtE, ast.LtE: ast.Lt}


def _spots(tree: ast.AST) -> list[tuple[str, int]]:
    """Where a bug can go: a named fee or limit, or a comparison at a boundary."""
    constants, boundaries = [], []
    for i, node in enumerate(ast.walk(tree)):
        if (
            isinstance(node, ast.Assign)
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
            and node.targets[0].id.isupper()
            and isinstance(node.value, ast.Constant)
            and type(node.value.value) is int
            and node.value.value > 1
        ):
            constants.append(("fee" if "FEE" in node.targets[0].id else "limit", i))
        elif isinstance(node, ast.Compare) and len(node.ops) == 1 and type(node.ops[0]) in SWAP:
            boundaries.append(("boundary", i))
    return constants + boundaries


def _plant(source: str, kind: str, index: int) -> dict:
    tree = ast.parse(source)
    node = list(ast.walk(tree))[index]
    before = ast.unparse(node)
    if kind == "boundary":
        node.ops = [SWAP[type(node.ops[0])]()]
    else:
        value = node.value.value
        # a dropped fee, a window one day longer, a money limit one dollar higher
        node.value = ast.Constant(0 if kind == "fee" else value + 1 if value < 1000 else value + 100)
    return {"kind": kind, "line": node.lineno, "what": f"{before} -> {ast.unparse(node)}",
            "source": ast.unparse(tree)}  # fmt: skip


def mutants(source: str, limit: int = 10) -> list[dict]:
    spots = _spots(ast.parse(source))
    if len(spots) > limit:
        constants = [s for s in spots if s[0] != "boundary"][:limit]
        rest = [s for s in spots if s[0] == "boundary"]
        room = limit - len(constants)
        spots = constants + [rest[i * len(rest) // room] for i in range(room)]
    return [_plant(source, kind, index) for kind, index in spots]


async def record(source: str, folder: Path, limit: int = 10, run=run_apart) -> dict:
    """Runs the version's checks on each planted bug; caught when a check fails that did not before."""
    checks = folder / "checks.json"
    planted = folder / "mutants"
    planted.mkdir(parents=True, exist_ok=True)
    (planted / "released.py").write_text(source, encoding="utf-8", newline="\n")
    base = await run(planted / "released.py", checks)
    known = {(f["check_id"], f["kind"]) for f in base["failures"]}
    results = []
    for n, mutant in enumerate(mutants(source, limit), 1):
        path = planted / f"m{n}.py"
        path.write_text(mutant["source"], encoding="utf-8", newline="\n")
        ran = await run(path, checks)
        by = sorted({f["check_id"] for f in ran["failures"] if (f["check_id"], f["kind"]) not in known})
        if ran["broken"]:
            by = [ran["broken"][:200]]
        results.append({"file": path.name, "kind": mutant["kind"], "line": mutant["line"],
                        "what": mutant["what"], "caught": bool(by), "by": by})  # fmt: skip
    summary = {
        "planted": len(results),
        "caught": sum(r["caught"] for r in results),
        "released_fails": sorted({c for c, _ in known}),
        "mutants": results,
    }
    (folder / "mutations.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")
    return summary
