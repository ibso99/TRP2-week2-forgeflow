"""Exercise the external Factory path locally, including an interrupted MCP build."""

import asyncio
import json
import unittest
from contextlib import asynccontextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx

from pantry_fixture import LIMIT, PantryTeam
from rehearse_field import Reviewer
from forgeflow.larkspur.build_demo import RUN
from forgeflow.larkspur.contract import FIELDS
from forgeflow.larkspur.discovery import discover
from forgeflow.larkspur.field import FieldDesk, FieldPantry, update
from forgeflow.larkspur.field_rules import field_candidate
from forgeflow.larkspur.mold import fingerprint
from forgeflow.larkspur.services import PantryServices
from forgeflow.larkspur.workflow_demo import Kitchen, NOW, WEEK
from forgeflow.sim.factory import Harness
from forgeflow.sim.gateway import Fault, Services, WORLD_URL
from forgeflow.sim.journal import Journal
from forgeflow.sim.products import Build


class Recovery(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db = Journal(Path(self.enterContext(TemporaryDirectory())))
        self.addCleanup(self.db.close)
        self.team = PantryTeam(self.db)
        self.team.router = Reviewer()
        self.k = Kitchen()

    async def collect(self):
        await discover(self.team, "b", "Build", "1.0.0", synthetic=True, field=True)
        return await field_candidate(self.team, "b", synthetic=True)

    async def desk(self):
        candidate = await self.collect()
        policy = candidate.policy()
        self.db.put(RUN, "pantry_route", "active", {"policy_hash": fingerprint(policy.model_dump())})
        app = self.k.desk(self.db, run=RUN).svc
        app.role = "app"
        return FieldDesk(PantryServices(app), policy, asyncio.Lock(), candidate.controls)

    async def test_answers_and_approval_change(self):
        c = await self.collect()
        self.assertEqual(len(self.team.asked), 9)
        self.assertEqual(c.controls["enabled"], ["address", "missing", "pause", "report", "skip", "spoiled", "swap"])
        self.assertEqual(c.values["complaint_hours"], 168)
        self.assertEqual(c.values["signature"], "The Larkspur Pantry team")
        self.assertTrue(c.controls["pantry"]["office"])
        self.assertEqual(c.values["approval_limit"], 30000)
        build = Build("Larkspur Pantry", LIMIT.replace("300", "175"), NOW, "1.1.0", True, "change")
        self.assertEqual(update(c, build).policy().approval_limit, 17500)

    async def test_cancelled_call_not_success(self):
        svc = self.k.desk(self.db).svc
        seen = asyncio.Event()
        async def blocked(*_):
            seen.set()
            await asyncio.Future()
        self.k.call_tool = blocked
        job = asyncio.create_task(svc.call("kitchen_get_cutoffs"))
        await seen.wait()
        job.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await job
        row = self.db.db.execute("SELECT value FROM evidence WHERE kind='service'").fetchone()
        self.assertEqual(json.loads(row[0])["code"], "cancelled")

    async def test_reconnect_then_slow_reply_one_publication(self):
        team = self.team
        team.schemas = {k: {"required": fields.split()} for k, fields in FIELDS.items()}
        team.schemas.update(view={}, ask_person={})
        catalog = Services(None, self.db, RUN, "factory")
        catalog.schemas = team.schemas
        team.check_contract = catalog.check_contract
        read = team.call
        calls, asked = [], []
        async def factory_call(tool, **args):
            if tool == "mark_build_complete":
                calls.append(tool)
                return {"version": args["release"]["version"], "order_id": args["order_id"]}
            if tool == "ask_person":
                asked.append(args["question"])
                if len(asked) == 1:
                    raise httpx.ReadTimeout("interrupted")
                if len(asked) == 3:
                    await asyncio.sleep(4.1)
            return await read(tool, **args)
        team.call = factory_call

        @asynccontextmanager
        async def connect(world, run, role):
            calls.append(role)
            yield team

        h = Harness(self.db, "larkspur", field=True, router=team.router)
        h.services = connect
        order = dict(order_id="b", run_id=RUN, kind="new_product", client_name="Larkspur Pantry",
                     product_id="pid", request_text="Build", virtual_now=NOW,
                     world=dict(mcp_url=WORLD_URL, factory_token="test-F", app_token="test-A"))
        self.assertTrue((await h.submit(order, relay_run=RUN))["accepted"])
        await asyncio.gather(*h.jobs)
        self.assertEqual(calls, ["factory"]*3 + ["mark_build_complete"])
        self.assertEqual(len(asked), len(set(asked)))
        route = self.db.get(RUN, "pantry_route", "active")
        self.assertIn("missing", route["candidate"]["controls"]["enabled"])
        self.assertTrue(route["candidate"]["controls"]["pantry"]["office"])

    async def test_photo_required_even_if_credit_requested(self):
        desk = await self.desk()
        for ticket, photo, state in (("a", False, "held"), ("b", True, "solved")):
            p = self.k.add(ticket, "Spoiled soup" + ("" if photo else ", credit please"), delivered=True)
            self.k.tickets[ticket]["ticket"]["photo"] = photo
            self.assertEqual(await desk.handle("ticket.created", p, NOW), state)
        self.assertIn("photo", self.k.tickets["a"]["ticket"]["replies"][0])
        self.assertEqual(self.k.effects["payments_issue_credit"], 1)
        self.assertEqual(self.k.effects["payments_refund"], 0)

    async def test_duplicate_claim_and_threshold(self):
        desk = await self.desk()
        p = self.k.add("one", "Missing soup", delivered=True, amount=29999)
        self.assertEqual(await desk.handle("ticket.created", p, NOW), "settling")
        other = dict(p, ticket_id="two")
        self.k.add("two", "My soup was missing.", delivered=True)
        self.k.tickets["two"]["ticket"].update(other)
        for _ in range(2):
            await desk.handle("ticket.created", other, NOW)
        self.assertEqual(self.k.effects["helpdesk_merge"], 1)
        self.assertEqual(self.k.tickets["two"]["ticket"]["merged_into"], "one")
        p = self.k.add("three", "Missing soup", delivered=True, amount=30000)
        self.assertEqual(await desk.handle("ticket.created", p, NOW), "waiting")
        self.assertEqual(self.k.effects["payments_refund"], 1)

    async def test_office_requires_both_reviews(self):
        desk = await self.desk()
        p = self.k.add("x", "Missing soup", delivered=True, amount=30000)
        self.k.tickets["x"]["ticket"]["customer"] = "office-x"
        self.k.orders[p["order_id"]]["customer"] = "office-x"
        self.assertEqual(await desk.handle("ticket.created", p, NOW), "waiting")
        event = self.k.decide("approved")
        with self.assertRaisesRegex(Fault, "event_mismatch"):
            await desk.event("approval.decided", event)
        self.k.approvals["a0"]["by"] = event["by"] = "Tomás"
        for _ in range(2):
            self.assertEqual(await desk.event("approval.decided", event), "waiting")
        self.assertEqual(self.k.effects["payments_refund"], 0)
        approved = self.k.decide("approved", "a1")
        for _ in range(2):
            await desk.event("approval.decided", approved)
        self.assertEqual(self.k.effects["payments_refund"], 1)

    async def test_irish_cutoffs_and_report(self):
        desk = await self.desk()
        self.k.cutoff = dict(week=WEEK, day=7, time="18:00", timezone="Europe/Dublin")
        for idx, when, target in (("a", "2026-12-13T17:59Z", WEEK), ("b", NOW,"2026-W52")):
            p = self.k.add(idx, "Skip "+WEEK)
            self.k.orders[p["order_id"]]["delivery_day"] = "Tuesday"
            self.assertEqual(await desk.handle("ticket.created", p, when), "solved")
            self.assertEqual(self.k.subs["sub-"+idx]["week"], target)
        args = FieldPantry.normalize(dict(kind="schedule.packing_report", payload={},
                                         virtual_now="2026-12-21T09:00Z"), previous_week=True)
        for _ in range(2):
            await desk.handle(args["kind"], args["payload"], args["virtual_now"])
        self.assertEqual(len(self.k.reports), 1)
        self.assertIn("Tuesday • skips=1", self.k.reports[0])
        self.assertIn(WEEK, self.k.reports[0])

    async def test_allergen_refusal(self):
        desk = await self.desk()
        self.k.cutoff.update(day=2, time="18:00")
        p = self.k.add("s", "Swap to cream")
        self.k.orders[p["order_id"]]["delivery_day"] = "Thursday"
        self.assertEqual(await desk.handle("ticket.created", p, NOW), "declined")
        self.assertEqual(self.k.effects["subscription_swap"], 0)
        self.assertIn("allergen", self.k.tickets["s"]["ticket"]["replies"][0])

    async def test_model_veto_remains_binding(self):
        self.team.router = Reviewer(["missing"])
        desk = await self.desk()
        p = self.k.add("s", "Missing soup", delivered=True)
        self.assertEqual(await desk.handle("ticket.created", p, NOW), "held")
        self.assertEqual(self.k.effects["payments_refund"], 0)

    async def test_unknown_money_rule_disables_both_remedies(self):
        self.team.answers["approval"] = LIMIT + " Except on Fridays."
        result = await self.collect()
        self.assertFalse({"missing", "spoiled"}.intersection(result.controls["enabled"]))
        self.assertIn("report", result.controls["enabled"])

    async def test_reply_saved_under_other_question(self):
        self.team.answers["missing_amount"], self.team.answers["approval"] = (
            self.team.answers["approval"], self.team.answers["missing_amount"]
        )
        result = await self.collect()
        self.assertIn("missing", result.controls["enabled"])
        self.assertEqual(result.policy().approval_limit, 30000)
        self.assertEqual(result.sources["missing"][0]["topic"], "approval")

    async def test_rejected_office_claim_cannot_pay(self):
        desk = await self.desk()
        p = self.k.add("r", "Missing soup", delivered=True, office=True)
        self.assertEqual(await desk.handle("ticket.created", p, NOW), "waiting")
        event = self.k.decide("rejected")
        self.k.approvals["a0"]["by"] = event["by"] = "tomas"
        self.assertEqual(await desk.event("approval.decided", event), "declined")
        with self.assertRaisesRegex(Fault, "contradictory_event"):
            await desk.event("approval.decided", dict(event, decision="approved"))
        self.assertEqual(self.k.effects["payments_refund"], 0)

    async def test_wrong_kitchen_cutoff_blocks_skip(self):
        desk = await self.desk()
        p = self.k.add("x", "Skip "+WEEK)
        self.k.orders[p["order_id"]]["delivery_day"] = "Tuesday"
        self.assertEqual(await desk.handle("ticket.created", p, NOW), "held")
        self.assertEqual(self.k.effects["subscription_skip"], 0)

    async def test_exact_cutoff_held_until_clarified(self):
        desk = await self.desk()
        self.k.cutoff.update(day=7, time="18:00")
        p = self.k.add("x", "Skip "+WEEK)
        self.k.orders[p["order_id"]]["delivery_day"] = "Tuesday"
        self.assertEqual(await desk.handle("ticket.created", p, "2026-12-13T18:00Z"), "held")
        self.assertEqual(self.k.effects["subscription_skip"], 0)

    async def test_report_crosses_iso_year(self):
        job = dict(kind="schedule.packing_report", payload={}, virtual_now="2027-01-04T09:00Z")
        self.assertEqual(FieldPantry.normalize(job, previous_week=True)["payload"]["week"], "2026-W53")
        job["payload"]["week"] = "2027-W01"
        with self.assertRaisesRegex(Fault, "wrong_report_week"):
            FieldPantry.normalize(job, previous_week=True)
