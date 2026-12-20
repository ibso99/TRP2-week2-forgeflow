"""Project reviewed exercise records into a fresh evidence directory. No network."""

import argparse
import csv
import json
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from phase17_evidence import FIELDS, RUNS, SENSITIVE, select


def csv_file(path, columns, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, columns.split(), lineterminator="\n")
        writer.writeheader()
        for row in rows:
            for field, value in row.items():
                if isinstance(value, (list, dict)):
                    value = json.dumps(value, ensure_ascii=False, sort_keys=True)
                if isinstance(value, str) and (SENSITIVE.search(value) or value.lstrip().startswith(("=", "+", "-", "@"))):
                    value = "[withheld]"
                row[field] = value
            writer.writerow(row)


def duration(first, last):
    delta = datetime.fromisoformat(last) - datetime.fromisoformat(first)
    return round(delta.total_seconds() * 1000)


def instrumented(detail):
    if isinstance(detail, str) and detail.startswith("{"):
        detail = json.loads(detail)
    return detail == "instrumented" or (isinstance(detail, dict) and detail.get("instrumented") is True)


def project(raw, dest, *, runs=RUNS):
    ledger, deliveries, releases, totals, qa, decisions, metrics = [], [], [], [], [], [], []
    coverage = []
    for label, run in raw["runs"].items():
        if run["run"] != runs[label]:
            raise ValueError("Unexpected run")
        product = "Halden Trail" if label.startswith("halden") else "Larkspur Pantry"
        rows = run["events"]
        releases_by_version = {e["data"]["version"]: e["data"]["commit"] for e in rows if e["kind"] == "release"}
        first = next(iter(releases_by_version.values()), "")
        current = start = ""
        questions = list(run["questions"])
        usages = {e["data"].get("request_id") for e in rows if e["kind"] == "model_usage"}
        for event in rows:
            seq, at, kind, d = (event[key] for key in ("seq", "at", "kind", "data"))
            rid = d.get("request_id", "")
            version = d.get("served_by_version", d.get("version", current))
            commit = releases_by_version.get(version, first)
            entry = dict(label=label, product=product, seq=seq, at_utc=at, harness="ForgeFlow",
                         request_id=rid, version=version, commit=commit, stage=kind, attempt=d.get("attempt", ""),
                         model="", tokens="", cost_usd="", elapsed_ms=d.get("elapsed_ms", ""),
                         outcome=d.get("status", d.get("code", "")), detail="")
            if kind == "order_validated":
                start = at
                entry.update(outcome="validated", version="", commit="")
            elif kind in ("release", "build_failed"):
                if kind == "release":
                    current = version
                    releases.append(dict(label=label, run=run["run"], seq=seq, at_utc=at,
                                         **select(d, "product order operation version commit proof virtual_now")))
                    entry.update(outcome=d.get("proof", "released"), detail=d["operation"])
                else:
                    entry.update(version="", commit="")
                if start:
                    entry["elapsed_ms"] = duration(start, at)
                start = ""
            elif kind in ("delivery", "redelivery", "delivery_failure"):
                if kind == "delivery_failure":
                    observed = d.get("version", "")
                    entry.update(version=observed, commit=releases_by_version.get(observed, ""),
                                 detail=d.get("attempt", ""))
                deliveries.append({key: entry[key] for key in
                                   "label seq at_utc request_id version outcome elapsed_ms commit".split()}
                                  | dict(kind=kind, virtual_now=d.get("virtual_now", "")))
            elif kind in ("model", "model_usage"):
                if kind == "model" and rid in usages:
                    continue
                entry.update(stage=d.get("stage", "intent"), model=d.get("model", "unknown"),
                             tokens=d.get("total_tokens", d.get("tokens", "")),
                             cost_usd=d.get("cost_usd", ""), outcome=d.get("result", "recorded"))
            elif kind == "conversation":
                questions.append(dict(id=str(seq), role=d["person"], question=d["question"],
                                      answer=d["answer"], status="recorded"))
                continue
            elif kind == "service":
                entry.update(stage=d["role"] + "_service", detail=d["tool"])
            elif kind in ("product_archive", "gate_passed"):
                # The gate checks the local revision. The archive has a different commit.
                data = select(d, FIELDS[kind])
                entry.update(outcome="recorded", detail=data, commit=data["commit"],
                             version=data["version"])
            elif kind in ("discovery", "requirements", "verification", "change_received",
                          "change_verified", "order_ack", "run_stopped", "recovered"):
                entry.update(outcome=d.get("result", "recorded"), detail=d)
                if kind == "verification" and d.get("commit"):
                    entry["commit"] = d["commit"]
            elif kind in ("ticket_retry", "ticket_enqueued", "final", "settlement"):
                entry.update(detail=select(d, "attempt cents"))
            elif kind == "stage":
                entry.update(**select(d, "stage harness model outcome commit cost_usd"))
                context = select(d, "order issue source_commit")
                detail = dict(instrumented=True, **context) if context else "instrumented"
                entry.update(tokens=d.get("total_tokens", ""), detail=detail)
            else:
                raise ValueError(f"Unsupported exported event at {label}/{seq}: {kind}")
            ledger.append(entry)
        for q in questions:
            qa.append(dict(label=label, **select(q, "id role topic question answer status")))
        for d in run["decisions"]:
            decisions.append(dict(label=label, **select(d, "role topic status reason sources")))
        items = [row for row in ledger if row["label"] == label]
        conversations = sum(e["kind"] == "conversation" for e in rows)
        coverage.append(dict(label=label, events=len(rows), ledger_rows=len(items),
                             conversation_events=conversations, saved_questions=len(run["questions"]),
                             decisions=len(run["decisions"])))
        calls = [row for row in items if row["model"] and not instrumented(row["detail"])]
        elapsed = [row["elapsed_ms"] for row in items if row["stage"] == "delivery" and row["elapsed_ms"] != ""]
        costs = [Decimal(str(row["cost_usd"])) for row in calls if row["cost_usd"] not in ("", None)]
        totals.append(dict(label=label, run=run["run"], snapshot_utc=raw["at"], model_rows=len(calls),
                           tokens=sum(row["tokens"] or 0 for row in calls) if calls else "",
                           priced_rows=len(costs), observed_usd=sum(costs) if costs else "",
                           timed_deliveries=len(elapsed), delivery_ms=sum(elapsed) if elapsed else "",
                           replays=sum(row["stage"] == "redelivery" for row in items),
                           failures=sum(row["stage"] == "delivery_failure" for row in items),
                           **select(run["counts"], "box_case ticket_failed pantry_queue")))
        for stage in sorted({row["stage"] for row in items}):
            sample = [row for row in items if row["stage"] == stage]
            times = [r["elapsed_ms"] for r in sample if r["elapsed_ms"] not in ("", None)]
            priced = [Decimal(str(r["cost_usd"])) for r in sample if r["cost_usd"] not in ("", None)]
            token_counts = [r["tokens"] for r in sample if r["tokens"] not in ("", None)]
            metrics.append(dict(label=label, stage=stage, rows=len(sample), timed=len(times),
                                tokens=sum(token_counts) if token_counts else "",
                                ms_sum=sum(times) if times else "", priced=len(priced),
                                usd_sum=sum(priced) if priced else ""))
    csv_file(dest/"ledger/coverage.csv", "label events ledger_rows conversation_events saved_questions decisions", coverage)
    csv_file(dest/"ledger/stages.csv", "label product seq at_utc stage harness model tokens cost_usd elapsed_ms outcome commit version request_id attempt detail", ledger)
    csv_file(dest/"ledger/runs.csv", "label run snapshot_utc model_rows tokens priced_rows observed_usd timed_deliveries delivery_ms replays failures box_case ticket_failed pantry_queue", totals)
    csv_file(dest/"ledger/totals.csv", "label stage rows timed ms_sum tokens priced usd_sum", metrics)
    csv_file(dest/"ledger/releases.csv", "label run seq at_utc product order operation version commit proof virtual_now", releases)
    csv_file(dest/"deliveries/requests.csv", "label seq at_utc kind request_id version outcome elapsed_ms commit virtual_now", deliveries)
    csv_file(dest/"conversations/interviews.csv", "label id role topic question answer status", qa)
    csv_file(dest/"conversations/decisions.csv", "label role topic status reason sources", decisions)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    project(json.loads(args.snapshot.read_text(encoding="utf-8")), args.destination)
