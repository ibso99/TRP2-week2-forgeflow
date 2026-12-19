"""Keep order state, routing and first delivery results in one local database."""

import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path
from uuid import uuid4

from .models import Delivery, Kind, Receipt, Release, Status

SCHEMA = """
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS orders (
    id TEXT PRIMARY KEY, run TEXT NOT NULL, product TEXT NOT NULL,
    state TEXT NOT NULL, note TEXT NOT NULL, release TEXT, previous TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS one_pending ON orders(product)
    WHERE state NOT IN ('failed', 'live');
CREATE TABLE IF NOT EXISTS routes (
    product TEXT PRIMARY KEY, run TEXT NOT NULL, version TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS deliveries (
    product TEXT NOT NULL, request TEXT NOT NULL, kind TEXT NOT NULL,
    virtual_now TEXT NOT NULL, result TEXT NOT NULL, created TEXT DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY(product, request)
);
"""


class Store:
    """Use one server process per work directory."""

    def __init__(self, directory: Path) -> None:
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.path = directory / "factory.sqlite3"
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript(SCHEMA)
        with self.transaction() as db:
            pending = db.execute("SELECT * FROM orders WHERE state NOT IN ('live','failed')")
            for row in pending.fetchall():
                self._fail(db, row, "Interrupted. Check the world before retrying.")

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        with closing(sqlite3.connect(self.path, timeout=2)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("BEGIN IMMEDIATE")
            yield db

    def accept(
        self, order: str, run: str, kind: Kind, product: str | None
    ) -> tuple[Receipt, bool]:
        with self.transaction() as db:
            existing = db.execute("SELECT * FROM orders WHERE id=?", (order,)).fetchone()
            if existing:
                return Receipt(
                    accepted=True, product_id=existing["product"], message="Order accepted"
                ), False

            if kind == "new_product":
                product = uuid4().hex
            elif not db.execute(
                "SELECT 1 FROM routes WHERE product=? AND run=?", (product, run)
            ).fetchone():
                return Receipt(
                    accepted=False, product_id=product or "", message="Unknown product for run"
                ), False

            inserted = db.execute(
                "INSERT OR IGNORE INTO orders(id, run, product, state, note) "
                "VALUES(?,?,?,'queued','Order accepted')", (order, run, product)
            )
            if not inserted.rowcount:
                return Receipt(
                    accepted=False, product_id=product or "", message="Product already updating"
                ), False
            return Receipt(accepted=True, product_id=product or "", message="Order accepted"), True

    def status(self, order: str) -> Status:
        with closing(sqlite3.connect(self.path)) as db:
            query = "SELECT state, note, release FROM orders WHERE id=?"
            row = db.execute(query, (order,)).fetchone()
        if not row:
            return Status(state="failed", stage="lookup", note="Unknown order")
        state, note, release = row
        return Status(
            state=state, stage=state, note=note,
            release=Release.model_validate_json(release) if release else None,
        )

    def progress(self, order: str, state: str, note: str) -> None:
        with self.transaction() as db:
            db.execute("UPDATE orders SET state=?, note=? WHERE id=?", (state, note, order))

    def activate(self, order: str, release: Release) -> None:
        # Route before the callback, since the first delivery may arrive immediately.
        with self.transaction() as db:
            db.execute(
                "UPDATE orders SET previous=(SELECT version FROM routes WHERE product=?), "
                "state='deploying', note='Reporting diagnostic release', release=? WHERE id=?",
                (release.product_id, release.model_dump_json(), order),
            )
            db.execute(
                "INSERT OR REPLACE INTO routes SELECT product,run,? FROM orders WHERE id=?",
                (release.version, order),
            )

    @staticmethod
    def _fail(db: sqlite3.Connection, row: sqlite3.Row, note: str) -> None:
        if row["state"] == "deploying":
            if row["previous"]:
                db.execute("UPDATE routes SET version=? WHERE product=?",
                           (row["previous"], row["product"]))
            else:
                db.execute("DELETE FROM routes WHERE product=?", (row["product"],))
        db.execute("UPDATE orders SET state='failed', note=?, release=NULL WHERE id=?",
                   (note, row["id"]))

    def fail(self, order: str, note: str) -> None:
        with self.transaction() as db:
            row = db.execute("SELECT * FROM orders WHERE id=?", (order,)).fetchone()
            self._fail(db, row, note)

    def deliver(self, product: str, request: str, kind: str, virtual_now: str) -> Delivery:
        with self.transaction() as db:
            saved = db.execute(
                "SELECT result FROM deliveries WHERE product=? AND request=?", (product, request)
            ).fetchone()
            if saved:
                return Delivery.model_validate_json(saved[0])
            route = db.execute("SELECT version FROM routes WHERE product=?", (product,)).fetchone()
            result = Delivery(
                request_id=request,
                status="handled" if route else "rejected",
                served_by_version=route[0] if route else "unavailable",
                summary="Diagnostic only. No business action." if route else "No live route",
            )
            db.execute(
                "INSERT INTO deliveries(product,request,kind,virtual_now,result) VALUES(?,?,?,?,?)",
                (product, request, kind, virtual_now, result.model_dump_json()),
            )
            return result
