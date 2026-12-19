import asyncio
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from forgeflow.larkspur.adapter import Pantry, accept_event, amend, drain, event_record
from forgeflow.larkspur.build_demo import BASE, CHANGE, RUN, Interview, snapshot
from forgeflow.larkspur.compiler import interpret
from forgeflow.larkspur.generate import git, save_product
from forgeflow.larkspur.mold import fingerprint
from forgeflow.larkspur.services import PantryServices, extract, local_delivery, select_cutoff
from forgeflow.larkspur.workflow_demo import NOW, Kitchen
from forgeflow.sim.factory import Harness
from forgeflow.sim.gateway import Fault
from forgeflow.sim.journal import Journal
from forgeflow.sim.products import Build


class Records(unittest.TestCase):
    def test_local_delivery_summer_winter(self):
        for month, offset in (("07", "+01:00"), ("12", "+00:00")):
            stamp = local_delivery(f"2026-{month}-01T09:00:00", "Europe/Dublin")
            self.assertTrue(stamp.endswith(offset))

    def test_ambiguous_clock(self):
        for value in ("2026-03-29T01:30", "2026-10-25T01:30"):
            with self.assertRaisesRegex(Fault, "ambiguous"):
                local_delivery(value, "Europe/Dublin")

    def test_missing_zone(self):
        with self.assertRaisesRegex(Fault, "invalid_delivery_time"):
            local_delivery("2026-12-01T12:00", None)

    def test_cutoff_for_delivery_day(self):
        data = {"cutoffs": {"Tuesday": {"day": "Monday", "time": "10:00"},
                            "Friday": {"day": "Thursday", "time": "17:00"}}}
        selected = select_cutoff(data, "2026-W51", "Friday")
        self.assertEqual((selected["day"], selected["time"]), (4, "17:00"))
        with self.assertRaises(Fault):
            select_cutoff(data, "2026-W51", "Wednesday")

    def test_repeated_cutoff(self):
        data = {"cutoffs": [{"delivery_day": "Friday", "day": 4, "time": "10:00"}] * 2}
        with self.assertRaisesRegex(Fault, "ambiguous_cutoff"):
            select_cutoff(data, "2026-W51", 5)

    def test_cutoff_wrong_week(self):
        with self.assertRaisesRegex(Fault, "wrong_cutoff_week"):
            select_cutoff({"week": "2026-W50", "day": 1}, "2026-W51", 2)

    def test_wrapper_conflict(self):
        with self.assertRaisesRegex(Fault, "conflicting_service_record"):
            extract({"order_id": "A", "order": {"order_id": "B"}}, "order")

    def test_role_separation(self):
        with self.assertRaisesRegex(Fault, "app_token"):
            PantryServices(SimpleNamespace(role="factory"))

    def test_no_external_mode(self):
        with self.assertRaisesRegex(Fault, "pantry_external"):
            Pantry().validate(Build("Larkspur Pantry", "Make a desk", NOW, "1.0.0", False))

    def test_invalid_event(self):
        for amount in (0, -1, True, 10.1, "300"):
            with self.assertRaisesRegex(Fault, "amount"):
                event_record("refund.settled", dict(refund_id="r1", amount=amount))

    def test_untrusted_event_fields_removed(self):
        _, record = event_record("refund.settled", dict(refund_id="r1", order_id="A",
                                                       amount=1200, status="settled", extra="omit"))
        self.assertNotIn("extra", record["data"])


