"""Full local MCP rehearsal of an outbound Pantry Relay. No external endpoints."""

import asyncio
import inspect
import json
import logging
import tempfile
import unittest
from pathlib import Path

from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.server import Context
from test_contract import serve
from test_relay_integration import FakeRelay

from forgeflow.larkspur.build_demo import CHANGE, Interview
from forgeflow.larkspur.contract import FIELDS
from forgeflow.larkspur.workflow_demo import JOB, NOW, Kitchen
from forgeflow.sim.factory import Harness
from forgeflow.sim.gateway import connection
from forgeflow.sim.journal import Journal
from forgeflow.sim.relay import Worker
from forgeflow.sim.report import export_run

RUN = "pantry-local"
FACTORY = "fictional-factory"
APP = "fictional-app"
CHANGE_AT = "2026-12-14T10:00:00Z"


class LocalPantry:
    def __init__(self, db):
        self.people, self.world = Interview(db), Kitchen()
        self.releases, self.seen = [], []
        self.refuse = False
        server = FastMCP("Local Pantry", stateless_http=True, json_response=True)
        fields = dict(FIELDS, view="", ask_person="persona_id question",
                      mark_build_complete="order_id release",
                      report_change_live="order_id version commit_sha")
        for tool, keys in fields.items():
            name = "orders_" + tool if tool.startswith("subscription_") else tool
            server.add_tool(self.bind(tool, keys), name=name)
        self.app = server.streamable_http_app()

    def bind(self, tool, keys):
        async def endpoint(ctx: Context, **args) -> dict:
            token = ctx.request_context.request.headers["authorization"]
            factory = tool in ("mark_build_complete", "report_change_live",
                               "view", "ask_person", "policy_list", "policy_read")
            self.seen.append((tool, token == "Bearer " + (FACTORY if factory else APP)))
            if not self.seen[-1][1]:
                return {"ok": False}
            if tool in ("mark_build_complete", "report_change_live"):
                release = args.get("release", args)
                self.releases.append((tool, release["version"], release["commit_sha"]))
                return {"ok": not self.refuse, "version": release["version"],
                        "order_id": args["order_id"]}
            if factory:
                return await self.people.call(tool, **args)
            if tool == "kitchen_get_cutoffs":
                return {"tz": "Europe/Dublin", "cutoffs": {
                    "Tuesday": {"day": "Monday", "time": "09:00"},
                    "Thursday": {"day": "Wednesday", "time": "15:00"},
                }}
            raw = (await self.world.call_tool(tool, args)).structuredContent["data"]
            if tool == "orders_get":
                raw.update(delivery_day="Tuesday", tz="Europe/Dublin")
                if raw["delivered_at"]:
                    raw["delivered_at"] = "2026-12-14T07:00:00"
                return {"order": raw}
            return raw

        types = {"release": dict, "amount": int, "ctx": Context}
        names = ["ctx", *keys.split()]
        endpoint.__annotations__ = {"return": dict, **{k: types.get(k, str) for k in names}}
        endpoint.__signature__ = inspect.Signature([
            inspect.Parameter(k, inspect.Parameter.POSITIONAL_OR_KEYWORD, annotation=types.get(k, str))
            for k in names
        ], return_annotation=dict)
        return endpoint


