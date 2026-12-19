"""Exercise failure paths without any Sim Hours credentials or paid calls."""

import asyncio
import tempfile
import time
import unittest
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx
from mcp import McpError
from mcp.types import ErrorData
from pantry_fixture import PantryTeam
from rehearse_field import Reviewer
from rehearse_pantry import APP, FACTORY, NOW, RUN, LocalPantry, serve

from forgeflow.larkspur.adapter import accept_event
from forgeflow.larkspur.discovery import Collector
from forgeflow.larkspur.followup import MAX_TRIES, follow_up
from forgeflow.larkspur.workflow_demo import Kitchen
from forgeflow.sim.factory import Harness
from forgeflow.sim.gateway import Fault, WORLD_URL
from forgeflow.sim.journal import Journal, key
from forgeflow.sim.recovery import Checkpoints, restore
from forgeflow.sim.relay import Worker
from forgeflow.sim.report import export_run
from forgeflow.sim.retry import Traffic, backoff, retry_after


def order(url=WORLD_URL):
    return dict(run_id=RUN, order_id="build", kind="new_product", product_id="pantry",
                virtual_now=NOW, request_text="Build", client_name="Larkspur Pantry",
                world=dict(factory_token=FACTORY, app_token=APP, mcp_url=url))


class Local(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.db = Journal(self.home)
        self.addCleanup(lambda: self.db.close())
        self.kitchen = Kitchen()

    def harness(self, origin=None):
        h = Harness(self.db, "larkspur", "abcdef1", local_origin=origin,
                    field=True, router=Reviewer())
        h.checkpoints = Checkpoints(self.db, "fictional-relay-secret")
        return h


class Transport(Local):
    def test_retry_after_seconds_dates_and_invalid(self):
        self.assertEqual(retry_after("43"), 43)
        tomorrow = datetime.now(UTC) + timedelta(days=1)
        self.assertGreater(retry_after(format_datetime(tomorrow)), 86390)
        for invalid in (None, "", "-1", "never", "nan"):
            self.assertEqual(retry_after(invalid), 0)

    def test_jitter_is_bounded(self):
        with patch("forgeflow.sim.retry.random.uniform", side_effect=[1.2, 1.1, .9]):
            self.assertEqual(backoff(0), 1.2)
            self.assertEqual(backoff(1), 2.2)
            self.assertEqual(backoff(20), 27)

    async def test_server_delay_survives_reconnect_and_blocks_writes(self):
        gate = Traffic()
        req = httpx.Request("POST", WORLD_URL)
        await gate.response(httpx.Response(503, headers={"Retry-After": "40"}, request=req))
        self.assertGreater(gate.remaining, 39)
        with self.assertRaises(httpx.TransportError):
            await gate.request(req)

    async def test_stop_against_same_run_only(self):
        h = self.harness()
        req = httpx.Request("POST", WORLD_URL)
        await h.gate(RUN).response(httpx.Response(401, request=req))
        self.assertEqual(self.harness().gate(RUN).reason, "token_expired")
        with self.assertRaisesRegex(Fault, "token_expired"):
            await h.gate(RUN).request(req)
        await h.gate("fresh").request(req)
        self.assertFalse((await h.submit(order(), relay_run=RUN))["accepted"])

    async def test_explicit_service_expiry_blocks_next_tool(self):
        svc = self.kitchen.desk(self.db).svc
        self.kitchen.call_tool = AsyncMock(return_value=SimpleNamespace(
            structuredContent={"ok": False, "error": {"code": "token_expired"}}, isError=False))
        for _ in range(2):
            with self.assertRaisesRegex(Fault, "token_expired"):
                await svc.call("kitchen_get_cutoffs")
        self.assertEqual(self.kitchen.call_tool.await_count, 1)

    async def test_relay_401_does_not_spin(self):
        @asynccontextmanager
        async def failed(*args, **kwargs):
            raise McpError(ErrorData(code=401, message="Denied"))
            yield
        with patch("forgeflow.sim.relay.connection", failed):
            with self.assertRaisesRegex(Fault, "relay_access_ended"):
                await asyncio.wait_for(Worker(self.harness(), "test").listen("private"), 2)

    async def test_inbox_disconnect_retains_backoff(self):
        @asynccontextmanager
        async def ready(*args, **kwargs):
            names = ("endpoint_inbox_next", "endpoint_inbox_ack", "endpoint_reply")
            yield SimpleNamespace(list_tools=AsyncMock(return_value=SimpleNamespace(
                tools=[SimpleNamespace(name=n) for n in names])))
        worker = Worker(self.harness(), "test")
        worker.poll = AsyncMock(side_effect=[TimeoutError(), TimeoutError(), None])
        with patch("forgeflow.sim.relay.connection", ready), patch(
                "forgeflow.sim.relay.asyncio.sleep", new_callable=AsyncMock) as sleep:
            await worker.listen("private")
        self.assertEqual(sleep.await_count, 2)
        self.assertGreaterEqual(sleep.await_args_list[1].args[0], 2)


class Restart(Local):
    async def checkpoint(self):
        h = self.harness()
        h.prepare = AsyncMock()
        self.assertTrue((await h.submit(order(), relay_run=RUN))["accepted"])
        await asyncio.gather(*h.jobs)
        return h

    async def test_encrypted_checkpoint_identity_and_removal(self):
        h = await self.checkpoint()
        blob = self.db.db.execute("SELECT sealed FROM pantry_restart").fetchone()[0]
        for secret in (APP, FACTORY, "fictional-relay-secret"):
            self.assertNotIn(secret.encode(), blob)
            self.assertNotIn(secret, (export_run(self.db, RUN) / "timeline.jsonl").read_text())
        self.assertFalse(restore(self.harness(), "wrong-run"))
        with self.assertRaisesRegex(Fault, "checkpoint_unreadable"):
            Checkpoints(self.db, "different").load(RUN, h.commit)
        with self.assertRaisesRegex(Fault, "checkpoint_mismatch"):
            h.checkpoints.load(RUN, "bbbbbbb")
        await h.dispatch(dict(kind="webhook", run_id=RUN, payload=dict(type="run.closed")))
        self.assertIsNone(h.checkpoints.load(RUN, h.commit))
        self.assertFalse(restore(self.harness(), RUN))

    async def test_no_restart_after_build_deadline(self):
        await self.checkpoint()
        h = self.harness()
        with patch("forgeflow.sim.recovery.time.time", return_value=time.time() + 106):
            self.assertFalse(restore(h, RUN))
        self.assertFalse(h.jobs)
        self.assertEqual(self.db.get(h.scope, "orders", key(RUN, "build"))["state"], "failed")

    async def test_unconfirmed_change_is_never_republished(self):
        h = await self.checkpoint()
        args = order()
        h.run, h.world, h.product = RUN, args["world"], "pantry"
        self.db.put(h.scope, "run", RUN, "pantry")
        self.db.put(RUN, "version", "current", "1.0.0")
        self.db.put(RUN, "pantry_route", "active", {"candidate": {"version": "1.0.0"}})
        args.update(kind="change", order_id="change")
        self.assertTrue((await h.submit(args, relay_run=RUN))["accepted"])
        await asyncio.gather(*h.jobs)
        h.status(RUN, "change", "deploying", "in flight")
        new = self.harness()
        self.assertTrue(restore(new, RUN))
        self.assertFalse(new.jobs)
        self.assertEqual(new.version, "1.0.0")
        self.assertEqual(self.db.get(h.scope, "orders", key(RUN, "change"))["state"], "failed")

    async def test_restart_mid_interview_then_live(self):
        local = LocalPantry(self.db)
        local.people = PantryTeam(self.db)
        original = Collector.ask

        async with serve(local.app) as origin:
            old = self.harness(origin)
            ready = asyncio.Event()

            async def hold(collector, *args):
                await original(collector, *args)
                if sum(bool(x["answer"]) for x in collector.exchanges) >= 2:
                    ready.set()
                await asyncio.Future()

            with patch.object(Collector, "ask", hold):
                reply = await asyncio.wait_for(old.submit(order(origin+"/mcp"), relay_run=RUN), 1)
                self.assertTrue(reply["accepted"])
                await asyncio.wait_for(ready.wait(), 10)
                job, = old.jobs
                job.cancel()
                await asyncio.gather(job, return_exceptions=True)
            self.db.close()
            self.db = Journal(self.home)
            new = self.harness(origin)
            msg = dict(tool="order_status", run_id=RUN, args={"order_id": "build"})
            await new.dispatch(msg)
            await new.dispatch(msg)
            self.assertEqual(len(new.jobs), 1)
            await asyncio.gather(*new.jobs)
            self.assertEqual((await new.dispatch(msg))["state"], "live")
            self.assertEqual(len(local.people.asked), 9)
            self.assertEqual(len(set(local.people.asked)), 9)
            active = self.harness(origin)
            self.assertTrue(restore(active, RUN))
            self.assertEqual(active.version, "1.0.0")
            self.assertEqual(active.product, "pantry")
            self.assertEqual(len(local.releases), 1)
            self.assertFalse(active.jobs)


class Background(Local):
    async def asyncSetUp(self):
        self.desk = self.kitchen.desk(self.db, run=RUN)
        self.h = self.harness()
        self.h.run, self.h.world = RUN, order()["world"]
        self.h.adapter.desk = lambda _: self.desk

        @asynccontextmanager
        async def connect(*args):
            yield self.desk.svc
        self.h.services = connect
        self.enterContext(patch("forgeflow.larkspur.followup.backoff", return_value=0))
        self.ticket = self.kitchen.add("T", "Missing soup", delivered=True)
        self.assertEqual(await self.desk.handle("ticket.created", self.ticket, NOW), "waiting")

    async def test_missed_approval_then_real_settlement(self):
        result = self.kitchen.decide("approved")
        self.h.follow_up()
        await self.h.followup
        self.assertEqual(self.kitchen.effects["payments_refund"], 1)
        self.assertEqual(self.kitchen.tickets["T"]["ticket"]["status"], "pending")
        await accept_event(self.desk, "approval.decided", result)
        await accept_event(self.desk, "refund.settled", self.kitchen.refunds["r0"])
        self.assertEqual(self.kitchen.tickets["T"]["ticket"]["status"], "solved")
        self.assertEqual(self.kitchen.effects["payments_refund"], 1)

    async def test_event_ahead_of_authority(self):
        event = dict(self.kitchen.approvals["a0"], decision="rejected", by="tester")
        self.assertEqual(await accept_event(self.desk, "approval.decided", event), "deferred")
        self.kitchen.decide("rejected")
        await follow_up(self.h, RUN)
        self.assertEqual(self.kitchen.tickets["T"]["ticket"]["status"], "solved")
        self.assertEqual(self.kitchen.effects["payments_refund"], 0)

    async def test_pending_is_bounded_and_never_paid(self):
        original = self.kitchen.call_tool
        self.kitchen.call_tool = AsyncMock(wraps=original)
        for _ in range(2):
            await follow_up(self.h, RUN)
        self.assertEqual(self.kitchen.call_tool.await_count, MAX_TRIES)
        self.assertEqual(self.kitchen.effects["payments_refund"], 0)

    async def test_closed_run_blocks_followup(self):
        self.kitchen.decide("approved")
        self.h.gate(RUN).stop("run_closed")
        await follow_up(self.h, RUN)
        self.assertEqual(self.kitchen.effects["payments_refund"], 0)

    async def test_interrupted_payment_notice_reuses_receipt(self):
        event = self.kitchen.decide("approved")
        with patch.object(self.desk, "message", side_effect=TimeoutError):
            with self.assertRaises(TimeoutError):
                await self.desk.event("approval.decided", event)
        self.assertEqual(self.kitchen.effects["payments_refund"], 1)
        with patch.object(self.kitchen, "call_tool", wraps=self.kitchen.call_tool) as remote:
            await follow_up(self.h, RUN)
            self.assertNotIn("payments_refund", [call.args[0] for call in remote.await_args_list])
        case = self.db.get(RUN, "box_case", "ticket:T")
        self.assertEqual(case["stage"], "settling")
        self.assertEqual(self.kitchen.effects["payments_refund"], 1)

    async def test_approval_for_wrong_amount_never_pays(self):
        self.kitchen.decide("approved")
        self.kitchen.approvals["a0"]["amount"] += 1
        await follow_up(self.h, RUN)
        self.assertEqual(self.kitchen.effects["payments_refund"], 0)
        self.assertEqual(self.db.get(RUN, "box_case", "ticket:T")["stage"], "waiting")
