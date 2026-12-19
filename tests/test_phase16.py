"""Simulated World records based on Run 5's types. No real tickets, keys or network."""
import asyncio
import json
from contextlib import asynccontextmanager
from copy import deepcopy
from unittest.mock import AsyncMock, patch

import httpx
from test_phase15 import Fixture, RUN, NOW
from test_phase142 import Local, order

from forgeflow.larkspur.rules import Order
from forgeflow.sim.gateway import Fault
from forgeflow.sim.relay import Worker
from forgeflow.sim.report import export_run


class CompactOrders(Fixture):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.search = {"order_ids": []}
        self.calls = []
        self.extra = {}
        self.charge = {}
        original = self.app.call

        async def call(tool, **args):
            self.calls.append(tool)
            if tool == "orders_search":
                self.assertEqual(args.keys(), {"customer"})
                return deepcopy(self.search)
            if tool == "orders_get":
                source = self.k.orders[args["order_id"]]
                data = dict(tz="Europe/Dublin", total=6400, customer=source["customer"],
                            gift_card=False, final_sale=False, delivered_at="2026-12-14T07:00")
                data.update(self.extra)
                return {"order": data}
            value = await original(tool, **args)
            if tool == "payments_get":
                value.update(self.charge)
            return value

        self.app.call = call

    def saved(self, p):
        return self.db.get(RUN, "box_case", "ticket:"+p["ticket_id"])

    async def test_baseline_reproduces_missing_fields(self):
        p = self.ticket("a", "Missing soup")
        raw = await self.desk.svc.call("orders_get", order_id=p["order_id"])
        with self.assertRaises(ValueError) as caught:
            Order.model_validate(raw)
        self.assertEqual({e["loc"][0] for e in caught.exception.errors()},
                         {"order_id", "subscription_id", "billing", "items", "week"})

    async def test_ask_address_without_unrelated_records(self):
        p = self.ticket("b", "Please send my next box to my new address.")
        self.assertEqual(await self.handle(p), "held")
        self.assertEqual(self.saved(p)["reason"], "address_needed")
        self.assertIn("new delivery address", self.k.tickets["b"]["ticket"]["replies"][0])
        self.assertNotIn("orders_search", self.calls)
        self.assertFalse(self.k.posts)

    async def test_photo_without_price_or_transfer(self):
        p = self.ticket("x", "The cream in box-x was spoiled. No photo sorry, threw it out.")
        for _ in range(2):
            self.assertEqual(await self.handle(p), "held")
        self.assertIn("photo", self.k.tickets["x"]["ticket"]["replies"][0])
        self.assertEqual(self.k.effects["helpdesk_reply"], 1)
        self.assertNotIn("payments_get", self.calls)
        self.assertFalse(self.k.effects["payments_issue_credit"])

    async def test_ask_for_meal_without_guessing_box_total(self):
        p = self.ticket("y", "One meal was missing from my box.")
        self.assertEqual(await self.handle(p), "held")
        self.assertEqual(self.saved(p)["reason"], "meal_needed")
        self.assertFalse(self.k.refunds)

    async def test_no_cash_from_quote_or_total(self):
        p = self.ticket("p", "One meal (the soup) was missing from my box box-p. 12.50 please.")
        self.assertEqual(await self.handle(p), "held")
        self.assertEqual(self.saved(p)["reason"], "price_unverified")
        self.assertFalse(self.k.refunds)

    async def test_amount_from_matched_line_and_settlement(self):
        p = self.ticket("c", "One meal (the soup) was missing from my box box-c. 12.50 please.")
        self.desk.terms["prices"] = {"soup": 1250}
        self.assertEqual(await self.handle(p), "settling")
        self.assertNotIn("orders_search", self.calls)
        self.assertEqual(self.k.refunds["r0"]["amount"], 1250)
        self.assertEqual(await self.desk.event("refund.settled", self.k.refunds["r0"]), "solved")
        self.assertEqual(await self.handle(p), "solved")
        self.assertEqual(len(self.k.refunds), 1)

    async def test_merge_only_after_price_binding(self):
        p = self.ticket("p1", "Missing soup")
        q = self.ticket("p2", "Missing soup")
        q["order_id"] = p["order_id"]
        self.k.tickets["p2"]["ticket"].update(q)
        self.desk.terms["prices"] = {"soup": 1250}
        self.assertEqual(await self.handle(p), "settling")
        self.assertEqual(await self.handle(q), "ignored")
        self.assertEqual((len(self.k.refunds), self.k.effects["helpdesk_merge"]), (1,1))

    async def test_payment_cannot_supply_price(self):
        p = self.ticket("d", "Missing soup")
        self.charge["items"] = [{"line_id":"soup","unit_price_cents":1250}]
        self.assertEqual(await self.handle(p), "held")
        self.assertNotIn("payments_get", self.calls)
        self.assertFalse(self.k.refunds)

    async def test_changed_price_before_payment(self):
        p = self.ticket("e", "Missing soup")
        self.desk.terms["prices"] = {"soup": 1250}
        read = self.app.call

        async def alter(name, **args):
            value = await read(name, **args)
            if name == "payments_get":
                self.desk.terms["prices"]["soup"] = 1200
            return value
        self.app.call = alter
        self.assertEqual(await self.handle(p), "held")
        self.assertFalse(self.k.refunds)

    async def test_unlinked_schedule_never_guesses_subscription(self):
        p = self.ticket("s", "Please pause my subscription for two weeks.")
        self.assertEqual(await self.handle(p), "held")
        self.assertEqual(self.saved(p)["reason"], "subscription_unlinked")
        self.assertNotIn("orders_get_subscription", self.calls)

    async def test_pause_from_verified_subscription(self):
        p = self.ticket("f", "Subscription LPS-1. Please pause my subscription for two weeks.")
        self.k.subs["LPS-1"] = dict(id="LPS-1", customer="buyer", status="active",
                                   delivery_day="Thursday", allergens=[])
        self.assertEqual(await self.handle(p), "solved")
        self.assertEqual(self.k.subs["LPS-1"]["until_week"], "2026-W53")

    async def test_past_order_cannot_amend_address(self):
        p = self.ticket("g", "Subscription LPS-1. Change my address to 5 Road, Cork.")
        self.k.subs["LPS-1"] = dict(id="LPS-1", customer="buyer", status="active",
                                   delivery_day="Monday", allergens=[])
        self.assertEqual(await self.handle(p), "held")
        self.assertFalse(self.k.effects["orders_update_address"])

    async def test_wrong_owner_or_currency_or_id(self):
        for i, extra in enumerate(({"customer":"someone_else"}, {"id":"unrelated"},
                                  {"currency":"USD"}, {"total":100})):
            self.extra = extra
            p = self.ticket("c"+str(i), "Missing soup")
            self.desk.terms["prices"] = {"soup": 1250}
            self.assertEqual(await self.handle(p), "held")
        self.assertFalse(self.k.refunds)

    async def test_payment_restrictions(self):
        for flag in ("gift_card", "final_sale"):
            self.extra = {flag:True}
            p = self.ticket(flag, "Missing soup")
            self.desk.terms["prices"] = {"soup": 1250}
            self.assertEqual(await self.handle(p), "held")
        self.assertFalse(self.k.refunds)

    async def test_office_prefix_uses_office_approval(self):
        p = self.ticket("w", "Missing soup")
        self.k.orders["box-w"]["customer"] = self.k.tickets["w"]["ticket"]["customer"] = "office-1"
        self.desk.terms["prices"] = {"soup": 1250}
        self.assertEqual(await self.handle(p), "waiting")
        requests = [args for tool, args, _ in self.k.receipts.values()
                    if tool == "teamchat_request_approval"]
        self.assertEqual([r["channel"] for r in requests], ["office-orders"])
        self.assertFalse(self.k.refunds)

    async def test_export_omits_address_values(self):
        p = self.ticket("z", "Missing soup")
        self.extra = {"id":"box-z", "address":"PRIVATE-VALUE","secret":"PRIVATE-SECRET"}
        await self.handle(p)
        result = (export_run(self.db, RUN)/"summary.json").read_text()
        self.assertEqual(json.loads(result)["record_shapes"]["orders_get"]["address"], "str")
        self.assertNotIn("PRIVATE-",result)

    async def test_id_lists_do_not_prove_a_subscription(self):
        p = self.ticket("s", "Please skip next week's box.")
        self.search = {"order_ids": ["LPS-1"]}
        self.assertEqual(await self.handle(p), "held")
        self.assertNotIn("orders_search", self.calls)
        self.assertNotIn("orders_get_subscription", self.calls)


