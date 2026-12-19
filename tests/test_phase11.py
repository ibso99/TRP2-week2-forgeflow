import asyncio
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from forgeflow.larkspur import audit, build_demo, examiner
from forgeflow.larkspur.generate import generate
from forgeflow.larkspur.mold import fingerprint
from forgeflow.larkspur.workflow_demo import NOW, Kitchen
from forgeflow.sim.gateway import Fault
from forgeflow.sim.journal import Journal


class AuditTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = TemporaryDirectory(prefix="audit test ")
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.db = Journal(Path(cls.tmp.name))
        cls.addClassCleanup(cls.db.close)

        async def prepare():
            parent = None
            for order, (version, _, answer) in audit.VERSIONS.items():
                interview = build_demo.Interview(cls.db, answer)
                await build_demo.snapshot(cls.db, order, version, interview)
                product = await generate(cls.db, audit.RUN, order, parent=parent)
                parent = product.commit
            return product

        cls.latest = asyncio.run(prepare())

    def setUp(self):
        self.record = self.db.get(audit.RUN, "larkspur_mold", "second")
        self.files = audit.read_files(self.latest.repo, self.latest.commit)

    def modify(self, name, text):
        self.files[name] = text
        manifest = json.loads(self.files["manifest.json"])
        manifest["content_digests"][name] = fingerprint(text)
        self.files["manifest.json"] = json.dumps(manifest)

    def check(self):
        return audit.check_files("second", self.record, self.files)

    async def test_inspect_without_compiler(self):
        saved = examiner.SavedRun(self.db.root)
        self.addCleanup(saved.db.close)
        with patch("forgeflow.larkspur.compiler.interpret", side_effect=AssertionError), \
                patch("forgeflow.larkspur.generate.render", side_effect=AssertionError):
            report = await examiner.examine(saved)
        self.assertEqual(report["status"], "passed")
        self.assertEqual(report["changed_claims"], 12)
        self.assertEqual(report["commits"][-1], self.latest.commit)
        self.assertFalse(report["allow_release"])

    def test_policy_changed_and_rehashed(self):
        self.modify("policy.json", self.files["policy.json"].replace("1000", "1001"))
        with self.assertRaisesRegex(Fault, "wrong_policy"):
            self.check()

    def test_generated_expectations_cannot_grade_themselves(self):
        self.modify("boundaries.json", "[]")
        with self.assertRaisesRegex(Fault, "wrong_boundaries"):
            self.check()

    def test_cannot_append_code(self):
        self.modify("pantry.py", self.files["pantry.py"] + "\nraise AssertionError()\n")
        with self.assertRaisesRegex(Fault, "unexpected_module"):
            self.check()

    def test_mismatched_module(self):
        self.modify("pantry.py", self.files["pantry.py"].replace("1000", "1001"))
        with self.assertRaisesRegex(Fault, "unexpected_module"):
            self.check()

    def test_changed_source_id(self):
        data = json.loads(self.files["sources.json"])
        data["evidence"]["accounts"][0]["source"] = "Q99"
        self.modify("sources.json", json.dumps(data))
        with self.assertRaisesRegex(Fault, "source_disagreement"):
            self.check()

    def test_missing_topics(self):
        data = json.loads(self.files["sources.json"])
        data["outside_compiler"].clear()
        self.modify("sources.json", json.dumps(data))
        with self.assertRaisesRegex(Fault, "missing_review_topics"):
            self.check()

    def test_premature_release(self):
        data = json.loads(self.files["manifest.json"])
        data["allow_release"] = True
        self.files["manifest.json"] = json.dumps(data)
        with self.assertRaisesRegex(Fault, "wrong_manifest"):
            self.check()

    def test_interview_edited(self):
        self.record["exchanges"][0]["answer"] = "changed"
        with self.assertRaisesRegex(Fault, "altered_interview"):
            self.check()

    def test_wrong_commit(self):
        with self.assertRaisesRegex(Fault, "invalid_commit"):
            audit.read_files(self.latest.repo, "HEAD")

    def test_missing_saved_run(self):
        with self.assertRaisesRegex(Fault, "run_build_demo_first"):
            examiner.SavedRun(self.db.root / "absent")
        self.assertFalse((self.db.root / "absent").exists())


class PendingTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Journal(Path(tmp.name))
        self.addCleanup(self.db.close)
        self.world = Kitchen()
        self.desk = self.world.desk(self.db)

    async def submit(self):
        payload = self.world.add("one", "Missing soup", delivered=True)
        return await self.desk.handle("ticket.created", payload, NOW)

    async def test_merged_after_request(self):
        await self.submit()
        ticket = self.world.tickets["one"]["ticket"]
        ticket["merged_into"] = "original"
        event = self.world.decide("approved")
        await asyncio.gather(*(self.desk.handle("approval.decided", event, NOW) for _ in range(4)))
        self.assertEqual(self.world.effects["payments_refund"], 0)
        self.assertEqual(self.world.effects["teamchat_post"], 1)
        self.assertEqual(len(ticket["replies"]), 1)

    async def test_customer_changed(self):
        await self.submit()
        self.world.tickets["one"]["ticket"]["customer"] = "new"
        event = self.world.decide("approved")
        self.assertEqual(await self.desk.handle("approval.decided", event, NOW), "held")
        self.assertEqual(self.world.effects["payments_refund"], 0)

    async def test_conflicting_text(self):
        data = self.world.add("one", "Missing soup", delivered=True)
        self.world.tickets["one"]["ticket"]["text"] = "Cancel"
        self.assertEqual(await self.desk.handle("ticket.created", data, NOW), "held")
        self.assertFalse(self.world.approvals)

    async def test_merged_before_settlement(self):
        await self.submit()
        await self.desk.handle("approval.decided", self.world.decide("approved"), NOW)
        ticket = self.world.tickets["one"]["ticket"]
        ticket["merged_into"] = "elsewhere"
        event = self.world.refunds["r0"]
        self.assertEqual(await self.desk.handle("refund.settled", event, NOW), "held")
        self.assertEqual(self.world.effects["payments_refund"], 1)
        self.assertEqual(len(ticket["replies"]), 2)

    async def test_closed_before_denial(self):
        await self.submit()
        ticket = self.world.tickets["one"]["ticket"]
        ticket["status"] = "closed"
        event = self.world.decide("rejected")
        self.assertEqual(await self.desk.handle("approval.decided", event, NOW), "held")
        self.assertEqual(ticket["status"], "closed")
        self.assertEqual(len(ticket["replies"]), 1)

    async def test_cache_without_key(self):
        from forgeflow.larkspur.interpretation import Reading
        from unittest.mock import AsyncMock

        router = AsyncMock()
        router.structured.return_value = Reading(suggestions=[]), 100, 0
        with patch.object(build_demo, "OpenRouter", return_value=router) as constructor, \
                patch.object(build_demo, "getpass", return_value="test"):
            await build_demo.model_demo(self.db)
            await build_demo.model_demo(self.db)
        constructor.assert_called_once()
        router.structured.assert_awaited_once()
        self.db.log(audit.RUN, "model_usage", stage="build", result="ok")
        saved = examiner.SavedRun(self.db.root)
        self.addCleanup(saved.db.close)
        self.assertEqual(saved.model_status()["successful"], 1)
        self.assertIn("empty proposal", saved.model_status()["reading"])
