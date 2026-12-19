"""Payment controls and deliberate faults. Use synthetic inputs and a temporary journal."""

import asyncio
import subprocess
import unittest
from datetime import UTC, date, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, patch

from pantry_fixture import PantryTeam
from rehearse_field import Reviewer
from forgeflow.halden.desk import reply
from forgeflow.halden.models import Item, Ticket
from forgeflow.halden.policy import decide
from forgeflow.larkspur.build_demo import RUN
from forgeflow.larkspur.contract import work_id
from forgeflow.larkspur.discovery import discover
from forgeflow.larkspur.field import FieldDesk
from forgeflow.larkspur.field_rules import field_candidate
from forgeflow.larkspur.mold import fingerprint
from forgeflow.larkspur.services import PantryServices
from forgeflow.larkspur.workflow_demo import EXAMPLE, NOW, Kitchen
from forgeflow.sim import payment_checks as checks
from forgeflow.sim.factory import Harness
from forgeflow.sim.gateway import Fault
from forgeflow.sim.journal import Journal, key
from forgeflow.sim.products import Build
from forgeflow.sim.publish import Release


class Controls(unittest.TestCase):
    def test_both_halden_versions(self):
        for version in ("v1", "v2"):
            checks.compare(dict(mode="halden", version=version,
                                samples=[checks.halden_samples(version) for _ in range(2)]))

    def test_both_pantry_boundaries_and_small_limits(self):
        for limit, inclusive in ((0, True), (1, False), (30000, True), (1000, False)):
            policy = EXAMPLE.model_copy(update=dict(approval_limit=limit, approve_at_limit=inclusive))
            terms = dict(missing="refund", spoiled="credit")
            checks.compare(dict(mode="larkspur", focused=False, photo=False, limit=limit,
                                inclusive=inclusive, remedies=terms,
                                samples=[checks.pantry_samples(policy, False, terms) for _ in range(2)]))

    def test_faults_in_second_pass(self):
        terms = dict(missing="refund", spoiled="credit")
        for action, name, corrupt in (
            ("missing", "equal", ["refund", 1000, True]),
            ("missing", "above", ["refund", 1001, 1]),
            ("missing", "credit", ["refund", 100, False]),
            ("spoiled", "no_photo", ["credit", 100, False]),
            ("spoiled", "quantity", ["credit", 200, False]),
        ):
            samples = [checks.pantry_samples(EXAMPLE, True, terms) for _ in range(2)]
            samples[1][action][name] = corrupt
            with self.subTest(name=name), self.assertRaisesRegex(Fault, "payment_check_failed"):
                checks.compare(dict(mode="larkspur", focused=True, photo=True, inclusive=False,
                                    limit=1000, remedies=terms, samples=samples))

    def test_missing_photo_rule_blocks_focused_candidate(self):
        samples = [checks.pantry_samples(EXAMPLE, False, ["spoiled"]) for _ in range(2)]
        with self.assertRaisesRegex(Fault, "payment_check_failed"):
            checks.compare(dict(mode="larkspur", focused=True, photo=False, inclusive=False,
                                limit=1000, remedies={"spoiled": "credit"}, samples=samples))

    def test_timeout_or_unexpected_reply_fails_closed(self):
        with patch.object(subprocess, "run", side_effect=subprocess.TimeoutExpired("test", 3)):
            with self.assertRaisesRegex(Fault, "payment_checker_unavailable"):
                checks.compare({})
        with patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0, b"")) as run:
            with self.assertRaisesRegex(Fault, "payment_check_failed"):
                checks.compare({})
            self.assertEqual(run.call_args.kwargs["env"], {})
            self.assertEqual(run.call_args.args[0][1:3], ["-I", "-S"])

    def test_support_signature_and_clause(self):
        ticket = Ticket(ticket_id="t", order_id="o", opened_at=datetime(2026, 1, 2, tzinfo=UTC),
                        delivered_on=date(2026, 1, 1), items=(Item(line_id="i", paid_cents=900,
                                                                   original_unused=True),))
        text = reply(decide(ticket))
        self.assertIn("R1", text)
        self.assertTrue(text.endswith("\nHalden Trail Support"))


