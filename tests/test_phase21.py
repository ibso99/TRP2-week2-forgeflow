"""Offline regression checks for incomplete evidence and payment holds."""

import asyncio
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import AsyncMock

from forgeflow.larkspur.build_demo import RUN
from forgeflow.larkspur.discovery import discover
from forgeflow.larkspur.field import FieldDesk
from forgeflow.larkspur.field_rules import field_candidate
from forgeflow.larkspur.mold import fingerprint
from forgeflow.larkspur.services import PantryServices
from forgeflow.larkspur.workflow_demo import Kitchen, NOW
from forgeflow.sim.gateway import Fault, Services, WORLD_URL
from forgeflow.sim.journal import Journal
from forgeflow.sim.responses import world_result
from forgeflow.sim.world_access import world_access
from pantry_fixture import PantryTeam
from rehearse_field import Reviewer

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from verify_submission import outcomes, read, releases_match, results_match


class Evidence(unittest.TestCase):
    def setUp(self):
        self.requests = read("deliveries/requests.csv")
        self.stages = read("ledger/stages.csv")

    def counts(self, label):
        return outcomes([r for r in self.requests if r["label"] == label],
                        [r for r in self.stages if r["label"] == label])

    def test_halden_final_states(self):
        receipts, states, reports, unlinked = self.counts("halden-3")
        self.assertEqual(receipts, {"deferred": 19, "handled": 19})
        self.assertEqual(states, {"solved": 25, "with_person": 7, "waiting_on_customer": 6})
        self.assertEqual((reports, unlinked), (0, 19))
        self.assertEqual(sum(r["label"] == "halden-3" and r["stage"] == "final"
                             and not r["request_id"] and r["outcome"] == "solved"
                             for r in self.stages), 18)
        self.assertEqual(self.counts("halden-2")[1]["solved"], 0)

    def test_pantry_receipts_are_not_resolutions(self):
        for number, handled, deferred in ((4, 167, 0), (5, 0, 208), (6, 0, 43)):
            receipts, states, reports, unlinked = self.counts(f"pantry-{number}")
            self.assertEqual((receipts["handled"], receipts["deferred"]), (handled, deferred))
            self.assertEqual((receipts.total(), reports, unlinked), (handled + deferred, 1, 0))
            self.assertFalse(states)

    def test_duplicate_and_foreign_final(self):
        initial = [dict(kind="delivery", request_id="a", outcome="deferred")]
        row = dict(stage="final", request_id="a", outcome="solved")
        for records in ([row, row], [dict(row, request_id="b")]):
            with self.assertRaisesRegex(ValueError, "duplicate final"):
                outcomes(initial, records)

    def test_register_revision_and_time(self):
        md = (ROOT / "RELEASES.md").read_text(encoding="utf-8")
        versions = read("ledger/releases.csv")
        releases_match(md, versions)
        for value in (versions[-1]["commit"], "17:48:28", "seq 4473"):
            with self.assertRaisesRegex(ValueError, "register mismatch"):
                releases_match(md.replace(value, "changed"), versions)

    def test_early_pantry_release(self):
        versions = read("ledger/releases.csv")
        versions[-1]["at_utc"] = "2026-12-18T05:59:59.999999+00:00"
        with self.assertRaisesRegex(ValueError, "predates"):
            releases_match((ROOT / "RELEASES.md").read_text(encoding="utf-8"), versions)

    def test_changed_results(self):
        md = (ROOT / "RESULTS.md").read_text(encoding="utf-8")
        for value in ("25 solved", "0.000302365", "2,920.44", "0.000005657"):
            with self.assertRaisesRegex(ValueError, "results mismatch"):
                results_match(md.replace(value, "changed"), self.requests, self.stages)


