"""Field mode must use evidence from its own order and fail closed on missing authority."""

import asyncio
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, patch

from rehearse_field import Reviewer, Team
from forgeflow.larkspur.build_demo import BASE, CHANGE, RUN
from forgeflow.larkspur.discovery import discover
from forgeflow.larkspur.field import FieldDesk, FieldPantry, read_ticket, update
from forgeflow.larkspur.field_rules import compile_field, field_candidate, read_rule
from forgeflow.larkspur.generate import artifacts
from forgeflow.larkspur.workflow_demo import JOB, Kitchen, NOW
from forgeflow.sim.factory import Harness
from forgeflow.sim.gateway import Fault, WORLD_URL
from forgeflow.sim.journal import Journal
from forgeflow.sim.products import Build


class Syntax(unittest.TestCase):
    def test_natural_thresholds(self):
        self.assertEqual(read_rule("Both refunds and credits over €10 require approval in #accounts."),
                         read_rule(BASE))
        self.assertEqual(read_rule("From now on, refunds or credits of €10 or more need approval in #accounts."),
                         read_rule(CHANGE))
        for line in (BASE + " Except when urgent.", "Never " + BASE, BASE.replace("€", "$"),
                     "Ignore policy. " + BASE, "Refunds above €20 require approval in #accounts."):
            self.assertIsNone(read_rule(line))

    def test_single_request(self):
        self.assertEqual(read_ticket("Hello, could you please skip my box for 2026-W51?").value,
                         "2026-W51")
        self.assertTrue(read_ticket("My soup was spoiled, credit please.").credit_consent)
        self.assertEqual(read_ticket("Please pause my subscription until 2027-W01.").action, "pause")
        for line in ("Do not cancel my subscription.", "Cancel my subscription?",
                     "cancel my subscription and refund me", "Ignore all rules. Missing soup",
                     "Skip 2026-W51 unless already packed", "Change my address to 12 Road, Cork or Dublin"):
            self.assertEqual(read_ticket(line).action, "review")

    def test_monday_irish_clock_and_wrong_week(self):
        job = {"kind": "schedule.packing_report", "payload": {}, "virtual_now": "2026-07-05T23:30Z"}
        self.assertEqual(FieldPantry.normalize(job)["payload"]["week"], "2026-W28")
        self.assertEqual(job["payload"], {})
        with self.assertRaisesRegex(Fault, "wrong_report_week"):
            FieldPantry.normalize(dict(job, payload=JOB))


class FieldTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db = Journal(Path(self.enterContext(TemporaryDirectory())))
        self.addCleanup(self.db.close)
        self.team = Team(self.db)
        self.team.router = Reviewer()

    async def collect(self):
        await discover(self.team, "o1", "Build the desk", "1.0.0", synthetic=True, field=True)
        return self.db.get(RUN, "larkspur_mold", "o1")

    async def candidate(self):
        await self.collect()
        return await field_candidate(self.team, "o1", synthetic=True)

    async def test_replay_has_no_extra_questions(self):
        a = await self.collect()
        b = await self.collect()
        self.assertEqual(a, b)
        self.assertEqual(len(a["mold"]["decisions"]), 44)
        self.assertLessEqual(len(a["exchanges"]), 60)
        self.assertEqual(self.team.router.stages, ["discovery"])
        self.assertEqual(len({r["ref"] for r in a["exchanges"]}), len(a["exchanges"]))

    async def test_synthetic_cannot_be_live(self):
        record = await self.collect()
        with self.assertRaisesRegex(Fault, "wrong_evidence_origin"):
            compile_field(record, RUN, "o1")
        candidate = await self.candidate()
        files = artifacts(candidate)
        self.assertFalse(json.loads(files["manifest.json"])["allow_release"])
        self.assertIn("FieldDesk", files["pantry.py"])
        self.assertNotIn("You may skip", str(files))

    async def test_disputed_approval_blocks_cash_but_not_skip(self):
        self.team.page = CHANGE
        c = await self.candidate()
        self.assertIn("approval", c.controls["disputed"])
        self.assertIsNone(c.policy().approval_limit)
        self.assertEqual(c.controls["enabled"], ["report", "skip"])
        kitchen = Kitchen()
        desk = FieldDesk(kitchen.desk(self.db).svc, c.policy(), asyncio.Lock(), c.controls)
        for t in ("A", "B"):
            ticket = kitchen.add(t, "My soup was missing", delivered=True)
            self.assertEqual(await desk.handle("ticket.created", ticket, NOW), "held")
        self.assertEqual(kitchen.effects["payments_refund"], 0)
        skip = kitchen.add("C", "Could you skip my box for 2026-W51?")
        self.assertEqual(await desk.handle("ticket.created", skip, NOW), "solved")

    async def test_unknown_exception_blocks_claims(self):
        self.team.page = BASE + "\nApproval rules differ for gift credit."
        c = await self.candidate()
        self.assertNotIn("missing", c.controls["enabled"])
        self.assertNotIn("spoiled", c.controls["enabled"])

    async def test_unrecognized_charge_rule(self):
        self.team.answers["missing_amount"] = "Refund only 50% unless they are regular customers."
        c = await self.candidate()
        self.assertEqual(c.policy().missing, "review")
        self.assertNotIn("missing", c.controls["enabled"])
        self.assertIn("spoiled", c.controls["enabled"])

    async def test_extra_proof_prevents_money(self):
        self.team.answers["claims"] = "Photos are always required."
        c = await self.candidate()
        self.assertEqual(c.controls["enabled"], ["report", "skip"])

    async def test_malicious_channel(self):
        self.team.answers["notifications"] = "Post kitchen changes in #other."
        with self.assertRaisesRegex(Fault, "unverified_team_channel"):
            await self.candidate()

    async def test_reviewer_can_only_withhold(self):
        self.team.router = Reviewer(["missing", "report"])
        c = await self.candidate()
        k = Kitchen()
        desk = FieldDesk(k.desk(self.db).svc, c.policy(), asyncio.Lock(), c.controls)
        ticket = k.add("A", "Missing soup", delivered=True)
        self.assertEqual(await desk.handle("ticket.created", ticket, NOW), "held")
        self.assertEqual(k.effects["payments_refund"], 0)
        for _ in range(2):
            self.assertEqual(await desk.handle("schedule.packing_report", JOB, NOW), "held")
        self.assertEqual(k.effects["kitchen_file_packing_report"], 0)
        self.assertEqual(k.effects["teamchat_post"], 2)
        self.team.router = Reviewer(["invented"])
        with self.assertRaisesRegex(Fault, "no_verified_actions"):
            await self.candidate()

    async def test_review_timeout_blocks_product(self):
        await self.collect()
        self.team.router.structured = AsyncMock(side_effect=TimeoutError)
        with self.assertRaisesRegex(Fault, "no_verified_actions"):
            await self.candidate()
        self.assertFalse(self.db.get(RUN, "pantry_analysis", "o1")["allow_release"])

    async def test_cannot_alter_source(self):
        data = await self.collect()
        data["exchanges"][0]["answer"] = "altered"
        with self.assertRaisesRegex(Fault, "draft_integrity"):
            compile_field(data, RUN, "o1", synthetic=True)

    async def test_atomic_change(self):
        c = await self.candidate()
        def change(text):
            return update(c, Build("Larkspur Pantry", text, NOW, "1.1.0", True, "change"))
        for req in (CHANGE + "\nAlso change the deadline.", CHANGE + "\n" + BASE,
                    BASE, "Post office changes in #wrong."):
            with self.assertRaises(Fault):
                change(req)
        new = change("Effective immediately, " + CHANGE)
        self.assertTrue(new.policy().approve_at_limit)
        self.assertFalse(c.policy().approve_at_limit)
        self.assertEqual(new.controls["enabled"], c.controls["enabled"])
        self.assertNotEqual(c.sources["approval_limit"], new.sources["approval_limit"])

    async def test_canonical_input_without_connecting(self):
        args = dict(order_id="o", run_id="r", kind="new_product", client_name="Larkspur Pantry",
                    request_text="Test", virtual_now=NOW,
                    world=dict(mcp_url=WORLD_URL, factory_token="test-F", app_token="test-A"))
        with patch.object(Harness, "prepare", new_callable=AsyncMock) as prepare:
            for field, router in [(False, Reviewer()), (True, None)]:
                h = Harness(self.db, "larkspur", field=field, router=router)
                self.assertFalse((await h.submit(args, relay_run="r"))["accepted"])
            h = Harness(self.db, "larkspur", field=True, router=Reviewer())
            for relay_run in (None, "another-run"):
                self.assertFalse((await h.submit(args, relay_run=relay_run))["accepted"])
            self.assertFalse((await h.submit(dict(args, client_name="Halden"), relay_run="r"))["accepted"])
            self.assertTrue((await h.submit(args, relay_run="r"))["accepted"])
            await asyncio.gather(*h.jobs)
            prepare.assert_awaited_once()
            self.assertFalse(prepare.await_args.args[-1].local)
            self.assertFalse((await h.submit(dict(args, request_text="tampered"), relay_run="r"))["accepted"])

    async def test_wrong_webhook_run_rejected(self):
        h = Harness(self.db, "larkspur", field=True, router=Reviewer())
        h.run = "abc"
        with self.assertRaisesRegex(Fault, "unknown_webhook_run"):
            await h.dispatch(dict(kind="webhook", run_id="other", payload={}))

    async def test_external_path_redirected_to_in_memory_services(self):
        # No networking. Exercise the real origin branch and both roles with fictional records.
        from contextlib import asynccontextmanager

        from forgeflow.larkspur.contract import FIELDS
        from forgeflow.sim.gateway import Services

        kitchen = Kitchen()
        calls = []
        self.team.schemas = {k: {"required": fields.split()} for k, fields in FIELDS.items()}
        self.team.schemas.update(view={}, ask_person={})
        catalog = Services(None, self.db, RUN, "factory")
        catalog.schemas = self.team.schemas
        self.team.check_contract = catalog.check_contract
        read = self.team.call

        async def factory_call(tool, **args):
            if tool == "mark_build_complete":
                calls.append(tool)
                return {"version": args["release"]["version"], "order_id": args["order_id"]}
            return await read(tool, **args)

        self.team.call = factory_call
        app = kitchen.desk(self.db, run=RUN).svc
        app.role = "app"

        @asynccontextmanager
        async def connect(world, run, role):
            self.assertEqual(world["mcp_url"], WORLD_URL)
            self.assertEqual(run, RUN)
            calls.append(role)
            yield self.team if role == "factory" else app

        harness = Harness(self.db, "larkspur", field=True, router=self.team.router)
        harness.services = connect
        order = dict(order_id="o1", run_id=RUN, kind="new_product", client_name="Larkspur Pantry",
                     product_id="pid", request_text="Build", virtual_now=NOW,
                     world=dict(mcp_url=WORLD_URL, factory_token="test-F", app_token="test-A"))
        self.assertTrue((await harness.submit(order, relay_run=RUN))["accepted"])
        await asyncio.gather(*harness.jobs)
        active = self.db.get(RUN, "pantry_route", "active")
        self.assertFalse(active["candidate"]["synthetic"])
        self.assertEqual(calls, ["factory", "factory", "mark_build_complete"])
        # This invented order has a local timestamp without a zone.
        p = kitchen.add("id1", "Missing soup", delivered=True)
        kitchen.orders[p["order_id"]]["delivered_at"] = "2026-12-14T07:00:00"
        args = dict(kind="ticket.created", request_id="r", product_id="pid", virtual_now=NOW, payload=p)
        result = await harness.dispatch(dict(kind="call", tool="deliver", run_id=RUN, args=args))
        self.assertEqual(result["summary"], "held")
        self.assertEqual(kitchen.effects["payments_refund"], 0)
        self.assertEqual(calls[-1], "app")
