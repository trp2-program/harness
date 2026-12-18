"""Runs each released version as its own process and drains old ones after a switch (D10)."""

import asyncio
import contextlib
import hashlib
import json
import logging
import os
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

import httpx
import uvicorn
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from harness.build.gate import clean_env
from runtime.reader import Reader

log = logging.getLogger("harness.deploy")
RUNTIME = Path(__file__).parents[2] / "runtime"


def runtime_pin() -> str:
    """One hash over the runtime every product version must carry unchanged (D34)."""
    digest = hashlib.sha256()
    for path in sorted(RUNTIME.glob("*.py")):
        digest.update(path.name.encode() + path.read_bytes().replace(b"\r\n", b"\n"))
    return digest.hexdigest()[:16]


def vendor_runtime(folder: Path) -> None:
    target = folder / "runtime"
    target.mkdir(parents=True, exist_ok=True)
    for path in RUNTIME.glob("*.py"):
        (target / path.name).write_bytes(path.read_bytes().replace(b"\r\n", b"\n"))
    (target / "PIN").write_text(runtime_pin() + "\n", encoding="utf-8")


def pinned(folder: Path) -> bool:
    copy = folder / "runtime"
    files = sorted(p.name for p in copy.glob("*.py"))
    if files != sorted(p.name for p in RUNTIME.glob("*.py")):
        return False
    return all(
        (copy / name).read_bytes().replace(b"\r\n", b"\n")
        == (RUNTIME / name).read_bytes().replace(b"\r\n", b"\n")
        for name in files
    )


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@dataclass
class Running:
    product_id: str
    version: str
    folder: Path
    port: int
    process: subprocess.Popen
    started_at: float = field(default_factory=time.time)


class ModelDesk:
    """The one place running versions get a customer message read, so they never hold a key."""

    def __init__(self, models, log_path: Path):
        self.models = models
        self.log_path = log_path
        self.tokens: dict[str, str] = {}
        self.url = ""
        self._server: uvicorn.Server | None = None

        async def complete(messages, schema):
            out = await asyncio.wait_for(models.complete("read", messages, schema, max_tokens=1500), 45)
            self._log({"model": f"{out.provider}/{out.model}", "input_tokens": out.input_tokens,
                       "output_tokens": out.output_tokens, "cost_usd": out.cost_usd})  # fmt: skip
            return out.text

        self.complete = complete
        self.reader = Reader(complete)
        self.readers: dict[str, Reader] = {}

    async def start(self) -> None:
        if self._server:
            return

        async def read(request: Request):
            product = self.tokens.get(request.headers.get("authorization", "").removeprefix("Bearer "))
            if product is None:
                return JSONResponse({"error": "unknown version"}, status_code=403)
            text = (await request.json())["text"]
            reader = self.readers.get(request.headers["authorization"].removeprefix("Bearer "), self.reader)
            try:
                reading = await reader(text)
            except Exception as e:  # noqa: BLE001 - an unread message goes to a person
                log.warning("reading for %s failed: %s", product, e)
                reading = None
            return JSONResponse({"reading": reading.model_dump() if reading else None})

        app = Starlette(routes=[Route("/read", read, methods=["POST"])])
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        self.url = f"http://127.0.0.1:{sock.getsockname()[1]}/read"
        self._server = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
        asyncio.get_running_loop().create_task(self._server.serve(sockets=[sock]))
        for _ in range(100):
            if self._server.started:
                return
            await asyncio.sleep(0.05)

    def stop(self) -> None:
        if self._server:
            self._server.should_exit = True

    def _log(self, row: dict) -> None:
        with self.log_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"at": round(time.time(), 3), **row}) + "\n")


