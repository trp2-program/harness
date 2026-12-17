import json
import sys

from harness.keeper import keep_running


def test_the_harness_is_started_again_and_each_stop_is_recorded(tmp_path):
    rests = []
    stops = tmp_path / "stops.jsonl"

    code = keep_running(
        [sys.executable, "-c", "import sys; print('serving'); sys.exit(4)"],
        tmp_path / "harness.log", stops, rest_s=12, give_up_after=3, sleep=rests.append,
    )  # fmt: skip

    rows = [json.loads(line) for line in stops.read_text().splitlines()]
    assert code == 4
    assert [r["exit_code"] for r in rows] == [4, 4, 4]
    assert rests == [12, 12]
    log = (tmp_path / "harness.log").read_text()
    assert log.count("serving") == 3
    assert "harness stopped with exit code 4" in log
    assert "stopped 3 times" in log


def test_the_harness_output_also_reaches_the_container_log(tmp_path, capfd):
    keep_running(
        [sys.executable, "-c", "import sys; print('serving'); sys.exit(4)"],
        tmp_path / "harness.log", tmp_path / "stops.jsonl", give_up_after=1, sleep=lambda s: None, echo=True,
    )  # fmt: skip

    assert "serving" in capfd.readouterr().out
    assert "serving" in (tmp_path / "harness.log").read_text()


def test_in_the_sandbox_every_file_goes_under_its_working_folder(monkeypatch, tmp_path):
    from harness.settings import Settings

    monkeypatch.setenv("SIMHOURS_WORKDIR", str(tmp_path))
    monkeypatch.setenv("HARNESS_STATE_DIR", "/data/state")
    settings = Settings.from_env()

    assert settings.state_dir == tmp_path / "state"
    assert settings.workdir == tmp_path / "products"
