"""One SQLite database per local shift. No payment or messaging network calls."""

import hashlib
import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from .models import Approval, Change, Decision, Open, Outcome, Ticket, Version
from .policy import decide

SCHEMA = """
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS policy (id INTEGER PRIMARY KEY CHECK (id=1), effective TEXT);
CREATE TABLE IF NOT EXISTS receipts (request TEXT PRIMARY KEY, result TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS tickets (ticket TEXT PRIMARY KEY, result TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS waiting (
    ticket TEXT PRIMARY KEY, opened TEXT NOT NULL, fingerprint TEXT
);
CREATE TABLE IF NOT EXISTS approvals (
    id TEXT PRIMARY KEY, ticket TEXT UNIQUE, decided TEXT, channel TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS events (id TEXT PRIMARY KEY, approval TEXT, result TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS claims (
    order_id TEXT, line_id TEXT, ticket TEXT, PRIMARY KEY(order_id,line_id)
);
CREATE TABLE IF NOT EXISTS shipping (order_id TEXT PRIMARY KEY, ticket TEXT);
CREATE TABLE IF NOT EXISTS effects (
    ticket TEXT PRIMARY KEY, action TEXT, cents INTEGER, version TEXT, approval TEXT
);
"""


def reply(decision: Decision, message: str = "") -> str:
    return (
        f"{message or decision.reason} ({', '.join(decision.clauses)})"
        "\nHalden Trail Support"
    )


def finish(db: sqlite3.Connection, decision: Decision, approval: str | None = None) -> Outcome:
    status = {
        "handoff": "with_person", "identify": "waiting_on_customer",
        "offer": "waiting_on_customer",
    }.get(decision.action, "solved")
    if decision.action in {"refund", "credit", "exchange", "replacement"}:
        if decision.approval_required and not approval:
            raise ValueError("Missing approval")
        db.execute("INSERT INTO effects VALUES(?,?,?,?,?)", (
            decision.ticket_id, decision.action, decision.amount_cents, decision.version, approval,
        ))
    return Outcome(status="handled", version=decision.version, decision=decision,
                   ticket_status=status, reply=reply(decision), approval_id=approval)


def reserve(db: sqlite3.Connection, ticket: Ticket, decision: Decision) -> bool:
    # Hold the line while approval is pending to avoid competing reimbursements.
    order = ticket.order_id
    for item in ticket.items:
        if db.execute("SELECT 1 FROM claims WHERE order_id=? AND line_id=?",
                      (order, item.line_id)).fetchone():
            return False
    db.executemany("INSERT INTO claims VALUES(?,?,?)", (
        (order, item.line_id, ticket.ticket_id) for item in ticket.items
    ))
    if decision.shipping_cents:
        db.execute("INSERT INTO shipping VALUES(?,?)", (order, ticket.ticket_id))
    return True


def fingerprint(ticket: Ticket) -> str:
    facts = ticket.model_dump_json(exclude={"choice", "message"})
    return hashlib.sha256(facts.encode()).hexdigest()


def open_ticket(db: sqlite3.Connection, event: Open, version: Version) -> Outcome:
    ticket = event.ticket
    cached = db.execute("SELECT result FROM tickets WHERE ticket=?", (ticket.ticket_id,)).fetchone()
    if event.kind == "ticket.updated":
        waiting = db.execute(
            "SELECT opened,fingerprint FROM waiting WHERE ticket=?", (ticket.ticket_id,)
        ).fetchone()
        if not waiting or not cached:
            return Outcome(status="rejected", version=version, note="No outstanding question")
        version = Outcome.model_validate_json(cached[0]).version
        if ticket.opened_at != datetime.fromisoformat(waiting[0]):
            return Outcome(status="rejected", version=version, note="Opening time changed")
        if waiting[1] and (
            waiting[1] != fingerprint(ticket) or ticket.choice not in {"credit", "exchange"}
        ):
            return Outcome(status="rejected", version=version, note="Check the original offer")
        db.execute("DELETE FROM waiting WHERE ticket=?", (ticket.ticket_id,))
    elif cached:
        return Outcome.model_validate_json(cached[0])
    original = ticket
    if db.execute("SELECT 1 FROM shipping WHERE order_id=?", (ticket.order_id,)).fetchone():
        ticket = ticket.model_copy(update={"shipping_refunded": True})
    decision = decide(ticket, version)
    if decision.action in {"refund", "credit", "exchange", "replacement"}:
        if not reserve(db, ticket, decision):
            decision = Decision(
                ticket_id=ticket.ticket_id, version=version, clauses=("R6",),
                action="handoff", reason="We need to check an earlier return for this order.",
            )

    if decision.approval_required:
        approval = uuid4().hex
        db.execute("INSERT INTO approvals VALUES(?,?,NULL,?)",
                   (approval, ticket.ticket_id, "#refund-approvals"))
        outcome = Outcome(
            status="deferred", version=version, ticket_status="pending_approval",
            decision=decision, approval_id=approval, note="Awaiting #refund-approvals",
        )
    else:
        outcome = finish(db, decision)
    if decision.action in {"offer", "identify"}:
        digest = fingerprint(original) if decision.action == "offer" else None
        db.execute("INSERT INTO waiting VALUES(?,?,?)",
                   (ticket.ticket_id, ticket.opened_at.isoformat(), digest))
    db.execute("INSERT OR REPLACE INTO tickets VALUES(?,?)",
               (ticket.ticket_id, outcome.model_dump_json()))
    return outcome


