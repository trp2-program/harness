import json

import pytest

from harness.models.pool import Completion
from harness.records.ledger import Ledger


class OneModel:
    async def complete(self, role, messages, schema=None, max_tokens=1024):
        return Completion("{}", "gpt-oss", 100, 20, provider="groq", scope="groq#1", cost_usd=0.0)


async def test_a_stage_run_is_one_row_with_the_tokens_its_calls_reported(tmp_path):
    ledger = Ledger(tmp_path / "ledger.jsonl")

    with ledger.stage("p-1", "mold", run_id="r-1", models=OneModel()) as stage:
        await stage.models.complete("discover", [])
        await stage.models.complete("discover", [])

    [row] = [json.loads(line) for line in (tmp_path / "ledger.jsonl").read_text().splitlines()]
    assert (row["product"], row["stage"], row["run_id"], row["outcome"]) == ("p-1", "mold", "r-1", "ok")
    assert (row["model"], row["calls"], row["input_tokens"], row["output_tokens"]) == (
        "groq/gpt-oss",
        2,
        200,
        40,
    )


async def test_a_failed_stage_is_recorded_too(tmp_path):
    ledger = Ledger(tmp_path / "ledger.jsonl")

    with pytest.raises(RuntimeError):
        with ledger.stage("p-1", "discover", run_id="r-1", models=OneModel()):
            raise RuntimeError("world closed")

    assert ledger.rows()[0]["outcome"] == "failed: world closed"
