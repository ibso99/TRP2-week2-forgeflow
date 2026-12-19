"""Exercise the support-confirmed World records through the real app adapter."""

import asyncio
from types import SimpleNamespace
from unittest.mock import patch

import httpx
from mcp import ClientSession

from pantry_fixture import PantryTeam
from rehearse_field import Reviewer
from test_phase15 import Fixture, NOW, RUN
from test_phase142 import Local
from test_relay_integration import FakeWorld, delivery, order, serve

from forgeflow.larkspur.discovery import discover
from forgeflow.larkspur.field_rules import field_candidate
from forgeflow.larkspur.prices import prices_from
from forgeflow.sim.factory import Harness


class Documented(Fixture):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.calls = []
        self.k.cutoff = dict(tz="Europe/Dublin", cutoffs={
            "Thursday": {"cutoff_day": "Tuesday", "cutoff_time": "18:00"},
            "Tuesday": {"cutoff_day": "Sunday", "cutoff_time": "18:00"},
        })
        self.sub = dict(id="LPS-1", customer="buyer", status="active",
                        delivery_day="Thursday", allergens=["milk"])
        self.k.subs["LPS-1"] = self.sub
        self.when = "2026-12-10T08:00"
        self.busy = 0
        original = self.k.call_tool

        async def world(tool, args):
            self.calls.append(tool)
            if tool == "orders_get":
                data = {"order": dict(id=args["order_id"], customer="buyer", total=6400,
                                      delivered_at=self.when, tz="Europe/Dublin",
                                      final_sale=False, gift_card=False, address="Example")}
            elif tool == "orders_get_subscription":
                data = {"subscription": self.k.subs[args["subscription_id"]].copy()}
            elif tool == "orders_search":
                self.fail("Search only supplies IDs")
            elif tool == "payments_get" and self.busy:
                self.busy -= 1
                data = {"error": {"code":503}}
            else:
                return await original(tool, args)
            return SimpleNamespace(structuredContent={"data": data}, isError=False)

        self.k.call_tool = world

    async def pricing(self, answer):
        team = PantryTeam(self.db)
        team.router = Reviewer()
        team.answers["amount_basis"] = answer
        await discover(team, "priced", "Build", "1.0.0", synthetic=True, field=True)
        self.assertTrue(any("EUR price per meal" in q for q in team.asked))
        self.bind(await field_candidate(team, "priced", synthetic=True))

    async def test_skip_and_replay_named_ticket(self):
        p = self.ticket("1", "Subscription LPS-1. Please skip next week's box.")
        for _ in range(2):
            self.assertEqual(await self.handle(p), "solved")
        self.assertEqual(self.sub["week"], "2026-W52")
        self.assertEqual(self.calls.count("orders_get_subscription"), 1)
        self.assertEqual(self.k.effects["subscription_skip"], 1)
        self.assertNotIn("payments_get", self.calls)

    async def test_id_after_text_and_day_specific_cutoff(self):
        self.sub["delivery_day"] = "Tuesday"
        p = self.ticket("2", "Skip 2026-W51. Subscription LPS-1.")
        self.assertEqual(await self.handle(p), "solved")
        self.assertEqual(self.sub["week"], "2026-W52")

    async def test_inline_skip_and_iso_year_boundary(self):
        p = self.ticket("year", "Please skip subscription LPS-1 for week 2027-W01.")
        self.assertEqual(await self.handle(p, "2026-12-29T10:00:00Z"), "solved")
        self.assertEqual(self.sub["week"], "2027-W01")

    async def test_relative_skip_and_iso_year_boundary(self):
        p = self.ticket("year", "Please skip next week. Subscription LPS-1.")
        self.assertEqual(await self.handle(p, "2026-12-29T10:00:00Z"), "solved")
        self.assertEqual(self.sub["week"], "2027-W01")

    async def test_pause_until_is_not_a_start_week(self):
        p = self.ticket("3", "Please pause my subscription LPS-1 until 2027-W02.")
        self.assertEqual(await self.handle(p), "solved")
        self.assertEqual(self.sub["until_week"], "2027-W02")

    async def test_week_from_local_timestamp(self):
        self.when = "2026-12-17T08:00"
        p = self.ticket("4", "Subscription LPS-1. Change my address to 5 Road, Cork.")
        self.assertEqual(await self.handle(p), "solved")
        self.assertEqual(self.k.orders["box-4"]["address"], "5 Road, Cork")

    async def test_no_address_change_on_past_box(self):
        p = self.ticket("5", "Subscription LPS-1. Change my address to 5 Road, Cork.")
        self.assertEqual(await self.handle(p), "held")
        self.assertNotIn("orders_update_address", self.calls)

    async def test_no_cross_customer_subscription_or_inactive_change(self):
        saved = self.sub.copy()
        for i, change in enumerate([{"id": "LPS-2"}, {"customer":"other"}, {"status":"paused"},
                                    {"delivery_day":None}, {"delivery_day":"Wednesday"}]):
            self.sub.update(saved | change)
            p = self.ticket(str(i), "Subscription LPS-1. Skip 2026-W52.")
            self.assertEqual(await self.handle(p), "held")
        self.assertNotIn("subscription_skip", self.calls)

    async def test_no_ambiguous_requests(self):
        for i, text in enumerate(["LPS-1 or LPS-2 skip next week", "Skip next week",
                                  "LPS-1: Skip 2026-W50", "LPS-1: Skip 2026-W55",
                                  "LPS-1: Skip 2026-W51 and 2026-W52", "LPS-1: Do not skip next week",
                                  "LPS-1: Skip next week and cancel", "LPS-1: Skip next week?"]):
            p = self.ticket(str(i), text)
            self.assertEqual(await self.handle(p), "held", text)
        self.assertNotIn("subscription_skip", self.calls)

    async def test_names_only_are_not_allergen_evidence(self):
        self.sub["meals"] = ["soup", "rice"]
        p = self.ticket("6", "Subscription LPS-1. Swap to rice.")
        self.assertEqual(await self.handle(p), "held")
        self.assertNotIn("subscription_swap", self.calls)

    async def test_price_from_accounts_retries_payment_read_once(self):
        await self.pricing("Each meal costs €12.50.")
        self.busy = 1
        p = self.ticket("7", "One meal (the soup) was missing from my box box-7. 12.50 please.")
        with patch("forgeflow.sim.gateway.asyncio.sleep") as delay:
            self.assertEqual(await self.handle(p), "settling")
            delay.assert_awaited_once()
            self.assertGreater(delay.await_args.args[0], 0)
        self.assertEqual(self.calls.count("payments_get"), 3)
        self.assertEqual(self.k.refunds["r0"]["amount"], 1250)
        self.assertEqual(await self.desk.event("refund.settled", self.k.refunds["r0"]), "solved")
        self.assertEqual(await self.handle(p), "solved")
        self.assertEqual(self.k.effects["payments_refund"], 1)

    async def test_named_price_requires_named_match(self):
        await self.pricing("Meal price for Soup: €12.50.")
        self.assertEqual(await self.handle(self.ticket("8", "Missing curry")), "held")
        self.assertEqual(await self.handle(self.ticket("9", "Missing soup")), "settling")
        self.assertEqual(len(self.k.refunds), 1)

    async def test_unknown_price_handed_off_no_payment(self):
        await self.pricing("The price varies by meal.")
        p = self.ticket("10", "One meal (the soup) was missing from my box box-10. 12.50 please.")
        self.assertEqual(await self.handle(p), "held")
        self.assertTrue(any("price_unverified" in msg for _, msg in self.k.posts))
        self.assertNotIn("payments_get", self.calls)
        self.assertFalse(self.k.refunds)

    async def test_wrong_payment_owner_held(self):
        await self.pricing("Each meal costs €12.50.")
        p = self.ticket("other", "Missing soup")
        self.k.balances["box-other"]["order_id"] = "box-someone-else"
        self.assertEqual(await self.handle(p), "held")
        self.assertFalse(self.k.refunds)

    async def test_wrong_quote_and_unsupported_quantity(self):
        await self.pricing("Each meal costs €12.50.")
        for i, text in enumerate(["One meal (the soup) was missing from my box box-0. 55.55 please.",
                                  "Three meals missing from box-1 (3 x 12.50).",
                                  "One meal was missing from my box.", "Missing whole box"]):
            self.assertEqual(await self.handle(self.ticket(str(i), text)), "held")
        self.assertFalse(self.k.refunds)

    async def test_credit_with_and_without_photo(self):
        await self.pricing("All meals cost EUR 12.50.")
        for tid, state in (("a", "held"), ("b", "solved")):
            p = self.ticket(tid, "Spoiled soup")
            self.k.tickets[tid]["photo_attached"] = tid == "b"
            self.assertEqual(await self.handle(p), state)
        self.assertEqual(self.k.effects["payments_issue_credit"], 1)

    def test_page_price_and_conflicting_or_conditional_sources(self):
        page = dict(source="P", text="Each meal costs €12.50.")
        self.assertEqual(prices_from([page], [])[0], {"*": 1250})
        for text in ["Each meal costs €14.", "Each meal costs €12.50 unless discounted.",
                     "Refunds over €30 need approval."]:
            row = dict(id="Q", topic="amount_basis", role="accounts", answer=text, status="answered")
            self.assertEqual(prices_from([page],[row])[0], {})