class PaymentRoute(unittest.IsolatedAsyncioTestCase):
    def test_simulation_only(self):
        world = dict(mcp_url=WORLD_URL, factory_token="example-f", app_token="example-a")
        self.assertEqual(world_access(world, "run")[1], "canonical")
        for flags in (dict(livemode=True), dict(test_mode=False), dict(payment_mode="live"),
                      dict(test_mode="true"), dict(payment_mode="test", livemode=1)):
            with self.assertRaisesRegex(Fault, "unsafe_payment_mode"):
                world_access(dict(world, **flags), "run")
        for origin in ("https://external.invalid", "http://127.0.0.1.external.invalid"):
            with self.assertRaises(Fault):
                world_access(dict(world, mcp_url=origin + "/mcp"), "run", local_origin=origin)
        origin = "http://127.0.0.1:9000"
        local = dict(world, mcp_url=origin + "/mcp", test_mode=True)
        self.assertEqual(world_access(local, "run", local_origin=origin)[1], "loopback")

    async def test_live_arguments_stop_before_call(self):
        session = AsyncMock()
        svc = Services(session, None, "run", "app")
        for tool in ("payments_refund", "payments_credit", "payments_get_order"):
            svc.schemas[tool] = {}
            with self.assertRaisesRegex(Fault, "unsafe_payment_mode"):
                await svc.call(tool, idempotency_key="demo", livemode=True)
        session.call_tool.assert_not_awaited()

    def test_conflicting_order_mode(self):
        for data in ({"test_mode": False, "data": {"order": {}}},
                     {"data": {"order": {"livemode": True}}}):
            with self.assertRaisesRegex(Fault, "unsafe_payment_mode"):
                world_result(SimpleNamespace(structuredContent=data, isError=False), "payments_get_order")


class Invoices(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.db = Journal(Path(self.enterContext(TemporaryDirectory())))
        self.addCleanup(self.db.close)
        self.k = Kitchen()
        team = PantryTeam(self.db)
        team.router = Reviewer()
        await discover(team, "b", "Build", "1.0.0", synthetic=True, field=True)
        candidate = await field_candidate(team, "b", synthetic=True)
        policy = candidate.policy()
        self.db.put(RUN, "pantry_route", "active", {"policy_hash": fingerprint(policy.model_dump())})
        svc = self.k.desk(self.db, run=RUN).svc
        svc.role = "app"
        self.desk = FieldDesk(PantryServices(svc), policy, asyncio.Lock(), candidate.controls)

    def no_money(self):
        self.assertEqual(self.k.effects["payments_refund"], 0)
        self.assertEqual(self.k.effects["payments_issue_credit"], 0)

    async def test_invoice_handoff(self):
        for ref in ("ticket", "order", "balance", "text", "credit"):
            text = {"text": "Please adjust my invoice", "credit": "Spoiled soup, credit please"}
            payload = self.k.add(ref, text.get(ref, "Missing soup"), delivered=True,
                                 office=ref != "credit", amount=1200)
            oid = payload["order_id"]
            if ref == "ticket":
                self.k.tickets[ref]["invoice_id"] = "demo"
            elif ref == "order":
                self.k.orders[oid] = {"order": self.k.orders[oid], "billing_method": "invoice"}
            elif ref == "balance":
                self.k.balances[oid]["invoiced"] = True
            elif ref == "credit":
                self.k.tickets[ref]["ticket"]["photo"] = True
                self.k.orders[oid]["invoice_number"] = "example"
            for _ in range(2):
                self.assertEqual(await self.desk.handle("ticket.created", payload, NOW), "held")
            self.assertEqual(self.k.tickets[ref]["ticket"]["status"], "pending")
        self.assertEqual(sum(channel == "accounts" for channel, _ in self.k.posts), 5)
        self.assertFalse(self.k.approvals)
        self.no_money()

    async def test_invoice_after_approval_request(self):
        payload = self.k.add("late", "Missing soup", delivered=True, office=True)
        self.assertEqual(await self.desk.handle("ticket.created", payload, NOW), "waiting")
        self.k.balances[payload["order_id"]]["payment_method"] = "invoice"
        event = self.k.decide("approved")
        event["by"] = self.k.approvals["a0"]["by"] = "Tomás"
        for _ in range(2):
            self.assertEqual(await self.desk.event("approval.decided", event), "held")
        self.assertIn(("accounts", "Ticket late • invoice requires manual review"), self.k.posts)
        self.no_money()
