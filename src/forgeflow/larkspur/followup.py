"""Reconcile delayed Pantry events without inferring consent or settlement."""

import asyncio
import json

from ..sim.journal import key
from ..sim.publish import transient
from ..sim.retry import backoff
from .adapter import EVENTS, accept_event, drain
from .desk import matches
from .services import PantryServices, extract

MAX_TRIES = 4


def outstanding(db, run):
    """Look for indexed callbacks and approval requests with no decision yet."""
    pending = db.get(run, "pantry_inbox", "pending", {})
    seen = set()
    for stamp, event in pending.items():
        field = EVENTS[event["kind"]]
        ref = event["data"][field]
        if db.get(run, field, ref):
            seen.add((field, ref))
            yield stamp, None
    rows = db.db.execute("SELECT value FROM state WHERE scope=? AND kind='box_case'", (run,))
    for (raw,) in rows:
        case = json.loads(raw)
        if case["stage"] == "pay":
            stamp = key("pantry", run, case["id"], "payment")
            if "receipt" in db.get(run, "box_write", stamp, {}):
                yield stamp, case
        elif case["stage"] == "settling":
            ref = case.get("refund_id")
            if ref and ("refund_id", ref) not in seen:
                yield key("settlement", ref), case
        elif case["stage"] in {"waiting", "office_wait"}:
            ref = case.get("approval_id")
            if ref and ("approval_id", ref) not in seen:
                yield key("approval", ref), case


def due(db, run):
    for stamp, case in outstanding(db, run):
        tries = db.get(run, "followup_attempts", stamp, 0)
        if tries < MAX_TRIES:
            yield stamp, case, tries


async def reconcile(desk, case):
    if case is None:
        await drain(desk)
        return
    if case["stage"] == "pay":
        # Only a saved payment receipt reaches this branch. Desk reuses that receipt.
        await desk.advance(case, None)
        return
    if case["stage"] == "settling":
        # A balance alone cannot identify a settled refund. Only use an explicit receipt.
        source = desk.svc.source if isinstance(desk.svc, PantryServices) else desk.svc
        raw = await source.call("payments_get", order_id=case["order_id"])
        data = extract(raw, "payment")
        if not matches(data, order_id=case["order_id"]) or data.get("currency", "EUR") != "EUR":
            return
        rows = data.get("refunds")
        if not isinstance(rows, list):
            return
        records = [r for r in rows if matches(r, refund_id=case["refund_id"])]
        if len(records) == 1 and matches(records[0], order_id=case["order_id"],
                                         amount=case["amount"], status="settled"):
            await accept_event(desk, "refund.settled", records[0])
        return
    # An approval lookup can repair a missed callback. The normal event handler
    # independently confirms the decision and rechecks the claim before paying.
    ref = case["approval_id"]
    data = await desk.svc.call("teamchat_get_approval", approval_id=ref)
    if (matches(data, approval_id=ref, amount=case["amount"], subject=case["subject"])
            and data.get("decision") in ("approved", "rejected") and data.get("by")):
        await accept_event(desk, "approval.decided", data)


async def follow_up(harness, run):
    """A single bounded worker per active desk. Give foreground deliveries priority."""
    db = harness.db
    while harness.run == run and harness.world and not harness.gate(run).reason:
        work = min(due(db, run), key=lambda row: row[2], default=None)
        if work is None:
            return
        stamp, _, tries = work
        await asyncio.sleep(backoff(tries + 1))
        if (db.root / "STOP").exists() or harness.run != run or not harness.world:
            return
        try:
            async with harness.lock:
                current = next((row for row in due(db, run) if row[0] == stamp), None)
                if not current or harness.run != run or not harness.world:
                    continue
                _, case, tries = current
                db.put(run, "followup_attempts", stamp, tries + 1)
                async with asyncio.timeout(20), harness.services(harness.world, run, "app") as svc:
                    await reconcile(harness.adapter.desk(svc), case)
                pending = any(s == stamp for s, _ in outstanding(db, run))
                result = "remaining" if pending else "advanced"
                db.log(run, "followup", attempt=tries + 1, result=result)
        except Exception as exc:
            retry = transient(exc) and not harness.gate(run).reason
            db.log(run, "followup", attempt=tries + 1, result="retry" if retry else "held")
            if not retry:
                db.put(run, "followup_attempts", stamp, MAX_TRIES)
