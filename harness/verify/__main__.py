"""Runs checks against a module in this process: python -m harness.verify <module.py> <checks.json>."""

import asyncio
import importlib.util
import json
import sys
from pathlib import Path

from harness.verify.checks import CheckSet, outcome, run_checks


def load(path: Path):
    spec = importlib.util.spec_from_file_location("product_module", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


async def main(module_path: str, checks_path: str) -> dict:
    checks = CheckSet.model_validate_json(Path(checks_path).read_text(encoding="utf-8"))
    try:
        module = load(Path(module_path))
    except Exception as e:  # noqa: BLE001
        return {"broken": f"{type(e).__name__}: {e}", "failures": [], "did": {}}
    failures = await run_checks(module, checks)
    did = {}
    for check in checks.checks:
        if any(f.check_id == check.id for f in failures):
            try:
                seen = await outcome(module, checks, check)
                did[check.id] = {k: [c.model_dump() for c in seen[k]] for k in ("first", "after")}
            except Exception:  # noqa: BLE001 - already reported as a crash
                continue
    return {"broken": None, "failures": [f.model_dump() for f in failures], "did": did}


if __name__ == "__main__":
    print(json.dumps(asyncio.run(main(sys.argv[1], sys.argv[2]))))