def resolve(db: sqlite3.Connection, event: Approval, version: Version) -> Outcome:
    saved = db.execute("SELECT approval,result FROM events WHERE id=?", (event.event_id,)).fetchone()
    if saved:
        if saved[0] != event.approval_id:
            return Outcome(status="rejected", version=version, note="Conflicting approval ID")
        return Outcome.model_validate_json(saved[1])

    row = db.execute(
        "SELECT a.ticket,a.decided,t.result FROM approvals a JOIN tickets t ON t.ticket=a.ticket "
        "WHERE a.id=?", (event.approval_id,),
    ).fetchone()
    if not row:
        return Outcome(status="rejected", version=version, note="Unknown approval")
    ticket, decided, serialized = row
    outcome = Outcome.model_validate_json(serialized)
    decision = outcome.decision
    if decision is None:
        raise ValueError("Approval has no decision")
    if not decided:
        db.execute("UPDATE approvals SET decided=? WHERE id=?", (event.event_id, event.approval_id))
        if event.approved:
            outcome = finish(db, decision, event.approval_id)
        else:
            db.execute("DELETE FROM claims WHERE ticket=?", (ticket,))
            db.execute("DELETE FROM shipping WHERE ticket=?", (ticket,))
            outcome = Outcome(
                status="handled", version=decision.version, ticket_status="with_person",
                decision=decision, approval_id=event.approval_id, note="Approval denied",
                reply=reply(decision, "A team member will review your request."),
            )
        db.execute("UPDATE tickets SET result=? WHERE ticket=?", (outcome.model_dump_json(), ticket))
    db.execute("INSERT INTO events VALUES(?,?,?)",
               (event.event_id, event.approval_id, outcome.model_dump_json()))
    return outcome


class Desk:
    def __init__(self, path: Path) -> None:
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(path)) as db:
            db.executescript(SCHEMA)

    def handle(self, event: Open | Approval | Change) -> Outcome:
        """Authenticate outside this method. Only trusted approval events belong here."""
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            old = db.execute("SELECT result FROM receipts WHERE request=?",
                             (event.request_id,)).fetchone()
            if old:
                return Outcome.model_validate_json(old[0])
            row = db.execute("SELECT effective FROM policy WHERE id=1").fetchone()
            changed = datetime.fromisoformat(row[0]) if row else None
            version = "v2" if changed and event.virtual_now >= changed else "v1"
            if isinstance(event, Change):
                if not changed:
                    db.execute("INSERT INTO policy VALUES(1,?)",
                               (event.virtual_now.astimezone(UTC).isoformat(),))
                result = Outcome(status="handled", version="v2", note="Holiday policy active")
            elif isinstance(event, Approval):
                result = resolve(db, event, version)
            elif event.ticket.opened_at > event.virtual_now:
                result = Outcome(status="rejected", version=version, note="Ticket opens in future")
            else:
                if changed and event.ticket.opened_at < changed:
                    version = "v1"
                result = open_ticket(db, event, version)
            db.execute("INSERT INTO receipts VALUES(?,?)",
                       (event.request_id, result.model_dump_json()))
            return result

    def effects(self) -> list[dict]:
        with closing(sqlite3.connect(self.path)) as db:
            db.row_factory = sqlite3.Row
            return [dict(row) for row in db.execute("SELECT * FROM effects ORDER BY rowid")]
