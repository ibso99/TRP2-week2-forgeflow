"""Read-only snapshot for local review. No network, service bodies or credentials."""

import argparse
import json
import re
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

# Only the fictional exercise sessions relevant to this evidence package.
RUNS = {
    "halden-2": "01a27a19-06d3-70e8-94be-f957ab27ac91",
    "halden-3": "01a27d8c-6a48-7027-8ff0-ebbbef64f27a",
    "pantry-1": "01a28a0f-f910-703d-b721-5576353c1f26",
    "pantry-2": "01a28a2d-9d68-723a-ad32-6189e6ccd0b3",
    "pantry-4": "01a28e6d-048e-75cf-87de-030f1e6437b0",
    "pantry-5": "01a28ea6-c8eb-726c-8614-17ff5ac2c3d5",
    "pantry-6": "01a28f6a-7519-749c-a25a-4db95c267241",
}
FIELDS = {
    "stage": "attempt status product stage harness model outcome elapsed_ms total_tokens cost_usd commit version order request_id issue source_commit",
    "gate_passed": "order checks version commit",
    "product_archive": "order version commit issue source_commit bot",
    "release": "product order version commit virtual_now mode operation proof",
    "order_validated": "", "order_ack": "elapsed_ms result ack_ms",
    "build_failed": "code", "discovery": "contacts questions answers pages_read",
    "conversation": "person question answer",
    "requirements": "enabled held_by_model disputed review explicit_mentions",
    "verification": "version commit examples checks synthetic outside",
    "model": "model tokens request_id", "model_usage": "stage model result total_tokens cost_usd elapsed_ms request_id",
    "delivery": "request_id served_by_version status elapsed_ms virtual_now",
    "redelivery": "request_id served_by_version status elapsed_ms virtual_now",
    "delivery_failure": "code attempt request_id version", "ticket_retry": "attempt code request_id version",
    "change_received": "topics version", "change_verified": "version approval_limit inclusive",
    "service": "role tool elapsed_ms code request_id attempt",
    "final": "version status request_id", "settlement": "cents request_id",
    "run_stopped": "", "ticket_enqueued": "version request_id status virtual_now elapsed_ms", "recovered": "stage",
}
SENSITIVE = re.compile(
    r"(?i)https?://|[^\s@]+@[^\s@]+\.|bearer\s+|(?:sk-|gh[pousr]_|github_pat_|xox[baprs]-)"
    r"[a-z0-9_-]{8,}|api[_ -]?key|(?:secret|password|token)\s*[:=]|BEGIN .*PRIVATE KEY"
)


def select(data, keys):
    result = {}
    for name in keys.split():
        if name not in data:
            continue
        value = data[name]
        result[name] = "[withheld]" if SENSITIVE.search(json.dumps(value)) else value
    return result


def collect(db, runs=RUNS):
    records = {}
    for label, run in runs.items():
        events = []
        for seq, at, kind, raw in db.execute(
            "SELECT seq,at,kind,value FROM evidence WHERE scope=? ORDER BY seq", (run,)
        ):
            if kind in FIELDS:
                data = select(json.loads(raw), FIELDS[kind])
                events.append(dict(seq=seq, at=at, kind=kind, data=data))
        if not events:
            continue
        qa, decisions = [], []
        for kind, raw in db.execute(
            "SELECT kind,value FROM state WHERE scope=? AND kind IN ('larkspur_questions','larkspur_mold') ORDER BY id",
            (run,),
        ):
            item = json.loads(raw)
            if kind == "larkspur_questions":
                qa.extend(select(q, "id role topic question answer status") for q in item)
            else:
                decisions.extend(select(d, "topic role status reason sources") for d in item["mold"]["decisions"])
        counts = dict(db.execute("SELECT kind,count(*) FROM state WHERE scope=? AND kind IN "
                                 "('pantry_queue','ticket_failed','box_case') GROUP BY kind", (run,)))
        records[label] = dict(run=run, events=events, questions=qa, decisions=decisions, counts=counts)
    return records


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path.home() / "Downloads" / "ForgeFlow-Run-Evidence.json")
    args = parser.parse_args()
    path = Path(".runtime/relay/state.sqlite3").resolve()
    if not path.is_file():
        raise SystemExit("Run from the ForgeFlow project containing .runtime/relay/state.sqlite3")
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        snapshot = {"at": datetime.now(timezone.utc).isoformat(), "runs": collect(db)}
    if not snapshot["runs"]:
        raise SystemExit("No matching run records on this machine.")
    if args.output.exists():
        raise SystemExit("Output exists. Choose another name with --output.")
    with args.output.open("x", encoding="utf-8") as out:
        args.output.chmod(0o600)
        json.dump(snapshot, out, ensure_ascii=False, indent=1)
    print("Runs:", ", ".join(snapshot["runs"]))
    print("Review before sharing. Includes fictional staff Q&A and run/request IDs:", args.output)


if __name__ == "__main__":
    main()
