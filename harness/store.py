import json
import sqlite3
import threading
import time
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS orders (
    order_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    product_id TEXT NOT NULL,
    client_name TEXT,
    request_text TEXT,
    world TEXT NOT NULL,
    virtual_now TEXT,
    model_gateway TEXT,
    state TEXT NOT NULL DEFAULT 'queued',
    stage TEXT,
    note TEXT,
    release TEXT,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS releases (
    product_id TEXT NOT NULL,
    version TEXT NOT NULL,
    order_id TEXT NOT NULL,
    run_id TEXT NOT NULL,
    commit_sha TEXT NOT NULL,
    repo_url TEXT NOT NULL,
    folder TEXT NOT NULL,
    world TEXT NOT NULL,
    released_at REAL NOT NULL,
    PRIMARY KEY (product_id, version)
);
CREATE TABLE IF NOT EXISTS deliveries (
    request_id TEXT NOT NULL,
    product_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    virtual_now TEXT,
    payload TEXT NOT NULL,
    status TEXT NOT NULL,
    served_by_version TEXT,
    summary TEXT,
    received_at REAL NOT NULL,
    answered_at REAL NOT NULL,
    PRIMARY KEY (product_id, request_id)
);
"""

_DELIVERY_COLUMNS = (
    "request_id",
    "product_id",
    "kind",
    "virtual_now",
    "payload",
    "status",
    "served_by_version",
    "summary",
    "received_at",
    "answered_at",
)
_JSON_COLUMNS = {"world", "model_gateway", "payload"}


class Store:
    def __init__(self, state_dir: Path):
        state_dir.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(state_dir / "harness.db", check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA journal_mode=WAL")
        self._rekey_deliveries()
        self._lock = threading.Lock()

    def _rekey_deliveries(self) -> None:
        """Older databases knew a delivery by its request_id alone, which every Sim Hours run uses again."""
        keys = [r["name"] for r in self._db.execute("PRAGMA table_info(deliveries)") if r["pk"]]
        old = keys == ["request_id"]
        if old:
            self._db.execute("ALTER TABLE deliveries RENAME TO deliveries_old")
        self._db.executescript(SCHEMA)
        if old:
            cols = ", ".join(_DELIVERY_COLUMNS)
            self._db.execute(f"INSERT INTO deliveries ({cols}) SELECT {cols} FROM deliveries_old")
            self._db.execute("DROP TABLE deliveries_old")

    def add_order(self, order: dict) -> tuple[dict, bool]:
        """Insert the order unless its id exists; returns (stored order, created)."""
        row = {**order, "created_at": time.time()}
        cols = ", ".join(row)
        marks = ", ".join(f":{k}" for k in row)
        with self._lock:
            cur = self._db.execute(f"INSERT OR IGNORE INTO orders ({cols}) VALUES ({marks})", _encode(row))
        return self.get_order(order["order_id"]), cur.rowcount == 1

    def forget_order(self, order_id: str) -> None:
        with self._lock:
            self._db.execute("DELETE FROM orders WHERE order_id = ?", (order_id,))

    def get_order(self, order_id: str) -> dict | None:
        row = self._db.execute("SELECT * FROM orders WHERE order_id = ?", (order_id,)).fetchone()
        return _decode(row)

    def unreleased_orders(self) -> list[dict]:
        rows = self._db.execute("SELECT * FROM orders WHERE state != 'live' ORDER BY created_at").fetchall()
        return [_decode(r) for r in rows]

    def product_of_run(self, run_id: str | None) -> str | None:
        row = self._db.execute(
            "SELECT product_id FROM orders WHERE run_id = ? AND kind = 'new_product'"
            " ORDER BY created_at DESC",
            (run_id,),
        ).fetchone()
        return row[0] if row else None

    def update_order(self, order_id: str, **fields) -> None:
        sets = ", ".join(f"{k} = :{k}" for k in fields)
        with self._lock:
            self._db.execute(
                f"UPDATE orders SET {sets} WHERE order_id = :order_id",
                _encode({**fields, "order_id": order_id}),
            )

    def add_release(self, release: dict) -> None:
        row = {**release, "released_at": time.time()}
        cols, marks = ", ".join(row), ", ".join(f":{k}" for k in row)
        with self._lock:
            self._db.execute(f"INSERT OR REPLACE INTO releases ({cols}) VALUES ({marks})", _encode(row))

    def releases(self, product_id: str | None = None) -> list[dict]:
        rows = self._db.execute(
            "SELECT * FROM releases WHERE ? IS NULL OR product_id = ? ORDER BY released_at",
            (product_id, product_id),
        ).fetchall()
        return [_decode(r) for r in rows]

    def add_delivery(self, delivery: dict) -> dict:
        """Store the first answer for a product's request_id; a repeat returns that first answer."""
        with self._lock:
            cols = ", ".join(_DELIVERY_COLUMNS)
            marks = ", ".join(f":{c}" for c in _DELIVERY_COLUMNS)
            self._db.execute(
                f"INSERT OR IGNORE INTO deliveries ({cols}) VALUES ({marks})",
                _encode(delivery),
            )
        return self.get_delivery(delivery["product_id"], delivery["request_id"])

    def finish_delivery(self, product_id: str, request_id: str, **fields) -> None:
        """A held delivery's final answer replaces the deferred one."""
        sets = ", ".join(f"{k} = :{k}" for k in fields)
        with self._lock:
            self._db.execute(
                f"UPDATE deliveries SET {sets} WHERE product_id = :product_id AND request_id = :request_id",
                _encode({**fields, "product_id": product_id, "request_id": request_id}),
            )

    def deliveries_with(self, product_id: str, status: str, summary: str) -> list[dict]:
        rows = self._db.execute(
            "SELECT * FROM deliveries WHERE product_id = ? AND status = ? AND summary = ? "
            "ORDER BY received_at",
            (product_id, status, summary),
        ).fetchall()
        return [_decode(r) for r in rows]

    def runs(self) -> dict[str, str]:
        """Each product's run, from the order that made it."""
        rows = self._db.execute("SELECT product_id, run_id FROM orders WHERE kind = 'new_product'").fetchall()
        return {r[0]: r[1] for r in rows}

    def deliveries(self) -> list[dict]:
        rows = self._db.execute("SELECT * FROM deliveries ORDER BY received_at").fetchall()
        return [_decode(r) for r in rows]

    def get_delivery(self, product_id: str, request_id: str) -> dict | None:
        row = self._db.execute(
            "SELECT * FROM deliveries WHERE product_id = ? AND request_id = ?", (product_id, request_id)
        ).fetchone()
        return _decode(row)


def _encode(row: dict) -> dict:
    return {k: json.dumps(v) if k in _JSON_COLUMNS and v is not None else v for k, v in row.items()}


def _decode(row) -> dict | None:
    if row is None:
        return None
    return {
        k: json.loads(row[k]) if k in _JSON_COLUMNS and row[k] is not None else row[k] for k in row.keys()
    }
