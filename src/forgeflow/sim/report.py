"""Produce a local run timeline without service bodies or customer messages."""

import json
from collections import Counter
from decimal import Decimal
from pathlib import Path

from .journal import Journal, key

EVENTS = {"order_ack", "schedule_intent", "change_received", "change_verified", "record_shape", "ticket_retry", "ticket_enqueued",
          "run_stopped", "recovered", "followup", "world_setup", "release_retry", "release_cleanup", "release_unconfirmed", "model_usage",
          "intake", "delivery_failure", "release", "delivery", "redelivery", "approval", "settlement", "decision",
          "webhook", "write", "final", "service", "model", "build_failed", "ignored_event",
          "discovery_warning", "verification", "requirements", "discovery", "catalog", "compatibility", "world_shape", "order_validated", "order_rejected"}


def export_run(db: Journal, run: str | None = None) -> Path:
    if not run:
        last = db.db.execute(
            "SELECT scope FROM evidence WHERE kind='release' ORDER BY seq DESC LIMIT 1"
        ).fetchone()
        if not last:
            raise SystemExit("No release recorded yet. Supply --run-id for an interrupted build.")
        run = last[0]
    rows = db.db.execute(
        "SELECT seq, at, kind, value FROM evidence WHERE scope=? ORDER BY seq", (run,)
    )
    events = [dict(seq=seq, at=at, kind=kind, data=json.loads(value))
              for seq, at, kind, value in rows if kind in EVENTS]
    if not events:
        raise SystemExit("No evidence for this run.")
    folder = db.root / ("run-" + key(run)[:16])
    folder.mkdir(mode=0o700, exist_ok=True)
    with (folder / "timeline.jsonl").open("w", encoding="utf-8") as out:
        for event in events:
            print(json.dumps(event, ensure_ascii=False), file=out)
    cases = {}
    for tid, value in db.db.execute(
        "SELECT id,value FROM state WHERE scope=? AND kind='ticket' ORDER BY id", (run,)
    ):
        case = json.loads(value)
        decision = case.get("decision", {})
        cases[tid] = {
            "policy": case["version"], "action": decision.get("action", "review"),
            "proposed_cents": decision.get("amount_cents", 0),
            "clauses": decision.get("clauses", []),
            "approval_required": decision.get("approval_required"),
            "approved": case.get("approved"), "state": case.get("final", case["state"]),
            "reason": case.get("reason"),
        }
    for _, value in db.db.execute(
        "SELECT id,value FROM state WHERE scope=? AND kind='box_case' ORDER BY id", (run,)
    ):
        case = json.loads(value)
        cases[case["ticket_id"]] = {
            "policy": case["policy"]["version"], "action": case.get("action", "review"),
            "proposed_cents": case.get("amount", 0), "state": case["stage"],
            "reason": case.get("reason"), "remedy": case.get("remedy"),
        }
    counts = Counter(e["kind"] for e in events)
    writes = [e["data"] for e in events if e["kind"] == "write"]
    usage = [e["data"] for e in events if e["kind"] == "model_usage"]
    summary = {
        "openrouter": {
            "calls": len(usage),
            "reported_tokens": sum(row["total_tokens"] or 0 for row in usage),
            "reported_cost_usd": str(sum(Decimal(row["cost_usd"] or "0") for row in usage)),
            "unconfirmed_costs": sum(row["cost_usd"] is None for row in usage),
        },
        "run": run, "local_record_only": True,
        "releases": [e["data"] for e in events if e["kind"] == "release"],
        "discovery": [e["data"] for e in events if e["kind"] == "discovery"],
        "release_checks": [e["data"] for e in events if e["kind"] == "verification"],
        "requirements": [e["data"] for e in events if e["kind"] == "requirements"],
        "review_reasons": dict(Counter(c["reason"] for c in cases.values() if c["reason"])),
        "order_acks": [e["data"] for e in events if e["kind"] == "order_ack"],
        "record_shapes": {e["data"]["operation"]: e["data"]["fields"]
                          for e in events if e["kind"] == "record_shape"},
        "tickets": len(cases), "states": dict(Counter(c["state"] for c in cases.values())),
        "failures": [e["data"] for e in events if e["kind"] == "delivery_failure"],
        "world_setup": [e["data"] for e in events if e["kind"] == "world_setup"],
        "build_failures": [e["data"] for e in events if e["kind"] == "build_failed"],
        "discovery_warnings": [e["data"] for e in events if e["kind"] == "discovery_warning"],
        "schedule_intents": dict(Counter(e["data"]["reason"] for e in events
                                         if e["kind"] == "schedule_intent")),
        "retries": counts["ticket_retry"], "queued": counts["ticket_enqueued"],
        "changes": [e["data"] for e in events if e["kind"] in ("change_received", "change_verified")],
        "deliveries": counts["delivery"], "replays_with_new_ids": counts["redelivery"],
        "payment_receipts": dict(Counter(w["tool"] for w in writes
                                         if w["tool"].startswith("payments_"))),
        "settled_refund_cents": sum(e["data"]["cents"] for e in events if e["kind"] == "settlement"),
        "service_faults": dict(Counter(e["data"]["code"] for e in events
                                       if e["kind"] == "service" and e["data"]["code"] != "ok")),
        "cases": cases,
    }
    (folder / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    return folder
