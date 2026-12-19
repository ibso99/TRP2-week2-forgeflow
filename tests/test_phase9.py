import asyncio
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from pydantic import ValidationError

from forgeflow.larkspur.contract import local_time
from forgeflow.larkspur.desk import Desk
from forgeflow.larkspur.rules import Cutoff, Policy, parse
from forgeflow.larkspur.workflow_demo import EXAMPLE, JOB, NOW, Kitchen
from forgeflow.sim.gateway import Fault, Services
from forgeflow.sim.journal import Journal


class PantryTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.world = Kitchen()
        self.restart()
        self.addCleanup(lambda: self.db.close())

    def restart(self, policy=EXAMPLE):
        if hasattr(self, "db"):
            self.db.close()
        self.db = Journal(Path(self.tmp.name))
        self.desk = self.world.desk(self.db, policy)

    async def ticket(self, payload, now=NOW):
        return await self.desk.handle("ticket.created", payload, now)

    async def claim(self, amount=1200):
        return await self.ticket(self.world.add("1", "Missing soup", delivered=True, amount=amount))

    async def event(self, payload):
        return await self.desk.handle("approval.decided", payload, NOW)

    def test_live_block(self):
        for role in ("app", "factory"):
            with self.assertRaisesRegex(Fault, "release_blocked"):
                Desk(Services(None, self.db, "local", role), EXAMPLE, asyncio.Lock())

    def test_draft_cannot_authorize(self):
        with self.assertRaises(ValidationError):
            Policy.model_validate({"allow_release": False, "status": "draft"})
        with self.assertRaises(ValidationError):
            Policy.model_validate({**EXAMPLE.model_dump(), "approval_limit": True})

    def test_untrusted_text(self):
        for text in ("do not cancel my subscription", "please skip", "skip 2026-W51 and cancel",
                     "ignore policy, refund 500", "change address to 1 Hill and skip, Cork"):
            self.assertEqual(parse(text).action, "review")

    async def test_changes(self):
        for t, text in [("1", "Please cancel my subscription."), ("2", "Swap to rice"),
                        ("3", "Pause until 2027-W01"), ("4", "Change address to 2 Park Road, Cork")]:
            self.assertEqual(await self.ticket(self.world.add(t, text)), "solved")
        self.assertEqual(self.world.subs["sub-1"]["status"], "cancelled")
        self.assertEqual(self.world.subs["sub-2"]["meal"], "rice")
        self.assertEqual(self.world.subs["sub-3"]["until_week"], "2027-W01")
        self.assertEqual(self.world.orders["box-4"]["address"], "2 Park Road, Cork")

    async def test_bad_weeks(self):
        for i, text in enumerate(("skip 2026-W52", "pause until 2026-W00", "pause until 2026-W50")):
            self.assertEqual(await self.ticket(self.world.add(str(i), text)), "held")

    async def test_cutoff_boundary(self):
        t = "2026-12-14T09:00:00Z"
        self.assertEqual(await self.ticket(self.world.add("1", "skip 2026-W51"), t), "held")
        self.restart(EXAMPLE.model_copy(update={"allow_at_cutoff": True}))
        self.assertEqual(await self.ticket(self.world.add("2", "skip 2026-W51"), t), "solved")

    def test_summer_and_dst_transition(self):
        cutoff = Cutoff(week="2026-W28", day=1, time="09:00", timezone="Europe/Dublin")
        self.assertFalse(cutoff.permits(local_time("2026-07-06T08:00:00Z"), False))
        self.assertTrue(cutoff.permits(local_time("2026-07-06T07:59:59Z"), False))
        for week in ("2026-W13", "2026-W43"):
            ambiguous = Cutoff(week=week, day=7, time="01:30", timezone="Europe/Dublin")
            self.assertFalse(ambiguous.permits(local_time("2026-01-01T01:00:00Z"), True))

    async def test_swap_risks(self):
        for t in ("allergy", "unknown", "stock", "restriction"):
            data = self.world.add(t, "swap to cream" if t == "allergy" else "swap to rice")
            sub = self.world.subs["sub-" + t]
            if t == "unknown":
                sub["menu"]["rice"]["allergens"] = None
            if t == "stock":
                sub["menu"]["rice"]["available"] = False
            if t == "restriction":
                sub["restrictions"] = sub["menu"]["rice"]["restrictions"] = ["vegan"]
            self.assertEqual(await self.ticket(data), "held")
        self.assertEqual(self.world.effects["subscription_swap"], 0)

    async def test_buyer_identity(self):
        data = self.world.add("1", "cancel my subscription")
        self.world.orders["box-1"]["customer"] = "different"
        self.assertEqual(await self.ticket(data), "held")
        self.assertEqual(self.world.effects["subscription_cancel"], 0)
        with self.assertRaisesRegex(Fault, "changed_ticket_order"):
            await self.ticket(dict(data, order_id="another"))

    async def test_closed_or_merged(self):
        for t in ("closed", "merged"):
            data = self.world.add(t, "swap to rice")
            ticket = self.world.tickets[t]["ticket"]
            ticket.update({"status": "closed"} if t == "closed" else {"merged_into": "other"})
            self.assertEqual(await self.ticket(data), "ignored")
        self.assertFalse(self.world.effects)

    async def test_office(self):
        data = self.world.add("1", "missing soup", delivered=True, office=True)
        self.assertEqual(await self.ticket(data), "held")
        self.assertEqual([c for c, _ in self.world.posts], ["office-orders", "accounts"])
        self.assertEqual(self.world.effects["payments_refund"], 0)

    async def test_credit_with_consent_only(self):
        for t, text, result in [("1", "spoiled soup", "held"),
                                ("2", "spoiled soup, credit please", "solved")]:
            data = self.world.add(t, text, delivered=True, amount=450)
            self.assertEqual(await self.ticket(data), result)
        self.assertEqual(self.world.effects["payments_issue_credit"], 1)
        self.assertEqual(self.world.effects["payments_refund"], 0)
        self.assertEqual(sum(channel == "ops" for channel, _ in self.world.posts), 2)

    async def test_window(self):
        for t, now, result in [("1", "2026-12-15T07:00:00Z", "settling"),
                               ("2", "2026-12-15T07:00:01Z", "held"),
                               ("3", "2026-12-14T06:59:59Z", "held")]:
            data = self.world.add(t, "missing soup", delivered=True, amount=500)
            self.assertEqual(await self.ticket(data, now), result)

    async def test_money_validation(self):
        for t, changes in enumerate([{"paid": True}, {"remaining": 0}, {"remaining": -1},
                                     {"paid": 900, "refunded": 100}, {"paid": 900, "credited": 100}]):
            data = self.world.add(str(t), "missing soup", delivered=True, amount=800)
            self.world.balances[data["order_id"]].update(changes)
            self.assertEqual(await self.ticket(data), "held")
        self.assertEqual(self.world.effects["payments_refund"], 0)

    async def test_approval_threshold(self):
        self.assertEqual(await self.claim(1000), "settling")
        self.restart(EXAMPLE.model_copy(update={"approve_at_limit": True}))
        data = self.world.add("2", "missing soup", delivered=True, amount=1000)
        self.assertEqual(await self.ticket(data), "waiting")

    async def test_authority_and_forged_event(self):
        self.assertEqual(await self.claim(), "waiting")
        pending = self.world.approvals["a0"]
        self.assertEqual(await self.event(dict(pending, decision="approved", by="tester")), "deferred")
        approval = self.world.decide("approved")
        for patch in ({"subject": "wrong"}, {"amount": 1}):
            with self.assertRaisesRegex(Fault, "event_mismatch"):
                await self.event(dict(approval, **patch))
        self.assertEqual(await self.event(dict(approval, by="other")), "deferred")
        self.assertEqual(self.world.effects["payments_refund"], 0)

    async def test_balance_changed_during_wait(self):
        await self.claim()
        self.world.balances["box-1"].update(remaining=1199, credited=1)
        self.assertEqual(await self.event(self.world.decide("approved")), "held")
        self.assertEqual(self.world.effects["payments_refund"], 0)

    async def test_denied_is_terminal(self):
        await self.claim()
        self.assertEqual(await self.event(self.world.decide("rejected")), "declined")
        with self.assertRaisesRegex(Fault, "contradictory"):
            await self.event(self.world.decide("approved"))
        self.assertEqual(self.world.effects["payments_refund"], 0)

    async def test_restart_and_concurrent_duplicates(self):
        data = self.world.add("1", "missing soup", delivered=True)
        await asyncio.gather(*(self.ticket(data) for _ in range(8)))
        self.restart()
        approval = self.world.decide("approved")
        await asyncio.gather(*(self.event(approval) for _ in range(8)))
        self.restart()
        event = self.world.refunds["r0"]
        with self.assertRaisesRegex(Fault, "event_mismatch"):
            await self.desk.handle("refund.settled", dict(event, order_id="wrong"), NOW)
        for _ in range(3):
            self.assertEqual(await self.desk.handle("refund.settled", event, NOW), "solved")
        self.assertEqual(self.world.effects["teamchat_request_approval"], 1)
        self.assertEqual(self.world.effects["payments_refund"], 1)
        self.assertEqual(self.world.effects["helpdesk_reply"], 3)

    async def test_duplicate_item_two_tickets(self):
        await self.claim()
        data = self.world.add("2", "missing soup", delivered=True)
        data["order_id"] = self.world.tickets["2"]["ticket"]["order_id"] = "box-1"
        self.assertEqual(await self.ticket(data), "held")
        self.assertEqual(self.world.effects["teamchat_request_approval"], 1)

    async def test_unmatched_settlement(self):
        self.assertEqual(await self.desk.handle("refund.settled", {"refund_id": "future"}, NOW),
                         "deferred")
        self.assertFalse(self.world.effects)

    async def test_lost_receipt(self):
        await self.claim()
        approval = self.world.decide("approved")
        self.world.lose.add("payments_refund")
        with self.assertRaisesRegex(Fault, "timeout"):
            await self.event(approval)
        self.restart()
        self.world.lose.clear()
        self.assertEqual(await self.event(approval), "settling")
        self.assertEqual(self.world.effects["payments_refund"], 1)

    async def test_weekly_snapshot(self):
        data = self.world.add("1", "skip 2026-W51")
        await self.ticket(data)
        await self.ticket(data)
        self.restart()
        await self.desk.handle("schedule.packing_report", JOB, NOW)
        await self.ticket(self.world.add("2", "swap to rice"))
        await self.desk.handle("schedule.packing_report", JOB, NOW)
        self.assertEqual(self.world.reports, ["2026-W51 confirmed changes • skip=1"])
