import inspect
import json

from harness.verify.mutation import mutants, record
from tests.fixtures import halden_v1
from tests.fixtures.halden_checks import check_set

SOURCE = inspect.getsource(halden_v1)


def test_each_planted_bug_changes_one_limit_window_or_fee_and_still_runs():
    planted = mutants(SOURCE, limit=10)

    assert 5 <= len(planted) <= 10
    assert len({p["source"] for p in planted}) == len(planted)
    assert {"fee", "boundary"} <= {p["kind"] for p in planted}
    assert any("LABEL_FEE" in p["what"] and p["what"].endswith("0") for p in planted)
    for p in planted:
        assert p["source"] != SOURCE
        compile(p["source"], "mutant.py", "exec")


async def test_the_record_says_which_planted_bugs_the_checks_caught(tmp_path):
    (tmp_path / "checks.json").write_text(check_set().model_dump_json(), encoding="utf-8")

    summary = await record(SOURCE, tmp_path, limit=6)

    saved = json.loads((tmp_path / "mutations.json").read_text(encoding="utf-8"))
    assert saved == summary
    assert summary["planted"] == len(summary["mutants"]) == 6
    fee = next(m for m in summary["mutants"] if "LABEL_FEE" in m["what"])
    assert fee["caught"] and "day30" in fee["by"]
    assert summary["caught"] == sum(m["caught"] for m in summary["mutants"])
