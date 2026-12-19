"""Check the published tables without a database, credentials or network."""

import argparse
import csv
import json
import re
from collections import Counter
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory

from phase17_evidence import RUNS

ROOT = Path(__file__).resolve().parents[1]


def read(name):
    with (ROOT / name).open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def check(ok, message):
    if not ok:
        raise ValueError(message)


def compare_snapshot(path):
    from build_evidence import project

    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        project(json.loads(path.read_text(encoding="utf-8")), root)
        files = sorted(root.rglob("*.csv"))
        for file in files:
            rel = file.relative_to(root)
            check(file.read_bytes() == (ROOT / rel).read_bytes(), f"snapshot mismatch in {rel}")
        print(f"Matched {len(files)} CSV files against the private snapshot.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", type=Path, help="Optional private collector JSON for a local comparison")
    args = parser.parse_args()
    if args.snapshot:
        compare_snapshot(args.snapshot)
    coverage = read("ledger/coverage.csv")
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
        tokens = [int(s["tokens"]) for s in group if s["tokens"]]
        check(str(sum(tokens) if tokens else "") == r["tokens"], "stage token mismatch")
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
    check(len(coverage) == len(RUNS) and {x["label"] for x in coverage} == set(RUNS), "missing run")
    for c in coverage:
        label = c["label"]
        ledger = {int(x["seq"]) for x in stages if x["label"] == label}
        interviews = [x for x in questions if x["label"] == label]
        conversations = {int(x["id"]) for x in interviews if x["id"].isdigit()}
        check(len(ledger) == int(c["ledger_rows"]) and len(conversations) == int(c["conversation_events"]),
              "event count mismatch")
        check(len(ledger | conversations) == int(c["events"]), "missing or repeated source event")
        check(len(interviews) - len(conversations) == int(c["saved_questions"]), "missing questions")
        check(sum(x["label"] == label for x in decisions) == int(c["decisions"]), "missing decisions")
    print("Exported events accounted for", sum(int(c["events"]) for c in coverage))
    print(f"{len(runs)} runs, {len(releases)} releases, {len(stages)} stage and event rows")
    print(dict(Counter(r["kind"] for r in requests)))
    print(f"{len(questions)} interview rows. Priced model calls total USD",
          sum(Decimal(r["observed_usd"]) for r in runs if r["observed_usd"]))
    # Compare receipt times only for the same ticket IDs across the two runs.
    paired = []
    for label in RUNS:
        rows = [r for r in requests if r["label"] == label]
        original = {r["request_id"]: r for r in rows if r["kind"] == "delivery"}
        check(len(original) == sum(r["kind"] == "delivery" for r in rows), "duplicate delivery")
        repeats = [r for r in rows if r["kind"] == "redelivery"]
        for r in repeats:
            prior = original[r["request_id"].removeprefix("again-")]
            check(all(prior[k] == r[k] for k in ("version", "outcome", "commit")),
                  "replay differs from first receipt")
        if label.startswith("halden-"):
            paired.append({k: int(r["elapsed_ms"]) for k, r in original.items() if r["elapsed_ms"]})
        if not original:
            continue
        times = [int(r["elapsed_ms"]) for r in original.values() if r["elapsed_ms"]]
        print(label, "median ms", median(times), "mean ms", round(sum(times) / len(times), 2))
        print(label, "replays matched", len(repeats), "initial receipts",
              dict(Counter(r["outcome"] for r in original.values())))
    before, after = paired
    differences = [before[k] - after[k] for k in before.keys() & after.keys()]
    print("Matched Halden IDs", len(differences), "faster on Halden 3", sum(v > 0 for v in differences),
          "median reduction in receipt time (ms)", median(differences))
    print("Internal checks passed. Coverage and source authenticity require separate review.")


if __name__ == "__main__":
    main()
