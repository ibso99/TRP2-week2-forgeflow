"""Durable receipts and a separate, exportable record of non-secret evidence."""

import hashlib
import json
import sqlite3
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


_context = ContextVar("ticket_context", default=None)


@contextmanager
def trace(**fields):
    mark = _context.set({**(_context.get() or {}), **fields})
    try:
        yield
    finally:
        _context.reset(mark)


def key(*parts: str) -> str:
    return hashlib.sha256(json.dumps(parts, separators=(",", ":")).encode()).hexdigest()


class Journal:
    """Use only on the Relay event loop. Each update is a short transaction."""

    def __init__(self, root: Path):
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.root = root
        self.db = sqlite3.connect(root / "state.sqlite3", isolation_level=None)
        self.db.executescript("""
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS state (
                scope TEXT, kind TEXT, id TEXT, value TEXT, PRIMARY KEY(scope, kind, id)
            );
            CREATE TABLE IF NOT EXISTS evidence (
                seq INTEGER PRIMARY KEY, at TEXT, scope TEXT, kind TEXT, value TEXT
            );
        """)

    @contextmanager
    def transaction(self):
        """Bind a ticket and its event references together without awaiting I/O."""
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield
            self.db.commit()
        except BaseException:
            self.db.rollback()
            raise

    def get(self, scope: str, kind: str, item: str, default=None):
        row = self.db.execute("SELECT value FROM state WHERE scope=? AND kind=? AND id=?",
                              (scope, kind, item)).fetchone()
        return json.loads(row[0]) if row else default

    def put(self, scope: str, kind: str, item: str, value: Any) -> None:
        self.db.execute("INSERT OR REPLACE INTO state VALUES(?,?,?,?)",
                        (scope, kind, item, json.dumps(value)))

    def log(self, scope: str, kind: str, **values) -> None:
        values = {**(_context.get() or {}), **values}
        self.db.execute("INSERT INTO evidence(at,scope,kind,value) VALUES(?,?,?,?)",
                        (datetime.now(UTC).isoformat(), scope, kind, json.dumps(values)))

    def export(self, path: Path) -> int:
        count = 0
        with path.open("w", encoding="utf-8") as output:
            for seq, at, scope, kind, value in self.db.execute("SELECT * FROM evidence ORDER BY seq"):
                record = dict(seq=seq, at=at, scope=scope, kind=kind, data=json.loads(value))
                print(json.dumps(record, ensure_ascii=False), file=output)
                count += 1
        return count

    def close(self) -> None:
        self.db.close()
