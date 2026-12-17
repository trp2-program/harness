"""Runs the harness and starts it again whenever it stops, recording why (python -m harness.keeper)."""

import json
import os
import signal
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path


def keep_running(
    command: list[str],
    log_path: Path,
    stops_path: Path,
    rest_s: float = 12,
    give_up_after: int = 5,
    window_s: float = 600,
    sleep=time.sleep,
    echo: bool = False,
) -> int:
    """Gives up when the harness stops give_up_after times inside window_s: that is a bug, not bad luck."""
    log_path.parent.mkdir(parents=True, exist_ok=True)
    recent: list[float] = []
    while True:
        started = time.time()
        with log_path.open("ab") as out:
            pipe = subprocess.PIPE if echo else out
            child = subprocess.Popen(command, stdout=pipe, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
            try:
                if echo:
                    _copy(child.stdout, out)
                code = child.wait()
            except KeyboardInterrupt:
                # the harness gets its own stop, so it can push its records before it ends
                child.terminate()
                if echo:
                    _copy(child.stdout, out)
                child.wait(60)
                _note(log_path, "keeper told to stop; harness stopped")
                return 0
        ended = time.time()
        row = {"at": _now(), "exit_code": code, "ran_s": round(ended - started, 1)}
        with stops_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row) + "\n")
        recent = [t for t in recent if ended - t < window_s] + [ended]
        if len(recent) >= give_up_after:
            _note(log_path, f"harness stopped with exit code {code}; stopped {len(recent)} times "
                            f"in {window_s / 60:.0f} min, so the keeper gives up")  # fmt: skip
            return code or 1
        # the relay refuses polls from a harness that comes back within seconds
        _note(
            log_path,
            f"harness stopped with exit code {code} after {row['ran_s']} s; starting again in {rest_s} s",
        )
        sleep(rest_s)


def _copy(stream, out) -> None:
    """The container's log is graded evidence in the sandbox, so every line goes there too."""
    for line in stream:
        out.write(line)
        out.flush()
        sys.stdout.buffer.write(line)
        sys.stdout.flush()


def _stop(*_) -> None:
    raise KeyboardInterrupt


def _note(log_path: Path, text: str) -> None:
    line = f"{datetime.now().strftime('%Y-%m-%d %H:%M:%S')} harness.keeper {text}\n"
    with log_path.open("a", encoding="utf-8") as f:
        f.write(line)
    print(line, end="", flush=True)


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


if __name__ == "__main__":
    from harness.settings import Settings

    state = Settings.from_env().state_dir
    echo = os.environ.get("HARNESS_ECHO") == "1"
    command = [sys.executable, "-m", "harness"]
    signal.signal(signal.SIGTERM, _stop)
    sys.exit(keep_running(command, state / "harness.log", state / "stops.jsonl", echo=echo))
