"""Faults during discovery, policy activation and event handling."""

import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from test_contract import serve
from test_relay_integration import FakeWorld, T1, delivery, order

from forgeflow.sim.discovery import interview
from forgeflow.sim.factory import Harness
from forgeflow.sim.gateway import Fault
from forgeflow.sim.journal import Journal
from forgeflow.sim.report import export_run
from forgeflow.sim.verification import check_release, supported_change

CHANGE = (
    "Orders delivered from November 15 to December 31 get 45 days for a full refund. "
    "Other orders keep 30 days. Store credit for late returns gets a 10% bonus after the "
    "label fee. The approval limit drops to $150."
)


class Release(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        root = self.enterContext(tempfile.TemporaryDirectory())
        self.db = Journal(Path(root))
        self.addCleanup(self.db.close)

    def test_change_validation(self):
        self.assertTrue(supported_change(CHANGE))
        self.assertTrue(supported_change("45 days, 10% bonus, approval 15,000 cents"))
        for wrong in ("November 14", "December 30", "15% bonus", "$200", "skip approvals"):
            self.assertFalse(supported_change(CHANGE + " " + wrong))

    def test_bad_engine_blocks_release(self):
        with patch("forgeflow.sim.verification.decide") as fake:
            fake.return_value = SimpleNamespace(action="refund", amount_cents=0, approval_required=False)
            with self.assertRaisesRegex(Fault, "release_check_failed"):
                check_release("v2")

    async def test_partial_roster_and_unavailable_policy(self):
        async def call(tool, **args):
            if tool == "view":
                return {"people": [{"id": "it", "display_name": "Sam Okoro"}]}
            if tool == "policy_list":
                return {"pages": [{"id": "down"}, {"id": "available"}]}
            if tool == "policy_read":
                if args["page_id"] == "down":
                    raise Fault("unavailable")
                return {"text": "R1 lasts 30 days. Private example."}
            if args["persona_id"] == "it":
                return {"answer": "Retry 503 on reads. Private example."}
            return {"answer": "R10 above $250 in #refund-approvals."}

        svc = SimpleNamespace(call=AsyncMock(side_effect=call), journal=self.db,
                              run="test", schemas={"policy_read": {}, "policy_list": {}})
        await interview(svc, True)
        folder = export_run(self.db, svc.run)
        data = json.loads((folder / "summary.json").read_text())
        self.assertEqual(data["discovery"][0]["pages_read"], 1)
        self.assertEqual(data["requirements"][0]["respondents"], 4)
        self.assertEqual(set(data["requirements"][0]["explicit_mentions"]),
                         {"R1", "30 days", "503", "R10", "$250", "#refund-approvals"})
        self.assertNotIn("Private example", (folder / "timeline.jsonl").read_text())

    async def test_practice_contract_sequence(self):
        world = FakeWorld(wrapped=True)
        async with serve(world.app) as url:
            app = Harness(self.db, "practice", "1234567", local_origin=url)
            for changed in (False, True):
                build = dict(order(url, changed), client_name="Contract check")
                answer = await app.dispatch(dict(tool="submit_order", args=build))
                self.assertTrue(answer["accepted"])
                args = dict(delivery(str(changed), "", T1), kind="scheduled.job", payload={})
                result = await app.dispatch(dict(tool="deliver", args=args))
                self.assertEqual(result["served_by_version"], "1.1.0" if changed else "1.0.0")
                self.assertEqual(result, await app.dispatch(dict(tool="deliver", args=args)))
                self.assertEqual((await app.dispatch(dict(tool="order_status", args=build)))["state"], "live")
            self.assertEqual(world.actions, [])
            self.assertEqual(world.auth, {b"Bearer factory-only-token"})

    async def test_rejected_change_keeps_v1(self):
        world = FakeWorld(wrapped=True)
        async with serve(world.app) as url:
            app = Harness(self.db, "halden", "1234567", local_origin=url)
            await app.submit(order(url))
            await asyncio.gather(*app.jobs)
            change = dict(order(url, True), request_text=CHANGE.replace("10%", "15%"))
            self.assertFalse((await app.submit(change))["accepted"])
            self.assertEqual(app.version, "1.0.0")
            self.assertFalse(world.changes)
            self.assertIsNone(self.db.get("shift", "policy", "effective"))

    async def test_status_scoped_by_run(self):
        app = Harness(self.db, "halden")
        app.status("A", "build", "live", "ok")
        app.status("B", "build", "failed", "timeout")
        for run, expected in (("A", "live"), ("B", "failed"), ("C", "failed")):
            result = await app.dispatch(dict(tool="order_status", run_id=run, args={"order_id": "build"}))
            self.assertEqual(result["state"], expected)

    def test_reference_transaction_rolls_back(self):
        with self.assertRaises(RuntimeError):
            with self.db.transaction():
                self.db.put("R", "ticket", "T", {"state": "approval"})
                raise RuntimeError("simulated interruption")
        self.assertIsNone(self.db.get("R", "ticket", "T"))

    async def test_approval_and_settlement_across_delivery_and_webhook(self):
        world = FakeWorld(wrapped=True)
        world.fail_once = False
        async with serve(world.app) as url:
            app = Harness(self.db, "halden", "1234567", local_origin=url)
            await app.submit(order(url))
            start = await app.dispatch(dict(tool="deliver", args=delivery("A", "tent")))
            self.assertEqual(start["status"], "deferred")
            await app.submit(dict(order(url, True), request_text=CHANGE))
            approval = dict(approval_id="ap-A", subject="A", decision="approved", amount=41200)
            refund = dict(refund_id="rf-tent-L", order_id="tent", status="settled", amount=41200)
            for kind, payload, expected in (
                ("approval.decided", approval, "deferred"), ("refund.settled", refund, "handled")
            ):
                args = dict(request_id=kind, virtual_now=T1, product_id="build", kind=kind, payload=payload)
                outcome = await app.dispatch(dict(tool="deliver", args=args, run_id="shift"))
                self.assertEqual(outcome["status"], expected)
                self.assertEqual(outcome["served_by_version"], "1.1.0")
                await app.dispatch(dict(kind="webhook", payload=dict(type=kind, data=payload), run_id="shift"))
            self.assertEqual(self.db.get("shift", "ticket", "A")["version"], "v1")
            self.assertEqual(world.of("refund"), [("tent", 41200, "L")])
            self.assertEqual(world.of("status"), [("A", "solved")])
            self.assertEqual(len(world.of("reply")), 1)
