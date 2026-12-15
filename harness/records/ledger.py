"""One JSON line per stage run; every figure in RESULTS.md is rebuilt from these rows (D17)."""

import contextlib
import json
import time
from collections import Counter
from pathlib import Path


class Metered:
    """Passes calls to the model pool and keeps what each one reported."""

    def __init__(self, models):
        self._models = models
        self.calls: list = []

    async def complete(self, *args, **kwargs):
        out = await self._models.complete(*args, **kwargs)
        self.calls.append(out)
        return out


class StageRun:
    def __init__(self, models):
        self.models = Metered(models)
        self.commit: str | None = None


class Ledger:
    def __init__(self, path: Path):
        self.path = path

    @contextlib.contextmanager
    def stage(self, product: str, stage: str, run_id: str, models, harness: str = "own-loop"):
        run, started, outcome = StageRun(models), time.time(), "ok"
        try:
            yield run
        except BaseException as e:
            outcome = f"failed: {str(e)[:300] or type(e).__name__}"
            raise
        finally:
            calls = run.models.calls
            used = Counter(f"{c.provider}/{c.model}" for c in calls)
            row = {
                "product": product,
                "stage": stage,
                "run_id": run_id,
                "harness": harness,
                "model": ", ".join(m for m, _ in used.most_common()) or None,
                "calls": len(calls),
                "calls_by_model": dict(used),
                "input_tokens": sum(c.input_tokens for c in calls),
                "output_tokens": sum(c.output_tokens for c in calls),
                "cost_usd": round(sum(c.cost_usd for c in calls), 6),
                "started_at": round(started, 3),
                "seconds": round(time.time() - started, 1),
                "outcome": outcome,
                "commit": run.commit,
            }
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(row) + "\n")

    def rows(self) -> list[dict]:
        if not self.path.exists():
            return []
        return [json.loads(line) for line in self.path.read_text(encoding="utf-8").splitlines()]
