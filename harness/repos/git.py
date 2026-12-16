"""Runs git without the machine's own settings, so no personal name, key or login is ever used."""

import asyncio
import os
import subprocess
from pathlib import Path


class GitError(Exception):
    pass


def _environment(extra: dict[str, str] | None) -> dict[str, str]:
    clean = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "GH_", "GITHUB_", "SSH_"))}
    return clean | {
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_TERMINAL_PROMPT": "0",
        **(extra or {}),
    }


async def git(path: Path, *args: str, env: dict[str, str] | None = None, timeout_s: float = 60) -> str:
    def run():
        return subprocess.run(
            ["git", "-c", "core.autocrlf=false", "-C", str(path), *args],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            env=_environment(env),
            stdin=subprocess.DEVNULL,
            timeout=timeout_s,
        )

    try:
        done = await asyncio.to_thread(run)
    except subprocess.TimeoutExpired as e:
        raise GitError(f"git {args[0]} took longer than {timeout_s:.0f} s") from e
    if done.returncode:
        raise GitError(f"git {args[0]}: {done.stderr.strip()[:400]}")
    return done.stdout.strip()