class Workflow(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db = Journal(Path(self.enterContext(TemporaryDirectory())))
        self.addCleanup(self.db.close)
        self.k = Kitchen()

    async def focused_desk(self):
        team = PantryTeam(self.db)
        team.router = Reviewer()
        await discover(team, "b", "Build", "1.0.0", synthetic=True, field=True)
        candidate = await field_candidate(team, "b", synthetic=True)
        policy = candidate.policy()
        self.db.put(RUN, "pantry_route", "active", {"policy_hash": fingerprint(policy.model_dump())})
        app = self.k.desk(self.db, run=RUN).svc
        app.role = "app"
        return FieldDesk(PantryServices(app), policy, asyncio.Lock(), candidate.controls)

    async def test_second_pass_stops_archive(self):
        h = Harness(self.db, "halden", "a"*40)
        h.bot = AsyncMock()
        release = Release("demo", "order", "p", "1.0.0", "a"*40, False)
        build = Build("Halden", "", "", "1.0.0", False, "order")
        original = checks.halden_samples("v1")
        broken = dict(original, gift=["refund", 9200, False, "original_payment"])
        with patch.object(checks, "halden_samples", side_effect=[original, broken]):
            with self.assertRaisesRegex(Fault, "payment_check_failed"):
                await h.check_candidate(release, build, asyncio.get_running_loop().time()+5)
        h.bot.archive.assert_not_awaited()
        self.assertFalse(self.db.db.execute("SELECT 1 FROM evidence WHERE kind='gate_passed'").fetchone())

    async def test_accounts_channel_mismatch(self):
        desk = self.k.desk(self.db)
        p = self.k.add("a", "Missing soup", delivered=True, amount=1200)
        self.assertEqual(await desk.handle("ticket.created", p, NOW), "waiting")
        event = self.k.decide("approved")
        self.assertEqual(await desk.event("approval.decided", dict(event, channel="ops")), "deferred")
        self.k.approvals["a0"]["channel"] = "ops"
        self.assertEqual(await desk.event("approval.decided", event), "deferred")
        self.assertFalse(self.k.refunds)
        self.k.approvals["a0"]["channel"] = "accounts"
        self.assertEqual(await desk.event("approval.decided", event), "settling")
        self.assertEqual(self.k.effects["payments_refund"], 1)

    async def test_missing_or_altered_approval_write(self):
        desk = self.k.desk(self.db)
        p = self.k.add("a", "Missing soup", delivered=True, amount=1200)
        self.assertEqual(await desk.handle("ticket.created", p, NOW), "waiting")
        item = work_id("ticket.created", p)
        stamp = key("pantry", desk.run, item, "approval")
        stored = self.db.get(desk.run, "box_write", stamp)
        stored["request"]["args"]["amount"] = 1199
        self.db.put(desk.run, "box_write", stamp, stored)
        self.assertEqual(await desk.event("approval.decided", self.k.decide("approved")), "held")
        self.assertFalse(self.k.refunds)

    async def test_bypassed_approval_is_held(self):
        desk = self.k.desk(self.db)
        p = self.k.add("a", "Missing soup", delivered=True, amount=1200)
        self.assertEqual(await desk.handle("ticket.created", p, NOW), "waiting")
        case = self.db.get(desk.run, "box_case", work_id("ticket.created", p))
        case["stage"] = "pay"
        self.assertEqual(await desk.advance(case, NOW), "held")
        self.assertFalse(self.k.refunds)

    async def test_office_channel_and_reply(self):
        desk = await self.focused_desk()
        p = self.k.add("a", "Missing soup", delivered=True, amount=2000, office=True)
        self.assertEqual(await desk.handle("ticket.created", p, NOW), "waiting")
        self.assertTrue(self.k.tickets["a"]["ticket"]["replies"][0].endswith("The Larkspur Pantry team"))
        event = self.k.decide("approved")
        event["by"] = self.k.approvals["a0"]["by"] = "Tomás"
        self.assertEqual(await desk.event("approval.decided", dict(event, channel="ops")), "deferred")
        self.assertFalse(self.k.refunds)
        self.assertEqual(await desk.event("approval.decided", event), "settling")

    async def test_office_changes_require_review(self):
        desk = await self.focused_desk()
        for n, command in enumerate(("Skip 2026-W51", "Swap to cream",
                                     "Change my address to 42 West Road, Cork.")):
            p = self.k.add(str(n), command, office=True)
            self.k.orders[p["order_id"]]["delivery_day"] = "Thursday"
            self.assertEqual(await desk.handle("ticket.created", p, NOW), "held")
        for tool in ("subscription_skip", "subscription_swap", "orders_update_address"):
            self.assertEqual(self.k.effects[tool], 0)
        self.assertIn("office-orders", [c for c, _ in self.k.posts])

    async def test_cancellation_without_authority(self):
        desk = await self.focused_desk()
        self.assertNotIn("cancel", desk.enabled)
        self.k.cutoff.update(day=2, time="18:00")
        p = self.k.add("cancel", "Cancel my subscription")
        self.k.orders[p["order_id"]]["delivery_day"] = "Thursday"
        self.assertEqual(await desk.handle("ticket.created", p, NOW), "held")
        self.assertEqual(self.k.subs["sub-cancel"]["status"], "active")
        self.assertEqual(self.k.effects["subscription_cancel"], 0)

    async def test_confirmed_skip_notifies_once_without_payment(self):
        desk = await self.focused_desk()
        self.k.cutoff.update(day=2, time="18:00")
        p = self.k.add("one", "Skip 2026-W51")
        self.k.orders[p["order_id"]]["delivery_day"] = "Thursday"
        for _ in range(2):
            self.assertEqual(await desk.handle("ticket.created", p, NOW), "solved")
        self.assertEqual(self.k.posts, [("ops", "Ticket one • skip confirmed")])
        self.assertEqual(self.k.effects["subscription_skip"], 1)
        self.assertEqual(self.k.effects["payments_refund"], 0)
        self.assertEqual(self.k.effects["payments_issue_credit"], 0)

    async def test_held_office_skips_excluded_from_report(self):
        desk = await self.focused_desk()
        self.k.cutoff.update(day=2, time="18:00")
        for i, now in enumerate(("2026-12-15T17:59Z", "2026-12-15T18:01Z")):
            p = self.k.add(str(i), "Skip 2026-W51", office=True)
            self.k.orders[p["order_id"]]["delivery_day"] = "Thursday"
            self.assertEqual(await desk.handle("ticket.created", p, now), "held")
        self.assertEqual(self.k.effects["subscription_skip"], 0)
        await desk.report("report-51", "2026-W51")
        self.assertIn("Thursday • skips=0", self.k.reports[0])