class RelayRehearsal(unittest.IsolatedAsyncioTestCase):
    async def test_pantry_shift(self):
        with tempfile.TemporaryDirectory() as home:
            db = Journal(Path(home))
            try:
                async with asyncio.timeout(90):
                    await self.shift(db)
            finally:
                db.close()

    field = False
    router = None
    interview = Interview

    async def shift(self, db):
        local, inbox = LocalPantry(db), FakeRelay()
        local.people = self.interview(db)
        world = local.world
        async with serve(local.app) as origin, serve(inbox.app) as relay:
            harness = Harness(db, "larkspur", "abcdef1", local_origin=origin,
                              field=self.field, router=self.router)
            worker = Worker(harness, "local-inbox")
            async with connection(relay + "/mcp", "local-relay") as session:
                async def send(tool, args):
                    mid = "m" + str(len(inbox.acks))
                    item = dict(message_id=mid, run_id=RUN, kind="call", tool=tool, args=args)
                    if tool == "webhook":
                        item = dict(message_id=mid, run_id=RUN, kind="webhook", payload=args)
                    inbox.next = item
                    async with asyncio.timeout(15):
                        await worker.poll(session, once=True)
                    response_id, result, error = inbox.replies[-1]
                    self.assertEqual(response_id, mid)
                    self.assertIsNone(error)
                    return result

                async def submit(oid, change=False, text=CHANGE):
                    args = dict(order_id=oid, run_id=RUN, product_id="desk",
                                kind="change" if change else "new_product",
                                client_name="Larkspur Pantry", virtual_now=CHANGE_AT if change else NOW,
                                request_text=text if change else "Prepare the box desk.")
                    if not change:
                        args["world"] = dict(mcp_url=origin + "/mcp", factory_token=FACTORY,
                                             app_token=APP)
                    reply = await send("submit_order", args)
                    self.assertTrue(reply["accepted"])
                    await asyncio.gather(*tuple(harness.jobs))
                    return (await send("order_status", {"order_id": oid}))["state"]

                async def deliver(rid, payload, now=NOW, kind="ticket.created"):
                    result = await send("deliver", dict(request_id=rid, product_id="desk",
                                                        payload=payload, kind=kind, virtual_now=now))
                    self.assertIn(result["status"], ("handled", "deferred"))
                    return result

                async def event(name, data):
                    self.assertTrue((await send("webhook", dict(type=name, data=data)))["received"])

                self.assertEqual(await submit("build"), "live")
                self.assertEqual(len(local.releases), 1)
                self.assertEqual(await submit("build"), "live")
                box = world.add("A", "Skip 2026-W51")
                await deliver("skip", box)
                await deliver("skip-again", box)
                for rid in ("pack", "pack-again"):
                    await deliver(rid, JOB, "2026-12-14T09:00:00Z", "schedule.packing_report")
                self.assertEqual(world.reports, ["2026-W51 confirmed changes • skip=1"])
                before = world.add("B", "Missing soup", delivered=True, amount=1000)
                self.assertEqual((await deliver("before", before))["summary"], "settling")
                self.assertEqual(await submit("bad", True, "Unclear change."), "failed")
                self.assertEqual(harness.version, "1.0.0")
                local.refuse = True
                self.assertEqual(await submit("refused", True, CHANGE.replace("10.00", "8.00")), "failed")
                self.assertEqual(harness.version, "1.0.0")
                self.assertEqual(db.get(RUN, "pantry_route", "active")["commit"], local.releases[0][2])
                local.refuse = False
                self.assertEqual(await submit("switch", True), "live")
                self.assertEqual(harness.version, "1.1.0")
                replay = await deliver("old-again", before, CHANGE_AT)
                self.assertEqual(replay["served_by_version"], "1.0.0")
                await event("refund.settled", world.refunds["r0"])
                after = world.add("C", "Missing soup", delivered=True, amount=1000)
                self.assertEqual((await deliver("after", after, CHANGE_AT))["summary"], "waiting")
                self.assertEqual(world.effects["payments_refund"], 1)
                approval = world.decide("approved")
                early = dict(order_id="box-C", refund_id="r1", amount=1000, status="settled")
                await event("refund.settled", early)
                await event("approval.decided", approval)
                await event("approval.decided", approval)
                await event("refund.settled", early)
                self.assertEqual(world.tickets["C"]["ticket"]["status"], "solved")
                self.assertEqual(world.effects["payments_refund"], 2)
                self.assertEqual(world.effects["subscription_skip"], 1)
                self.assertEqual(world.effects["teamchat_request_approval"], 1)
                self.assertEqual(db.get(RUN, "pantry_inbox", "pending"), {})
                self.assertTrue(all(ok for _, ok in local.seen))
                self.assertEqual([r[0] for r in local.releases],
                                 ["mark_build_complete", "report_change_live", "report_change_live"])
                for oid, release in zip(("build", "refused", "switch"), local.releases, strict=True):
                    self.assertEqual(release[2], db.get(RUN, "pantry_stage", oid)["commit"])
                    self.assertNotEqual(release[2], harness.commit)
                folder = export_run(db, RUN)
                summary = json.loads((folder / "summary.json").read_text())
                self.assertEqual(summary["tickets"], 3)
                self.assertEqual(summary["settled_refund_cents"], 2000)
                self.assertEqual(summary["payment_receipts"], {"payments_refund": 2})
                for token in (FACTORY, APP):
                    self.assertNotIn(token, (folder / "timeline.jsonl").read_text())
                print("Pantry Relay passed | 2 versions | 2 refunds | 1 report | 0 duplicate effects")


if __name__ == "__main__":
    logging.disable(logging.WARNING)
    unittest.main(verbosity=2)
