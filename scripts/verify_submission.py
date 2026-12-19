"""Recompute the Final 3 release and results tables from the published exercise data."""

import re
from collections import Counter
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from statistics import median

from verify_evidence import ROOT, check, main as verify_csv, read


def tables(text):
    return [[cell.strip() for cell in line.strip("|").split("|")]
            for line in text.splitlines() if line.startswith("| ") and not line.startswith("| Run |")]


def title(label):
    return label.replace("-", " ").title()


def releases_match(text, releases):
    actual = tables(text)
    check(len(actual) == len(releases), "release count mismatch")
    for row, release in zip(actual, releases, strict=True):
        at = datetime.fromisoformat(release["at_utc"])
        if release["label"].startswith("pantry-"):
            check(at >= datetime(2026, 12, 18, 6, tzinfo=UTC), "release predates Pantry opening")
        rounded = at + timedelta(microseconds=500000)
        check(rounded.year == 2026 and rounded.month == 12, "wrong register month")
        check(row[:4] == [title(release["label"]), release["version"],
                          rounded.strftime("Dec %d %H:%M:%S"), "`" + release["commit"] + "`"]
              and len(row) == 5 and row[4].endswith(", seq " + release["seq"]),
              "register mismatch at sequence " + release["seq"])


def outcomes(records, stages):
    """One run at a time. Do not infer a final state from a transport acknowledgment."""
    initial = [r for r in records if r["kind"] == "delivery"]
    tickets = {r["request_id"] for r in initial if not r["request_id"].startswith("packing-report-")}
    check(len({r["request_id"] for r in initial}) == len(initial), "duplicate delivery")
    linked, states, unlinked = set(), Counter(), 0
    for row in stages:
        if row["stage"] != "final":
            continue
        ref = row["request_id"]
        if ref:
            check(ref in tickets and ref not in linked, "unmatched or duplicate final")
            linked.add(ref)
        else:
            unlinked += 1
        states[row["outcome"]] += 1
    return (Counter(r["outcome"] for r in initial if r["request_id"] in tickets),
            states, len(initial) - len(tickets), unlinked)


def results_match(text, requests, stages):
    halden, reviews, traffic, summaries = [], [], [], []
    for label in sorted({r["label"] for r in requests}):
        records = [r for r in requests if r["label"] == label]
        events = [s for s in stages if s["label"] == label]
        initial = [r for r in records if r["kind"] == "delivery"]
        if not initial:
            continue
        times = [int(r["elapsed_ms"]) for r in initial]
        kinds = Counter(r["kind"] for r in records)
        receipts, states, reports, unlinked = outcomes(records, events)
        count = len(times)
        mean = Decimal(sum(times)) / count
        med = f"{median(times):,}".removesuffix(".0")
        name = title(label)
        if label.startswith("halden-"):
            check(not reports and states.total() == count, "incomplete Halden states")
            parts = [f"{states[k]} {description}" for k, description in
                     (("solved", "solved"), ("with_person", "with a person"),
                      ("waiting_on_customer", "waiting for customer")) if states[k]]
            halden.append([name, str(count), med, f"{mean:,.0f}", str(kinds["redelivery"]),
                           ", ".join(parts)])
            summaries.append(f"{label} | solved states {states['solved']} | unlinked finals {unlinked} "
                             "| routine closure rate unknown")
        else:
            check(not states and reports == 1, "review Pantry outcomes")
            check(all(r["outcome"] == "handled" for r in initial
                      if r["request_id"].startswith("packing-report-")), "report was not handled")
            calls = [s for s in events if s["stage"] == "verify"]
            cost = sum(Decimal(s["cost_usd"]) for s in calls)
            tokens = sum(int(s["tokens"]) for s in calls)
            ms = sum(int(s["elapsed_ms"]) for s in calls)
            build, = [s["elapsed_ms"] for s in events if s["stage"] == "release"]
            reviews.append([name, str(len(calls)), f"{tokens:,}", f"{cost:.9f}", f"{ms:,}",
                            f"{int(build):,}" if build else "Unknown after recovery"])
            traffic.append([name, str(count), str(receipts["handled"] + reports),
                            str(receipts["deferred"]), str(kinds["redelivery"]),
                            str(kinds["delivery_failure"]), med, f"{mean:,.2f}", f"{cost/count:.9f}"])
            summaries.append(f"{label} | ticket receipts {receipts.total()} | deferred {receipts['deferred']} "
                             f"| reports {reports} | resolutions unknown")
    expected = halden + reviews + traffic
    check(len(tables(text)) == len(expected), "results table size mismatch")
    for row, values in zip(tables(text), expected, strict=True):
        check(row == values, f"results mismatch for {values[0]} (expected {values})")
    return summaries


def audit():
    releases_match((ROOT / "RELEASES.md").read_text(encoding="utf-8"), read("ledger/releases.csv"))
    results = (ROOT / "RESULTS.md").read_text(encoding="utf-8")
    for line in results_match(results, read("deliveries/requests.csv"), read("ledger/stages.csv")):
        print(line)
    claims = (ROOT / "CLAIMS.md").read_text(encoding="utf-8")
    rows = [r for r in tables(claims) if r[0] != "Claim"]
    check(rows and all(len(r) == 3 and "](" in r[1] for r in rows), "uncited claim")
    for link in re.findall(r"\]\(([^)]+)\)", claims):
        file = (ROOT / link.split("#")[0]).resolve()
        check(file.is_relative_to(ROOT) and file.is_file(), f"missing claims reference {link}")
    print("Release references, results tables and claims file links verified.")
    print("Review narrative claims, policy coverage and source authenticity separately.")


if __name__ == "__main__":
    verify_csv()
    audit()
