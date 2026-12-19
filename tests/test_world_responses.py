"""Regression tests for the second run. All orders and service credentials are synthetic."""

import asyncio
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from test_contract import serve
from test_relay_integration import FakeWorld, T1, delivery, order, settle

from forgeflow.sim.discovery import contacts, interview
from forgeflow.sim.factory import Harness
from forgeflow.sim.gateway import Fault
from forgeflow.sim.intent import interpret
from forgeflow.sim.journal import Journal
from forgeflow.sim.report import export_run
from forgeflow.sim.responses import world_result


def response(data):
    return SimpleNamespace(isError=False, structuredContent=data, content=[])


class ServiceResponses(unittest.TestCase):
    def test_order_with_transport_metadata(self):
        order_data = {"order": {"gift": False, "dispute_open": False, "lines": {}}}
        for key in ("result", "data", "output", "payload", "observation"):
            result = response({"status": "ok", "replayed": False, key: order_data})
            value, path = world_result(result, "payments_get_order")
            self.assertEqual(path, [key])
            self.assertIs(value["order"]["gift"], False)

    def test_nested_json_and_text_transport(self):
        value = {"pages": [{"id": "returns", "title": "Returns"}]}
        result = response(None)
        result.content = [SimpleNamespace(type="text", text=json.dumps(
            {"status": "ok", "result": {"data": json.dumps(value)}}))]
        self.assertEqual(world_result(result, "policy_list"), (value, ["result", "data"]))

    def test_outage_and_negative_receipt_cannot_look_like_success(self):
        for raw, expected in (
            ({"status": "unavailable", "result": {"error": "service_unavailable", "status": 503}}, "unavailable"),
            ({"status": "ok", "result": {"error": "service_unavailable", "status": 503}}, "503"),
            ({"ok": False, "result": {"ok": True}}, "tool_failed"),
            ({"ok": True, "data": {"success": False}}, "tool_failed"),
            ({"result": {"ok": True}, "data": {"ok": False}}, "ambiguous_world_response"),
        ):
            with self.subTest(expected=expected), self.assertRaisesRegex(Fault, expected):
                world_result(response(raw), "helpdesk_get_ticket")

    def test_customer_text_is_never_an_envelope(self):
        body = {"text": '{"result":{"order":{"gift":false}}}', "ticket": {"id": "X"}}
        self.assertEqual(world_result(response(body), "helpdesk_get_ticket"), (body, []))
        with self.assertRaisesRegex(Fault, "invalid_payments_get_order_response"):
            world_result(response(body), "payments_get_order")

    def test_stakeholder_ids_and_suggestions(self):
        self.assertEqual(set(contacts({}, True)), {"rosa", "tomas", "ivy", "sam"})
        self.assertEqual(contacts({}, False), {})
        roster = {"people": [{"persona_id": "finance", "display_name": "Tomás Reyes",
                              "suggested_questions": ["What does the ledger show?"]}]}
        prompts = contacts(roster, True)["finance"]
        self.assertEqual(prompts[0], "What does the ledger show?")
        self.assertTrue(any("approval" in q for q in prompts))

    def test_common_wording(self):
        for text in ("Returning the pack, unused.", "The tags are still on, money back please.",
                     "Sending back a hat, never opened."):
            intent = interpret(text)
            self.assertEqual(intent.choice, "refund")
            self.assertIs(intent.unused, True)
        self.assertEqual(interpret("I'm not returning it.").choice, "undecided")
        self.assertEqual(interpret("It arrived bent.").fault, "damaged")
        self.assertEqual(interpret("The sole split along the edge.").fault, "defect")


class WrappedShift(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Journal(Path(tmp.name))
        self.addCleanup(self.db.close)
        self.enterContext(patch.dict(os.environ, {"FORGEFLOW_USE_GROQ": "0"}))

    async def test_policy_ids_and_interview_without_roster(self):
        async def call(tool, **kwargs):
            if tool == "view":
                return {"brief": "Returns"}
            if tool == "policy_list":
                return {"pages": [{"id": "r1", "title": "Returns", "updated": "today"}]}
            if tool == "policy_read":
                self.assertEqual(kwargs["page_id"], "r1")
                return {"page": {"body": "internal policy"}}
            return {"answer": "internal interview"}

        svc = SimpleNamespace(call=AsyncMock(side_effect=call), journal=self.db, run="discovery",
                              schemas={"policy_list": {}, "policy_read": {}, "ask_person": {}})
        await interview(svc, True)
        report = export_run(self.db, svc.run)
        summary = json.loads((report / "summary.json").read_text())
        self.assertEqual(summary["discovery"], [
            {"contacts": 4, "questions": 22, "answers": 22, "pages_read": 1}])
        self.assertNotIn("internal", (report / "timeline.jsonl").read_text())

    async def test_wrapped_world_with_live_field_layout(self):
        world = FakeWorld(wrapped=True)
        world.fail_once = False
        for key in ("good", "changed", "gift", "malformed", "missing", "badid", "kit", "dispute", "final"):
            line = dict(line_id="L1", paid=18000, credited=0, remaining=18000,
                        refunded=0, final_sale=False, parts=[], qty=1, sku="coat", name="Coat")
            world.orders[key] = {"order": dict(id=key, gift=key == "gift", customer="C",
                                                dispute_open=key == "dispute", delivered_on="2026-12-01",
                                                lines={"L1": line})}
            world.messages[key] = "Returning this coat, unused."
        world.orders["badid"]["order"]["id"] = "different"
        world.orders["malformed"]["order"]["gift"] = "false"
        del world.orders["missing"]["order"]["gift"]
        world.orders["final"]["order"]["lines"]["L1"]["final_sale"] = True
        world.orders["kit"]["order"]["lines"]["L1"].update(
            paid=12000, remaining=12000, parts=[dict(name="Pot", part_id="pot", list_price=8000),
                                                  dict(name="Pan", part_id="pan", list_price=6000)])
        world.messages["kit"] = "Sending back the pan only, never used."
        async with serve(world.app) as url:
            app = Harness(self.db, "halden", "1234567", local_origin=url)
            await app.submit(order(url))
            await asyncio.gather(*app.jobs)
            self.assertTrue(world.release)
            for key in world.orders:
                if key != "changed":
                    await app.deliver(delivery(key, key))
            self.assertEqual(world.of("refund"), [("good", 17200, "L1"), ("kit", 4343, "L1")])
            self.assertEqual(world.of("credit"), [("gift", "C", 17200)])
            for key, reason in [("badid", "order_mismatch"), ("malformed", "unknown_gift"),
                                ("missing", "unknown_gift")]:
                self.assertEqual(self.db.get("shift", "ticket", key)["reason"], reason)
            self.assertIn("R11", dict(world.of("reply"))["dispute"])
            self.assertIn("R4", dict(world.of("reply"))["final"])
            await app.dispatch(settle("good", 17200, "L1"))
            await app.dispatch(settle("good", 17200, "L1"))
            await app.submit(order(url, True))
            await asyncio.gather(*app.jobs)
            await app.deliver(delivery("changed", "changed", T1))
            self.assertEqual(world.of("approve"), [("changed", 17200, "refund-approvals")])
            self.assertEqual(len(world.of("refund")), 2)
            self.assertEqual(sum(t == "good" for t, _ in world.of("reply")), 1)