class Routing(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db = Journal(Path(self.enterContext(TemporaryDirectory())))
        self.addCleanup(self.db.close)
        self.world = Kitchen()
        self.desk = self.world.desk(self.db)
        self.pantry = Pantry()

    async def original(self):
        await snapshot(self.db, "first", "1.0.0", Interview(self.db))
        return interpret(self.db.get(RUN, "larkspur_mold", "first"), RUN, "first")

    async def test_change_keeps_unmentioned_rules(self):
        before = await self.original()
        after = amend(before, CHANGE, "change", "1.1.0")
        self.assertFalse(before.policy().approve_at_limit)
        self.assertTrue(after.policy().approve_at_limit)
        self.assertEqual(before.sources["ops"], after.sources["ops"])
        self.assertNotEqual(before.draft, after.draft)
        self.assertEqual(after.sources["approval_limit"][0]["sha256"], fingerprint(CHANGE))

    async def test_no_partial_change(self):
        before = await self.original()
        for text in ("", BASE, CHANGE + "\nDo something else.", CHANGE + "\n" + BASE):
            with self.assertRaises(Fault):
                amend(before, text, "next", "1.1.0")
        self.assertFalse(before.policy().approve_at_limit)

    async def test_rejected_change_does_not_take_version(self):
        first = await self.original()
        base = await asyncio.to_thread(save_product, self.db.root, first)
        wrong = amend(first, CHANGE.replace("10.00", "3.25"), "wrong", "1.1.0")
        right = amend(first, CHANGE, "right", "1.1.0")
        bad = await asyncio.to_thread(save_product, self.db.root, wrong, base.commit, stage=True)
        good = await asyncio.to_thread(save_product, self.db.root, right, base.commit, stage=True)
        self.assertNotEqual(bad.commit, good.commit)
        for commit in (bad.commit, good.commit):
            self.assertEqual(git(good.repo, "rev-parse", commit + "^").strip(), base.commit)

    def test_external_fake_rejected(self):
        with self.assertRaises(ValueError):
            Harness(self.db, "larkspur", local_origin="https://example.invalid")

    def test_request_collision(self):
        args = {"kind": "ticket.created", "virtual_now": NOW,
                "payload": {"ticket_id": "T", "order_id": "A"}}
        self.pantry.validate_delivery(self.db, RUN, "r", args)
        args["payload"]["order_id"] = "B"
        for ref in ("r", "different"):
            with self.assertRaisesRegex(Fault, "conflicting_delivery"):
                self.pantry.validate_delivery(self.db, RUN, ref, args)

    async def test_early_settlement_survives_restart(self):
        event = dict(order_id="box-A", refund_id="r0", amount=500, status="settled")
        result = await accept_event(self.desk, "refund.settled", event)
        self.assertEqual(result, "deferred")
        self.db.close()
        self.db = Journal(self.db.root)
        self.addCleanup(self.db.close)
        desk = self.world.desk(self.db)
        await desk.handle("ticket.created", self.world.add("A", "Missing soup",
                                                         delivered=True, amount=500), NOW)
        await drain(desk)
        self.assertEqual(self.world.tickets["A"]["ticket"]["status"], "solved")
        self.assertEqual(self.db.get("local", "pantry_inbox", "pending"), {})

    async def test_quarantine_wrong_order(self):
        await self.desk.handle("ticket.created", self.world.add("A", "Missing soup",
                                                              delivered=True, amount=500), NOW)
        wrong = dict(self.world.refunds["r0"], order_id="unrelated")
        self.assertEqual(await accept_event(self.desk, "refund.settled", wrong), "quarantined")
        self.assertEqual(self.world.tickets["A"]["ticket"]["status"], "pending")
        self.assertEqual(await accept_event(self.desk, "refund.settled", self.world.refunds["r0"]),
                         "solved")

    async def test_unrelated_approval_cannot_pay(self):
        await self.desk.handle("ticket.created", self.world.add("A", "Missing soup",
                                                              delivered=True), NOW)
        approval = self.world.decide("approved")
        reply = await accept_event(self.desk, "approval.decided", dict(approval, subject="wrong"))
        self.assertEqual(reply, "quarantined")
        self.assertEqual(self.world.effects["payments_refund"], 0)
        await accept_event(self.desk, "approval.decided", approval)
        await accept_event(self.desk, "approval.decided", approval)
        self.assertEqual(self.world.effects["payments_refund"], 1)
