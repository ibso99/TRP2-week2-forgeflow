"""Check the published tables without a database, credentials or network."""

import csv
import json
import re
from collections import Counter
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from phase17_evidence import RUNS

ROOT = Path(__file__).resolve().parents[1]


def read(name):
    with (ROOT / name).open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def check(ok, message):
    if not ok:
        raise ValueError(message)


def main():
    stages = read("ledger/stages.csv")
    runs = read("ledger/runs.csv")
    releases = read("ledger/releases.csv")
    requests = read("deliveries/requests.csv")
    totals = read("ledger/totals.csv")
    questions = read("conversations/interviews.csv")
    decisions = read("conversations/decisions.csv")
    index = {(r["label"], r["seq"]): r for r in stages}
    versions = {(r["label"], r["version"]): r["commit"] for r in releases}
    check(len(index) == len(stages), "duplicate event")
    check(len(versions) == len(releases), "duplicate version within a run")
    check({r["label"]: r["run"] for r in runs} == RUNS, "run identity mismatch")
    for r in stages:
        check(r["label"] in RUNS and datetime.fromisoformat(r["at_utc"]).utcoffset().total_seconds() == 0,
              "invalid run or timestamp")
        check(not r["elapsed_ms"] or int(r["elapsed_ms"]) >= 0, "invalid duration")
    for r in releases + requests:
        row = index[(r["label"], r["seq"])]
        for key in ("commit", "at_utc", "version"):
            check(row[key] == r[key], f"inconsistent {key} at {r['seq']}")
        if "run" in r:
            check(RUNS[r["label"]] == r["run"] and row["stage"] == "release" and
                  re.fullmatch("[0-9a-f]{40}", r["commit"]), "invalid release")
        else:
            check(r["kind"] == row["stage"] and all(row[k] == r[k] for k in
                  ("outcome", "request_id", "elapsed_ms")), "inconsistent request")
            if r["kind"] != "delivery_failure":
                check(r["request_id"] and versions[r["label"], r["version"]] == r["commit"],
                      "request lacks a matching release")
    check(len(requests) == sum(r["stage"] in ("delivery", "redelivery", "delivery_failure")
                               for r in stages), "missing delivery rows")
    check(len(releases) == sum(r["stage"] == "release" for r in stages), "missing release rows")
    check({(r["label"], r["stage"]) for r in stages} == {(r["label"], r["stage"]) for r in totals},
          "missing stage totals")
    for r in totals:
        group = [s for s in stages if (s["label"], s["stage"]) == (r["label"], r["stage"])]
        check(len(group) == int(r["rows"]), "stage count mismatch")
        for field, count, total in [("elapsed_ms", "timed", "ms_sum"), ("cost_usd", "priced", "usd_sum")]:
            values = [Decimal(s[field]) for s in group if s[field]]
            check(len(values) == int(r[count]) and (sum(values) == Decimal(r[total]) if values else not r[total]),
                  f"bad {field} total")
    for r in runs:
        group = [s for s in stages if s["label"] == r["label"]]
        calls = [s for s in group if s["model"] and s["detail"] != "instrumented"]
        paid = [Decimal(s["cost_usd"]) for s in calls if s["cost_usd"]]
        timed = [int(s["elapsed_ms"]) for s in group if s["stage"] == "delivery" and s["elapsed_ms"]]
        check(len(calls) == int(r["model_rows"]) and sum(int(s["tokens"] or 0) for s in calls)
              == int(r["tokens"] or 0), "model total mismatch")
        check(len(paid) == int(r["priced_rows"]) and
              (sum(paid) == Decimal(r["observed_usd"]) if paid else not r["observed_usd"]), "cost mismatch")
        check(len(timed) == int(r["timed_deliveries"]) and sum(timed) == int(r["delivery_ms"] or 0),
              "timing mismatch")
        for kind, col in [("delivery_failure", "failures"), ("redelivery", "replays")]:
            check(sum(s["stage"] == kind for s in group) == int(r[col]), "delivery count mismatch")
    ids = {(q["label"], q["id"]) for q in questions}
    check(len(ids) == len(questions), "duplicate question ID")
    for d in decisions:
        check(all((d["label"], i) in ids for i in json.loads(d["sources"])), "missing question")
    print(f"{len(runs)} runs, {len(releases)} releases, {len(stages)} stage and event rows")
    print(dict(Counter(r["kind"] for r in requests)))
    print(f"{len(questions)} interview rows. Priced model calls total USD",
          sum(Decimal(r["observed_usd"]) for r in runs if r["observed_usd"]))
    print("Internal checks passed. Coverage and source authenticity require separate review.")


if __name__ == "__main__":
    main()
