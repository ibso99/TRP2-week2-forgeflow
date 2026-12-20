"""Rebuild review-only mold extracts and join them to historical Pantry receipts."""

import argparse
import json
from decimal import Decimal

from forgeflow.larkspur.mold import compile_mold
from forgeflow.larkspur.pantry_policy import evidence
from verify_evidence import ROOT, check, read


def extract(release, stages, interviews, decisions):
    label = release["label"]
    questions = [{k: v for k, v in q.items() if k != "label"} for q in interviews if q["label"] == label]
    check(len({q["id"] for q in questions}) == len(questions), "duplicate question")
    draft = compile_mold(run=release["run"], order=release["order"], version=release["version"],
                         request="", people=[], pages=[], exchanges=questions, gaps=[], synthetic=False)
    expected = [{k: json.loads(v) if k == "sources" else v for k, v in row.items() if k != "label"}
                for row in decisions if row["label"] == label]
    actual = [{k: v for k, v in row.items() if k != "statement"} for row in draft["decisions"]]
    check(actual == expected, f"{label} draft differs from retained decisions")
    by_id = {q["id"]: q for q in questions}
    for name, entries in evidence(questions).items():
        for value, source in entries:
            by_id[source["source"]]["parsed"] = {name: value}
    rows = [s for s in stages if s["label"] == label]
    def only(stage):
        row, = [s for s in rows if s["stage"] == stage]
        return row

    req, verify, live = map(only, ("requirements", "verification", "release"))
    checked = json.loads(verify["detail"])
    check(int(req["seq"]) < int(verify["seq"]) < int(live["seq"]), "wrong release sequence")
    check(all(live[k] == release[k] for k in ("seq", "at_utc", "version", "commit")), "bad receipt")
    check(all(checked[k] == release[k] for k in ("commit", "version")), "different verified build")
    check(not any(s["stage"] == "product_archive" for s in rows), "review newly linked archive")
    calls = [s for s in rows if s["stage"] == "verify"]
    check(calls and all(int(s["seq"]) < int(req["seq"]) for s in calls), "bad review order")
    return {
        "scope": "Historical release and review-only reconstruction from retained interviews. "
                 "Original page text and original full draft are unavailable. Do not deploy.",
        "release": release,
        "archive": {"issue": None, "bot": None, "reason": "No product archive event in this export."},
        "review": {"model_calls": [{k: s[k] for k in ("seq", "model", "tokens", "cost_usd")} for s in calls],
                   "observed_usd": str(sum(Decimal(s["cost_usd"]) for s in calls)),
                   "requirements_seq": req["seq"], **json.loads(req["detail"])},
        "verification": {"seq": verify["seq"], **checked},
        "interview_replay": {"questions": questions, "defaults": draft["defaults"],
                             "decisions": draft["decisions"], "unresolved": draft["unresolved"]},
    }


def verify(write=False):
    stages = read("ledger/stages.csv")
    interviews, decisions = read("conversations/interviews.csv"), read("conversations/decisions.csv")
    runs = {r["label"]: r["run"] for r in read("ledger/runs.csv")}
    for release in read("ledger/releases.csv"):
        label = release["label"]
        if not label.startswith("pantry-"):
            continue
        check(runs[label] == release["run"], "run mismatch")
        trace = extract(release, stages, interviews, decisions)
        path = ROOT / "conversations" / (label + ".json")
        text = json.dumps(trace, ensure_ascii=False, indent=2) + "\n"
        if write:
            path.write_text(text, encoding="utf-8")
        check(path.read_text(encoding="utf-8") == text, "trace mismatch in " + path.name)
        print(label, release["run"], release["commit"], "seq", release["seq"],
              "| no recorded issue | unresolved", len(trace["interview_replay"]["unresolved"]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--write", action="store_true", help="regenerate review files from checked CSVs")
    verify(parser.parse_args().write)