class Recovery(Local):
    async def test_change_reply_precedes_discovery_during_busy_shift(self):
        h = self.harness()
        args = order()
        run = args["run_id"]
        h.world, h.product, h.run = args.pop("world"), "pantry", run
        args.update(kind="change", order_id="change", request_text="Lower the threshold to €30.")
        entered = asyncio.Event()
        receipt = asyncio.Event()

        @asynccontextmanager
        async def link(*a):
            entered.set()
            raise Fault("deliberate_test_stop")
            yield

        h.services = link
        async def rpc(session, name, **kw):
            if name == "endpoint_inbox_ack":
                return {"acked":True}
            await asyncio.sleep(0)
            self.assertTrue(kw["output"]["accepted"])
            self.assertFalse(entered.is_set())
            receipt.set()
            return {"status":"accepted"}

        item = dict(run_id=run,tool="submit_order",message_id="change",args=args)
        async with h.intake_lock, h.lock:
            with patch("forgeflow.sim.relay.rpc",rpc):
                w = Worker(h,"fake")
                await asyncio.wait_for(w.respond(None,item), 1)
            self.assertTrue(receipt.is_set())
        await asyncio.gather(*h.jobs)
        self.assertTrue(entered.is_set())
        self.assertEqual(h.version, "1.0.0")
        self.assertEqual(self.db.db.execute("SELECT count(*) FROM evidence WHERE kind='order_ack'").fetchone()[0],1)

    async def test_catalog_twice_then_reaches_prepare(self):
        h = self.harness()
        session = AsyncMock()
        session.list_tools.side_effect = [httpx.ReadTimeout("mock"),httpx.ReadTimeout("mock"),
                                          type("Page",(),{"tools":[],"nextCursor":None})()]
        @asynccontextmanager
        async def connect(*a,**kw):
            yield session
        h.adapter.prepare = AsyncMock(side_effect=Fault("stop_before_publish"))
        with patch("forgeflow.sim.factory.connection",connect), patch("forgeflow.sim.factory.backoff",return_value=0):
            self.assertTrue((await h.submit(order(),relay_run=order()["run_id"]))["accepted"])
            await asyncio.gather(*h.jobs)
        self.assertEqual(session.list_tools.await_count,3)
        self.assertEqual(h.adapter.prepare.await_count,1)

    async def test_lost_reply_does_not_strand_order_or_rebuild(self):
        h = self.harness()
        args = order()
        run = args["run_id"]
        started = []

        @asynccontextmanager
        async def connect(*a):
            started.append(True)
            raise Fault("stop_before_publish")
            yield

        h.services = connect
        item = dict(run_id=run, tool="submit_order", message_id="initial", args=args)
        w = Worker(h, "fake")
        with patch("forgeflow.sim.relay.rpc", new=AsyncMock(side_effect=[
                {"acked": True}, TimeoutError(), {"acked": True}, {"status": "accepted"}])):
            with self.assertRaises(TimeoutError):
                await w.respond(None, item)
            await asyncio.wait_for(asyncio.gather(*h.jobs), 1)
            await w.respond(None, item)
        self.assertEqual(len(started), 1)
        summary = json.loads((export_run(self.db, run) / "summary.json").read_text())
        self.assertEqual([a["result"] for a in summary["order_acks"]], ["unconfirmed", "accepted"])