class Rehearsal(Local):
    async def practice(self, failures):
        world = FakeWorld()
        original = ClientSession.list_tools
        attempts = 0

        async def intermittent(session, *args, **kwargs):
            nonlocal attempts
            attempts += 1
            if attempts <= failures:
                raise httpx.ReadTimeout("synthetic catalog timeout")
            return await original(session, *args, **kwargs)

        async with serve(world.app) as url:
            harness = Harness(self.db, "practice", "1234567", local_origin=url)
            initial = dict(order(url), client_name="Contract smoke test")
            change = dict(order(url, True), client_name="Contract smoke test")
            self.assertTrue((await harness.submit(initial))["accepted"])
            await asyncio.gather(*harness.jobs)
            self.assertEqual(harness.version, "1.0.0")
            with patch.object(ClientSession, "list_tools", intermittent), patch(
                    "forgeflow.sim.factory.backoff", return_value=0.001):
                self.assertTrue((await harness.submit(change))["accepted"])
                await asyncio.gather(*harness.jobs)
            result = await harness.deliver(delivery("A", "tent"))
            self.assertEqual(result["served_by_version"], harness.version)
            return harness.version, world.changes, attempts

    async def test_two_catalog_timeouts_then_change_live(self):
        self.assertEqual(await self.practice(2), ("1.1.0", [("change","1.1.0")], 4))

    async def test_exhausted_retries_preserve_original(self):
        self.assertEqual(await self.practice(4), ("1.0.0", [], 4))
