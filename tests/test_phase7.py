"""Simulate lost acknowledgements and delayed deliveries without credentials."""

import asyncio
import tempfile
import unittest
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx
from test_relay_integration import delivery, order

from forgeflow.larkspur.contract import FIELDS, local_time, verify_catalog, work_id
from forgeflow.sim.factory import Harness
from forgeflow.sim.gateway import Fault, Services
from forgeflow.sim.journal import Journal
from forgeflow.sim.products import PRODUCTS
from forgeflow.sim.publish import Release, publish
from forgeflow.sim.report import export_run


class Offline(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db = Journal(Path(self.enterContext(tempfile.TemporaryDirectory())))
        self.addCleanup(self.db.close)
        self.svc = SimpleNamespace(call=AsyncMock(), journal=self.db, run="shift")
        self.opened = 0
        self.app = Harness(self.db, "halden", "1234567", local_origin="http://localhost")
        self.app.services = self.connect
        self.app.adapter.prepare = AsyncMock()
        self.app.adapter.handle = AsyncMock(return_value=("handled", "local"))
        self.enterContext(patch("forgeflow.sim.publish.asyncio.sleep", new_callable=AsyncMock))

    @asynccontextmanager
    async def connect(self, *args):
        self.opened += 1
        yield self.svc

    async def submit(self, change=False):
        args = order("http://localhost", change)
        result = await self.app.submit(args)
        self.assertTrue(result["accepted"])
        await asyncio.gather(*self.app.jobs)
        return await self.app.dispatch(dict(tool="order_status", args=args))

    async def test_lost_reply_reconnects_without_rebuilding(self):
        self.svc.call.side_effect = [httpx.ReadTimeout("lost"),
                                    {"version": "1.0.0", "order_id": "build", "repeat": True}]
        self.assertEqual((await self.submit())["state"], "live")
        self.assertEqual(self.opened, 3)
        self.assertEqual(*self.svc.call.await_args_list)
        await self.submit()
        self.app.adapter.prepare.assert_awaited_once()
        self.assertEqual(self.svc.call.await_count, 2)

    async def test_lost_all_receipts_then_matching_traffic_and_replay(self):
        self.svc.call.side_effect = ExceptionGroup("connection", [httpx.ReadTimeout("lost")])
        self.assertEqual((await self.submit())["state"], "deploying")
        self.assertIsNone(self.app.world)
        args = delivery("T", "O")
        item = dict(tool="deliver", args=args, run_id="shift")
        for bad in (dict(item, run_id="R2"), dict(item, run_id=None),
                    dict(item, args=dict(args, product_id="unrelated"))):
            with self.assertRaisesRegex(Fault, "unknown_delivery_run"):
                await self.app.dispatch(bad)
        self.app.adapter.handle.assert_not_awaited()
        first = await self.app.dispatch(item)
        self.assertEqual(first["status"], "handled")
        self.assertEqual(first, await self.app.dispatch(item))
        await self.app.dispatch(dict(item, args=dict(args, request_id="new-id")))
        self.app.adapter.handle.assert_awaited_once()
        timeline = (export_run(self.db, "shift") / "timeline.jsonl").read_text()
        self.assertIn("matching_delivery", timeline)
        self.assertNotIn("live-only-token", timeline)

    async def test_retry_after_change_keeps_original_policy_clock(self):
        from forgeflow.sim.journal import key
        from forgeflow.sim.shift import Shift
        from forgeflow.sim.intake import clock

        self.svc.call.side_effect = [{"version": "1.0.0"}, {"version": "1.1.0"}]
        await self.submit()
        args = delivery("T", "O")
        self.app.adapter.handle.side_effect = [Fault("timeout"), ("handled", "ok")]
        with self.assertRaisesRegex(Fault, "timeout"):
            await self.app.deliver(args)
        await self.submit(True)
        self.assertEqual(self.app.version, "1.1.0")
        again = dict(args, request_id="second")
        self.assertEqual((await self.app.deliver(again))["served_by_version"], "1.0.0")
        pin = self.db.get("shift", "delivery_pin", key("shift", args["product_id"], "second"))
        now = clock("2026-12-31T12:00:00Z")
        self.assertEqual(Shift(self.svc, pin=pin).version(now), "v1")
        self.assertEqual(Shift(self.svc).version(now), "v2")

    async def test_unreachable_before_send_never_activates(self):
        @asynccontextmanager
        async def broken(*args):
            if self.opened:
                raise httpx.ConnectTimeout("unavailable")
            self.opened += 1
            yield self.svc

        self.app.services = broken
        self.assertEqual((await self.submit())["state"], "failed")
        self.assertIsNone(self.app.pending_release)
        self.assertIsNone(self.app.world)
        self.svc.call.assert_not_awaited()

    async def test_rejection_or_wrong_receipt_keeps_old_route(self):
        self.svc.call.return_value = {"version": "1.0.0"}
        await self.submit()
        self.svc.call.return_value = {"version": "1.1.0", "product_id": "wrong"}
        self.assertEqual((await self.submit(True))["state"], "failed")
        self.assertEqual(self.app.version, "1.0.0")
        self.assertIsNone(self.db.get("shift", "policy", "effective"))

    async def test_uncertain_change_is_not_repeated(self):
        self.svc.call.side_effect = [{"version": "1.0.0"}, Fault("timeout")]
        await self.submit()
        self.assertEqual((await self.submit(True))["state"], "failed")
        self.assertEqual(self.app.version, "1.0.0")
        self.assertEqual(self.svc.call.await_count, 2)
        self.assertIsNone(self.app.pending_release)

    async def test_transport_error_after_receipt(self):
        @asynccontextmanager
        async def close_error():
            yield self.svc
            raise httpx.ReadTimeout("late close")

        self.svc.call.return_value = {"version": "1.0.0"}
        await publish(Release("shift", "oid", "desk", "1.0.0", "1234567", False),
                      close_error, self.db)
        self.svc.call.assert_awaited_once()

    async def test_product_injection_without_halden_rules(self):
        adapter = SimpleNamespace(live=True, validate=lambda build: None, prepare=AsyncMock(),
                                  identity=lambda args: work_id(args["kind"], args["payload"]),
                                  handle=AsyncMock(return_value=("handled", "offline report")))
        with patch.dict(PRODUCTS, {"fixture": lambda: adapter}):
            app = Harness(self.db, "fixture", "1234567", local_origin="http://localhost")
        app.services = self.connect
        self.svc.call.return_value = {"version": "1.0.0"}
        args = dict(order("http://localhost"), client_name="Another client",
                    request_text="Prepare a report.")
        self.assertTrue((await app.submit(args))["accepted"])
        await asyncio.gather(*app.jobs)
        self.assertEqual(adapter.prepare.await_args.args[1].request, args["request_text"])
        job = dict(delivery("J", "O"), kind="schedule.packing_report",
                   payload={"job": "packing_report", "week": "2026-W51"})
        self.assertEqual((await app.deliver(job))["summary"], "offline report")
        replay = await app.deliver(dict(job, request_id="again"))
        self.assertEqual(replay["request_id"], "again")
        adapter.handle.assert_awaited_once()

    async def test_no_false_larkspur_success(self):
        for mode in ("practice", "halden"):
            app = Harness(self.db, mode, "1234567", local_origin="http://localhost")
            args = dict(order("http://localhost"), client_name="Larkspur Pantry")
            self.assertFalse((await app.submit(args))["accepted"])
            self.assertFalse(app.jobs)

    def test_both_subscription_catalogs_and_missing_operations(self):
        svc = Services(None, self.db, "R", "factory")
        for prefix in ("", "orders_"):
            svc.schemas = {
                (prefix + k if k.startswith("subscription_") else k): {"required": v.split()}
                for k, v in FIELDS.items()
            }
            self.assertEqual(verify_catalog(svc)["subscription_skip"], prefix + "subscription_skip")
            del svc.schemas["payments_get"]
            with self.assertRaisesRegex(Fault, "missing_payments_get"):
                verify_catalog(svc)

    def test_all_writes_need_keys(self):
        svc = Services(None, self.db, "R", "app")
        svc.schemas = {name: {} for name in FIELDS}
        for name, fields in FIELDS.items():
            if "idempotency_key" in fields:
                with self.assertRaisesRegex(Fault, "missing_write_key", msg=name):
                    svc.validate(name)
                svc.validate(name, idempotency_key="same")
            else:
                svc.validate(name)

    def test_virtual_clock_and_week(self):
        self.assertEqual(local_time("2026-07-06T08:00:00Z").hour, 9)
        self.assertEqual(local_time("2026-12-14T09:00:00Z").hour, 9)
        with self.assertRaises(Fault):
            local_time("2026-12-14T09:00:00")
        report = {"job": "packing_report", "week": "2026-W51"}
        self.assertEqual(work_id("schedule.packing_report", report), "packing:2026-W51")
        self.assertEqual(work_id("ticket.created", {"ticket_id": "T"}), "ticket:T")
        with self.assertRaises(Fault):
            work_id("schedule.packing_report", dict(report, week="2026-W54"))