class Supervisor:
    def __init__(self, desk: ModelDesk, state_dir: Path, python: str = sys.executable):
        self.desk = desk
        self.state_dir = state_dir
        self.python = python
        self.running: dict[tuple[str, str], Running] = {}
        self._http = httpx.AsyncClient(timeout=115)
        self._record = state_dir / "products" / "running.json"

    async def clear_leftovers(self) -> None:
        """Stop versions an earlier harness started and never stopped, because it was killed."""
        for pid, seen in self._recorded().items():
            r = Running(seen["product_id"], seen["version"], Path(), seen["port"], None)  # type: ignore[arg-type]
            health = await self.healthy(r)
            # a reused pid or port belongs to someone else: only a version that answers as itself is ours
            if health and health.get("version") == seen["version"]:
                with contextlib.suppress(OSError):
                    os.kill(int(pid), signal.SIGTERM)
                    log.info("stopped %s %s, left running by an earlier harness", r.product_id, r.version)
        self._write_record({})

    def _recorded(self) -> dict:
        try:
            return json.loads(self._record.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _write_record(self, rows: dict) -> None:
        self._record.parent.mkdir(parents=True, exist_ok=True)
        self._record.write_text(json.dumps(rows, indent=1), encoding="utf-8")

    def _note_running(self) -> None:
        self._write_record({
            str(r.process.pid): {"product_id": r.product_id, "version": r.version, "port": r.port}
            for r in self.running.values()
        })  # fmt: skip

    async def start(self, product_id: str, version: str, folder: Path, world: dict) -> Running:
        """Start a version and wait until it answers its health check."""
        if not pinned(folder):
            raise RuntimeError(f"{product_id} {version}: its runtime differs from the pinned runtime")
        await self.desk.start()
        token = secrets.token_urlsafe(24)
        self.desk.tokens[token] = product_id
        if extra := _reading_of(folder):
            self.desk.readers[token] = Reader(self.desk.complete, extra)
        port = _free_port()
        env = clean_env(
            PORT=str(port), VERSION=version, PRODUCT_ID=product_id, MODULE="app/module.py",
            STATE_DB=str((self.state_dir / "products" / product_id / "runtime.db").resolve()),
            WORLD_URL=world["mcp_url"], WORLD_TOKEN=world["app_token"],
            READ_URL=self.desk.url, READ_TOKEN=token, PYTHONPATH=str(folder.resolve()),
            WORK_BUDGET_S="20",  # answer inside the relay's deadline; slow work finishes in the background
        )  # fmt: skip
        logs = (self.state_dir / "products" / product_id / f"{version}.log").resolve()
        logs.parent.mkdir(parents=True, exist_ok=True)
        process = subprocess.Popen(
            [self.python, "-m", "runtime"],
            cwd=folder,
            env=env,
            stdout=logs.open("ab"),
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
        )
        running = Running(product_id, version, folder, port, process)
        for _ in range(150):
            if process.poll() is not None:
                raise RuntimeError(f"{product_id} {version} exited at start; see {logs}")
            if await self.healthy(running):
                self.running[(product_id, version)] = running
                self._note_running()
                log.info("%s %s is up on port %d", product_id, version, port)
                return running
            await asyncio.sleep(0.2)
        process.kill()
        raise RuntimeError(f"{product_id} {version} never became healthy")

    async def healthy(self, running: Running) -> dict | None:
        try:
            r = await self._http.get(f"http://127.0.0.1:{running.port}/health", timeout=2)
            return r.json() if r.status_code == 200 else None
        except (httpx.HTTPError, ValueError):
            return None

    def handler(self, running: Running):
        async def deliver(event: dict) -> dict:
            r = await self._http.post(f"http://127.0.0.1:{running.port}/deliver", json=event)
            r.raise_for_status()
            return r.json()

        return deliver

    async def retire(self, running: Running, wait_s: float = 600) -> None:
        """Stop an old version once nothing it started is still running."""
        deadline = time.time() + wait_s
        await asyncio.sleep(2)
        while time.time() < deadline:
            health = await self.healthy(running)
            if not health or health.get("busy", 0) == 0:
                break
            await asyncio.sleep(1)
        self.stop(running)
        await asyncio.to_thread(running.process.wait, 10)

    def stop(self, running: Running) -> None:
        running.process.terminate()
        self.running.pop((running.product_id, running.version), None)
        self._note_running()
        log.info("%s %s stopped", running.product_id, running.version)

    def stop_all(self) -> None:
        for running in list(self.running.values()):
            self.stop(running)
        self.desk.stop()


def _reading_of(folder: Path) -> dict:
    """What the client's spec adds to the reading, saved with the release (D19)."""
    try:
        return json.loads((folder / "app" / "reading.json").read_text(encoding="utf-8")) or {}
    except (OSError, ValueError):
        return {}


def release_folder(state_dir: Path, product_id: str, version: str, repo_path: Path) -> Path:
    """A clean copy of what was committed, so later edits in the repo never reach a running version."""
    folder = state_dir / "releases" / product_id / version
    if folder.exists():
        shutil.rmtree(folder)
    shutil.copytree(repo_path, folder, ignore=shutil.ignore_patterns(".git", "conversations", "__pycache__"))
    return folder
