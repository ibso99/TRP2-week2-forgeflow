"""Reconcile the discovery map with retained interviews and run each cited test once."""

import csv
import json
import re
import sys
import unittest
from collections import Counter, defaultdict
from pathlib import Path

from forgeflow.larkspur.pantry_policy import evidence
from forgeflow.larkspur.questions import QUESTIONS

ROOT = Path(__file__).resolve().parents[1]
LABELS = {"pantry-4", "pantry-5", "pantry-6"}


def check(condition, message):
    if not condition:
        raise ValueError(message)


def rows(name):
    with (ROOT / "conversations" / name).open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def replay_answers(interviews):
    # These are expectations for the retained exercises only, never live policy inputs.
    expected = {
        "approval": {"approval_limit": 30000, "approve_at_limit": True, "accounts": "accounts"},
        "schedule": {"days": {str(day): {"day": cutoff, "time": "18:00"}
                              for day, cutoff in ((2, 7), (4, 2), (6, 4))}, "supersedes_hours": 48},
        "remedy": {"missing": "refund", "spoiled": "credit"},
        "report": "previous_week", "signature": "The Larkspur Pantry team",
        "office": "office-orders", "duplicates": True, "allergens": True,
    }
    for label in sorted(LABELS):
        answers = [q for q in interviews if q["label"] == label]
        facts = evidence(answers)
        check(set(facts) == set(expected), f"unexpected facts for {label}")
        linked = []
        for name, entries in facts.items():
            for value, ref in entries:
                check(value == expected[name], f"unexpected {name} value for {label}")
                linked.append(ref["source"])
        check(sorted(linked) == sorted(q["id"] for q in answers), f"unparsed answer in {label}")
        print(f"{label} | {len(linked)} answered questions | {len(facts)} distinct facts")


def references():
    interviews = rows("interviews.csv")
    by_id = {(r["label"], r["id"]): r for r in interviews}
    check(len(interviews) == len(by_id), "duplicate interview ID within run")
    decisions = rows("decisions.csv")
    pantry = {(role, topic) for role, topics in QUESTIONS.items() for topic in topics}
    expected = {(label, *k) for k in pantry for label in LABELS}
    observed = {(r["label"], r["role"], r["topic"]) for r in decisions}
    check(observed == expected and len(observed) == len(decisions), "missing or duplicate topic")
    sources = defaultdict(set)
    linked = set()
    for row in decisions:
        label, role, topic = (row[k] for k in ("label", "role", "topic"))
        ids = json.loads(row["sources"])
        check(row["status"] == ("reported" if ids else "unknown"), "inconsistent source status")
        for ref in ids:
            q = by_id[label, ref]
            check(q["status"] == "answered" and q["answer"].strip()
                  and (q["role"], q["topic"]) == (role, topic), f"bad source {label}/{ref}")
            sources[role, topic].add(ref)
            linked.add((label, ref))
    check(linked == {key for key in by_id if key[0] in LABELS}, "unmapped Pantry interview")
    replay_answers(interviews)
    halden = {ref for label, ref in by_id if label == "halden-3"}
    mold = json.loads((ROOT / "src/forgeflow/halden/mold.json").read_text(encoding="utf-8"))
    rules = set(mold["rules"])
    extras = {"success", "retry", "reply", "test_mode", "idempotency", "settlement"}
    topics = pantry | {("halden", rule) for rule in rules | extras}
    cited, seen, tests, gaps = [], set(), set(), []
    for line in (ROOT / "verification/requirements.md").read_text(encoding="utf-8").splitlines():
        if not line.startswith("| ") or line.startswith("| Role |"):
            continue
        role, topic, ids, note, code, test = (s.strip() for s in line.strip("|").split("|"))
        key = role, topic
        check(key not in seen and note, f"duplicate or blank row {key}")
        seen.add(key)
        refs = [] if ids == "none" else ids.split()
        if role == "halden":
            cited.extend(refs)
        else:
            check(sorted(refs) == sorted(sources[key]), f"wrong question IDs for {key}")
        if code != "-":
            m = re.fullmatch(r"\[([a-z0-9_]+\.py)\]\(\.\./(src/forgeflow/[a-z]+|scripts)/\1\)", code)
            check(m and (ROOT / m[2] / m[1]).is_file(), f"bad code link for {key}")
        if test == "-":
            gaps.append(f"{role}/{topic}")
            continue
        m = re.fullmatch(r"\[(\w+\.test_\w+)\]\(\.\./tests/(test_\w+)\.py\)", test)
        check(m and code != "-" and (ROOT / "tests" / (m[2] + ".py")).is_file(), f"bad test for {key}")
        tests.add(f"{m[2]}.{m[1]}")
    check(seen == topics, f"topic mismatch {seen ^ topics}")
    check(sorted(cited) == sorted(halden), "missing or duplicated Halden exchange")
    counts = Counter(r["status"] for r in decisions)
    print(f"Halden | {len(rules)} rules | {len(halden)} exchanges")
    print(f"Pantry | {len(pantry)} topics | {len(decisions)} decisions | "
          f"{counts['reported']} reported | {counts['unknown']} unknown")
    print(f"{len(seen)} map rows | {len(seen)-len(gaps)} with a cited test | {len(gaps)} without")
    check(not gaps, "Missing test citation for " + ", ".join(gaps))
    print("Four partial checks cover evidence limits or safeguards. See verification/phase21.md.", flush=True)
    return sorted(tests)


if __name__ == "__main__":
    names = references()
    sys.path.insert(0, str(ROOT / "tests"))
    from rehearse_archive import verify_trace

    report = json.loads((ROOT / "verification/phase20-synthetic.json").read_text(encoding="utf-8"))
    verify_trace(report)
    gate, = (r for r in report["events"] if r["stage"] == "gate_passed")
    check("independent_payment_cases_twice" in json.loads(gate["detail"])["checks"],
          "synthetic trace is missing the independent check")
    print("Synthetic archive trace includes the Phase 20 payment check.", flush=True)
    suite = unittest.defaultTestLoader.loadTestsFromNames(names)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    check(result.wasSuccessful() and not result.skipped and not result.expectedFailures
          and result.testsRun == len(names), "cited checks failed or incomplete")
    print("Phase 21 passed. References and cited tests verified. Policy completeness requires review.")
