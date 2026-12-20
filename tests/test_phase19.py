"""Check export fidelity and reject inconsistent synthetic provenance."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import rehearse_archive as demo
from build_evidence import project
from verify_evidence import check_archives


class ArchiveEvidence(unittest.TestCase):
    def setUp(self):
        self.report = json.loads(demo.REPORT.read_text(encoding="utf-8"))
        self.rows = self.report["events"]
        self.release = self.report["release"]

    def revise(self, index, **fields):
        row = self.rows[index]
        row["detail"] = json.dumps(dict(json.loads(row["detail"]), **fields))

    def test_example(self):
        demo.verify_trace(self.report)

    def test_gate_must_precede_archive(self):
        self.rows[3]["seq"] = "26"
        with self.assertRaisesRegex(ValueError, "preceding gate"):
            check_archives(self.rows, [self.release])

    def test_wrong_source(self):
        self.revise(5, source_commit="b" * 40)
        with self.assertRaisesRegex(ValueError, "preceding gate"):
            check_archives(self.rows, [self.release])

    def test_wrong_issue(self):
        self.revise(6, issue=2)
        with self.assertRaisesRegex(ValueError, "archive stage"):
            demo.verify_trace(self.report)

    def test_wrong_bot(self):
        self.revise(5, bot="someone-else")
        with self.assertRaisesRegex(ValueError, "identity"):
            demo.verify_trace(self.report)

    def test_wrong_release(self):
        for field, value in (("commit", "e"*40), ("version", "2.0.0"), ("order", "other"), ("seq", "21")):
            with self.subTest(field=field), self.assertRaises(ValueError):
                check_archives(self.rows, [dict(self.release, **{field: value})])

    def test_missing_archive(self):
        with self.assertRaisesRegex(ValueError, "lacks receipt"):
            check_archives([r for r in self.rows if r["stage"] != "product_archive"], [self.release])

    def project_events(self, events):
        at = self.release["at_utc"]
        rows = [dict(seq=i, at=at, kind=kind, data=data) for i, (kind, data) in enumerate(events, 1)]
        run = dict(run=demo.RUN, events=rows, questions=[], decisions=[], counts={})
        dest = Path(self.enterContext(TemporaryDirectory()))
        project(dict(at=at, runs={demo.LABEL: run}), dest, runs={demo.LABEL: demo.RUN})
        return dest / "ledger"

    def test_archive_without_publication_and_legacy_gate(self):
        gate = json.loads(self.rows[3]["detail"])
        del gate["order"]
        archive = json.loads(self.rows[5]["detail"])
        stage = dict(archive, stage="archive", outcome="ok", total_tokens=2, model=["fixture"], cost_usd="1")
        ledger = self.project_events([
            ("gate_passed", gate),
            ("product_archive", dict(archive, repository="private-location", token="private-value")),
            ("stage", stage),
        ])
        records = demo.read(ledger / "stages.csv")
        self.assertEqual(len(records), 3)
        self.assertEqual(json.loads(records[1]["detail"]), archive)
        self.assertEqual(check_archives(records, []), 1)
        self.assertEqual(demo.read(ledger / "releases.csv"), [])
        totals, = demo.read(ledger / "runs.csv")
        self.assertEqual((totals["model_rows"], totals["priced_rows"]), ("0", "0"))

    def test_failures_use_explicit_release_only(self):
        first = dict(self.release, version="1.0.0", commit="a"*40)
        second = dict(first, version="1.1.0", commit="b"*40)
        ledger = self.project_events([
            ("release", first), ("release", second),
            ("delivery_failure", dict(request_id="A", code="timeout", version="1.0.0")),
            ("delivery_failure", dict(code="unavailable")),
        ])
        rows = demo.read(ledger.parent / "deliveries/requests.csv")
        self.assertEqual([(r["version"], r["commit"]) for r in rows], [("1.0.0", "a"*40), ("", "")])

    def test_unrecognized_event(self):
        with self.assertRaisesRegex(ValueError, "Unsupported exported event"):
            self.project_events([("unexpected", {})])
