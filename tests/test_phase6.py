"""Regression cases reconstructed from the debrief and redacted local evidence."""

import asyncio
import json
import os
import tempfile
import unittest
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from test_phase5_examples import NOW, Ledger
from test_relay_integration import delivery, hook

from forgeflow.sim.discovery import QUESTIONS, contacts, interview
from forgeflow.sim.factory import Harness
from forgeflow.sim.gateway import Fault
from forgeflow.sim.intent import interpret
from forgeflow.sim.journal import Journal
from forgeflow.sim.report import export_run
from forgeflow.sim.shift import Shift


def response(data):
    return SimpleNamespace(isError=False, content=[], structuredContent=data)


class Run3Tests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {"FORGEFLOW_USE_GROQ": "0"}))
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.db = Journal(Path(folder))
        self.addCleanup(self.db.close)
        self.world = Ledger(self.db)
        self.shift = Shift(self.world.svc)
        self.real_call = self.world.call_tool
        self.world.call_tool = self.wrapped
        self.errors = {}
        self.reads = 0
        self.unavailable = 0

    async def wrapped(self, name, args):
        if name == "helpdesk_get_ticket":
            self.reads += 1
            if self.reads <= self.unavailable:
                return response({"data": {"status": "unavailable", "response": {
                    "error": "service_unavailable", "status": 503}}})
        if name in self.errors:
            self.world.calls.append((name, args))
            return response(self.errors[name])
        raw = await self.real_call(name, args)
        return response({"data": {"status": "ok", "response": raw.structuredContent["result"]}})

    async def send(self):
        return await self.shift.ticket({"ticket_id": "T", "order_id": "O"}, NOW)

    async def defect(self, message):
        self.world.load(message, 7000)
        # Simulate a model inferring injury risk solely from damage.
        os.environ["FORGEFLOW_USE_GROQ"] = "1"
        guess = interpret(message).model_copy(update={"safety": True})
        with patch("forgeflow.sim.intent.request_intent", return_value=(guess, 600)):
            case = await self.send()
        self.assertEqual(case["decision"]["action"], "replacement")
        self.assertEqual(case["final"], "solved")
        self.assertEqual(len(self.world.writes("payments_replacement")), 1)
        self.assertTrue(self.world.writes("payments_label")[0]["free"])
        self.assertFalse(self.world.writes("payments_refund"))

    async def test_shoe_split_in_normal_use(self):
        await self.defect("The sole of my walking shoes split along the edge after normal hiking.")

    async def test_bent_on_arrival(self):
        await self.defect("The tent stakes arrived bent. Half of them are unusable.")

    async def test_outage_longer_than_six_attempts(self):
        self.world.load("Returning an unused jacket.", 9000)
        self.unavailable = 9
        with patch("forgeflow.sim.gateway.asyncio.sleep", new_callable=AsyncMock) as wait:
            case = await self.send()
        self.assertEqual(case["state"], "settling")
        self.assertEqual(self.reads, 10)
        self.assertGreaterEqual(sum(c.args[0] for c in wait.call_args_list), 16)
        self.assertEqual([a["amount"] for a in self.world.writes("payments_refund")], [8200])

    async def test_nested_stock_error_and_settlement(self):
        self.world.load("My socks got a hole on the first walk.", 3000, final_sale=True)
        self.errors["payments_replacement"] = {
            "data": {"status": "error", "response": {"error": "out_of_stock"}}}
        case = await self.send()
        self.assertEqual(case["state"], "settling")
        self.assertFalse(self.world.writes("helpdesk_reply"))
        await self.send()
        for ref, amount in (("RSHIP", 695), ("RL1", 3000), ("RL1", 3000)):
            case = await self.shift.notify("refund.settled", {
                "order_id": "O", "refund_id": ref, "status": "settled", "amount": amount})
        self.assertEqual(case["final"], "solved")
        refunds = self.world.writes("payments_refund")
        self.assertEqual([(a["line_id"], a["amount"]) for a in refunds], [("L1", 3000), ("SHIP", 695)])
        self.assertEqual(len(self.world.writes("payments_replacement")), 1)
        self.assertEqual(len(self.world.writes("helpdesk_reply")), 1)

    async def test_out_of_stock_cannot_bypass_approval(self):
        self.world.load("A seam split along the side.", 20000)
        self.db.put("shift", "policy", "effective", NOW)
        self.errors["payments_replacement"] = {
            "status": "error", "result": {"error": "out_of_stock"}}
        case = await self.send()
        self.assertEqual(case["state"], "approval")
        self.assertEqual(self.world.writes("teamchat_request_approval")[0]["amount"], 20695)
        self.assertFalse(self.world.writes("payments_refund"))
        self.assertFalse(self.world.writes("payments_label"))

    async def test_no_refund_when_stock_is_uncertain(self):
        self.world.load("Broken zipper.", 6000)
        self.errors["payments_replacement"] = {
            "status": "error", "message": "Cannot tell if out_of_stock", "result": {"ok": False}}
        with self.assertRaises(Fault):
            await self.send()
        self.assertFalse(self.world.writes("payments_refund"))

    async def test_still_escalate_a_real_incident(self):
        for text in ("The sole split along the seam. I fell and sprained my ankle.",
                     "The tent poles arrived bent. One punctured my hand.",
                     "It arrived bent. My attorney is involved."):
            with self.subTest(text=text):
                result = interpret(text)
                self.assertTrue(result.safety or result.legal)

    async def test_never_mark_persistent_outage_solved(self):
        self.world.load("Return unused item.")
        self.unavailable = 100
        with patch("forgeflow.sim.gateway.asyncio.sleep", new_callable=AsyncMock):
            with self.assertRaisesRegex(Fault, "unavailable"):
                await self.send()
        self.assertLessEqual(self.reads, 14)
        self.assertFalse(self.world.writes("payments_refund"))
        self.assertFalse(self.world.writes("helpdesk_set_status"))

    async def test_interviews_split_competing_topics(self):
        async def call(tool, **args):
            if tool == "view":
                return {"people": [{"id": p} for p in ("rosa", "tomas", "ivy", "sam")]}
            if tool == "policy_list":
                return {"pages": [{"id": "policy"}]}
            if tool == "policy_read":
                return {"text": "R1 R7 R8 R9 R12"}
            q = args["question"].lower()
            for role, keyword, answer in (
                ("ivy", "missing", "R7 Incomplete parts"),
                ("ivy", "gift", "R8 Credit only"),
                ("ivy", "order number", "R9 Identify order"),
                ("ivy", "kit", "R12 Weighted by list price"),
                ("tomas", "cap", "R6 Cap"),
                ("tomas", "original payment", "Use original payment method"),
                ("sam", "approval.decided", "approval.decided can arrive twice"),
            ):
                if args["persona_id"] == role and keyword in q:
                    return {"reply": answer}
            return {"reply": "Ask me about my work."}

        svc = SimpleNamespace(journal=self.db, run="test", call=AsyncMock(side_effect=call),
                              schemas={"policy_list": {}, "policy_read": {}})
        await interview(svc, True)
        folder = export_run(self.db, svc.run)
        report = json.loads((folder / "summary.json").read_text())
        details = report["requirements"][0]
        self.assertTrue({"R7", "R8", "R9", "R12", "original payment method", "approval.decided"}
                        <= set(details.get("interview_mentions", [])))
        self.assertNotIn("R1", details["interview_mentions"])
        self.assertIn("R1", details["page_mentions"])
        self.assertLessEqual(report["discovery"][0]["questions"], 30)

    async def test_slow_read_does_not_block_unrelated_settlement(self):
        self.world.load("Returning unused jacket.", 9000)
        await self.send()
        app = Harness(self.db, "halden")
        app.run, app.product, app.world = "shift", "build", {"test": True}
        reading, release = asyncio.Event(), asyncio.Event()

        @asynccontextmanager
        async def services(*args):
            yield self.world.svc

        app.services = services

        async def delayed(name, args):
            if name == "helpdesk_get_ticket" and args["ticket_id"] == "next":
                reading.set()
                await release.wait()
                return response({"ticket": {"id": "next", "customer": "C"}, "text": "I was hurt."})
            return await self.wrapped(name, args)

        self.world.call_tool = delayed
        slow = asyncio.create_task(app.dispatch(dict(tool="deliver", args=delivery("next", "other", NOW))))
        try:
            await asyncio.wait_for(reading.wait(), timeout=2)
            event = hook("refund.settled", order_id="O", refund_id="RL1", status="settled", amount=8200)
            self.assertTrue((await asyncio.wait_for(app.dispatch(event), timeout=1))["received"])
        finally:
            release.set()
            await slow
        self.assertEqual(self.db.get("shift", "ticket", "T")["final"], "solved")

    def test_full_contact_plan_fits_budget(self):
        people = [{"id": p, "suggested_questions": ["Q1", "Q2", "Q3"]} for p in QUESTIONS]
        plan = contacts({"people": people}, True)
        self.assertLessEqual(sum(map(len, plan.values())), 30)
        for role, prompts in QUESTIONS.items():
            self.assertTrue(set(prompts) <= set(plan[role]))

    async def test_failure_before_ticket_creation_appears_in_export(self):
        app = Harness(self.db, "halden")
        app.run, app.product, app.world = "shift", "build", {"test": True}
        self.world.load("Returning a jacket.")
        self.unavailable = 100

        @asynccontextmanager
        async def services(*args):
            yield self.world.svc

        app.services = services
        with patch("forgeflow.sim.gateway.asyncio.sleep", new_callable=AsyncMock):
            with self.assertRaisesRegex(Fault, "unavailable"):
                await app.dispatch(dict(tool="deliver", args=delivery("T", "O", NOW)))
        folder = export_run(self.db, "shift")
        report = json.loads((folder / "summary.json").read_text())
        self.assertEqual(report["failures"], [
            {"request_id": "T", "ticket": "T", "code": "unavailable", "version": "1.0.0"}
        ])
        self.assertEqual(report["tickets"], 0)
        self.assertNotIn("Returning a jacket", (folder / "timeline.jsonl").read_text())

    async def test_replayed_stock_failure_never_issues_second_payment(self):
        self.world.load("A seam split along the side.", 4500)
        self.errors["payments_replacement"] = {
            "data": {"status": "error", "response": {"error": {"code": "out_of_stock"}}}}
        guard = asyncio.Lock()
        payload = {"ticket_id": "T", "order_id": "O"}
        await asyncio.gather(*(self.shift.ticket(payload, NOW, write_lock=guard) for _ in range(2)))
        self.assertEqual(len(self.world.writes("payments_replacement")), 1)
        self.assertEqual(len(self.world.writes("payments_label")), 1)
        self.assertEqual(len(self.world.writes("payments_refund")), 2)

    async def test_conflicting_replacement_receipt_never_refunds(self):
        self.world.load("The strap broke.", 4500)
        self.errors["payments_replacement"] = {
            "status": "error", "response": {"error": "out_of_stock", "replacement_id": "already-issued"}}
        with self.assertRaises(Fault):
            await self.send()
        self.assertFalse(self.world.writes("payments_refund"))

    async def test_read_timeout_budget_stops_retries(self):
        self.world.load("Return unused item.")
        self.unavailable = 100
        ticks = iter((0, 0, 8, 8, 9, 17, 17, 18, 25, 25))
        with patch("forgeflow.sim.gateway.monotonic", side_effect=lambda: next(ticks, 27)), patch(
            "forgeflow.sim.gateway.asyncio.sleep", new_callable=AsyncMock
        ):
            with self.assertRaises(Fault):
                await self.send()
        self.assertEqual(self.reads, 3)
        self.assertFalse(self.world.writes("payments_refund"))
