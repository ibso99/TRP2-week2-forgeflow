"""Run binding and safe, actionable diagnostics. No live service calls."""

import asyncio
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from functools import partial
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx

from forgeflow.sim.factory import Harness
from forgeflow.sim.gateway import Fault
from forgeflow.sim.journal import Journal
from forgeflow.sim.report import export_run
from forgeflow.sim.world_access import world_access, world_shape

RUN = "11111111-2222-4333-8444-555555555555"
ROUTE = "/api/mcp"
PUBLIC = "https://simhours.10academy.org" + ROUTE
TOKENS = {"app_token": "app-only-example", "factory_token": "factory-only-example"}


class WorldAccess(unittest.IsolatedAsyncioTestCase):
    def test_url_shape_before_normalization(self):
        url = "http://local.invalid:8080" + ROUTE + "/runs/" + RUN + "/"
        info = world_shape(dict(TOKENS, mcp_url=url), RUN, "different")
        self.assertEqual(info["path"], "/api/mcp/runs/<run_id>/")
        self.assertEqual((info["scheme"], info["host"], info["port"]), ("http", "other", 8080))
        self.assertFalse(info["relay_run_matches"])
        self.assertTrue(info["factory_token_present"] and info["app_token_present"])
        self.assertEqual(world_shape({"mcp_url": ROUTE}, RUN, None)["scheme"], "relative")

    def test_bad_world_never_breaks_logging(self):
        for raw in (None, [], {"mcp_url": 2}, {"mcp_url": "https://[secret"},
                    {"mcp_url": "https://hidden:secret/api"}):
            info = world_shape(raw, RUN, None)
            self.assertIn(info["url"], {"missing", "invalid_type", "malformed"})
            self.assertNotIn("secret", json.dumps(info))

    async def test_secret_values_never_reach_output_or_timeline(self):
        with tempfile.TemporaryDirectory() as root:
            db = Journal(Path(root))
            self.addCleanup(db.close)
            app = Harness(db, "halden")
            url = "https://private:private@private.invalid/api/private?private#private"
            args = dict(order_id="test", run_id=RUN, kind="new_product",
                        world=dict(TOKENS, mcp_url=url, webhook_secret="private"))
            with redirect_stdout(io.StringIO()) as stream:
                result = await app.submit(args, relay_run=RUN)
            self.assertEqual(result["message"], "unsafe_world_url")
            timeline = (export_run(db, RUN) / "timeline.jsonl").read_text()
            events = [json.loads(line) for line in timeline.splitlines()]
            self.assertEqual([e["kind"] for e in events], ["world_shape", "order_rejected"])
            self.assertEqual(events[0]["data"]["path"], "/api/<redacted>")
            for flag in ("query", "fragment", "userinfo"):
                self.assertTrue(events[0]["data"][flag])
            for value in ("private", *TOKENS.values()):
                self.assertNotIn(value, stream.getvalue() + timeline)

    def test_canonical_route_and_secret_minimization(self):
        world, kind = world_access(dict(TOKENS, mcp_url=PUBLIC, inbound_secret="unused"), RUN)
        self.assertEqual(world, dict(TOKENS, mcp_url=PUBLIC))
        self.assertEqual(kind, "canonical")

    def test_explicit_https_port(self):
        supplied = "https://SIMHOURS.10academy.org:443/api/mcp"
        world, _ = world_access(dict(TOKENS, mcp_url=supplied), RUN, relay_run=RUN)
        self.assertEqual(world["mcp_url"], PUBLIC)

    def test_reject_other_origins_even_with_matching_run(self):
        for url in ("https://other.invalid/api/mcp", "", None, ROUTE,
                    "http://simhours.10academy.org/api/mcp",
                    "https://simhours.10academy.org:444/api/mcp",
                    "https://simhours.10academy.org.invalid/api/mcp"):
            with self.subTest(url=url), self.assertRaises(Fault):
                world_access(dict(TOKENS, mcp_url=url), RUN, relay_run=RUN)

    def test_no_run_id_or_relay_path_on_world_calls(self):
        for suffix in ("/runs/" + RUN, "/relay", "/", "/../mcp"):
            with self.subTest(suffix=suffix), self.assertRaisesRegex(Fault, "world_path_mismatch"):
                world_access(dict(TOKENS, mcp_url=PUBLIC + suffix), RUN, relay_run=RUN)

    async def test_both_roles_use_the_shared_url_with_separate_bearer_headers(self):
        # Exercise the MCP client against an in-memory HTTP transport.
        requests = []

        def respond(request):
            body = json.loads(request.content)
            method = body["method"]
            requests.append((method, str(request.url), request.headers.get("Authorization")))
            if method == "notifications/initialized":
                return httpx.Response(202)
            if method == "initialize":
                result = {"protocolVersion": body["params"]["protocolVersion"],
                          "capabilities": {"tools": {}},
                          "serverInfo": {"name": "fixture", "version": "1"}}
            elif method == "tools/list":
                result = {"tools": []}
            else:
                raise AssertionError(method)
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": body["id"], "result": result})

        client = partial(httpx.AsyncClient, transport=httpx.MockTransport(respond))
        with tempfile.TemporaryDirectory() as root, patch("forgeflow.sim.gateway.httpx.AsyncClient", client):
            db = Journal(Path(root))
            try:
                app = Harness(db, "halden")
                world, _ = world_access(dict(TOKENS, mcp_url=PUBLIC), RUN, relay_run=RUN)
                for role in ("factory", "app"):
                    requests.clear()
                    async with app.services(world, RUN, role):
                        pass
                    self.assertIn("tools/list", [method for method, _, _ in requests])
                    self.assertEqual({url for _, url, _ in requests}, {PUBLIC})
                    self.assertEqual({auth for _, _, auth in requests}, {"Bearer " + TOKENS[role + "_token"]})
            finally:
                db.close()

    async def test_practice_accepts_shared_world_and_keeps_the_run_id(self):
        with tempfile.TemporaryDirectory() as root:
            db = Journal(Path(root))
            try:
                app = Harness(db, "practice")
                app.prepare = AsyncMock()
                args = dict(order_id="smoke", run_id=RUN, kind="new_product", client_name="Contract",
                            virtual_now="2026-12-14T11:00:00-05:00", world=dict(TOKENS, mcp_url=PUBLIC))
                reply = await app.dispatch(dict(tool="submit_order", args=args, run_id=RUN))
                self.assertTrue(reply["accepted"])
                await asyncio.gather(*app.jobs)
                self.assertEqual(app.prepare.await_args.args[1], RUN)
                self.assertEqual(app.prepare.await_args.args[3]["mcp_url"], PUBLIC)
            finally:
                db.close()

    def test_wrong_run_and_unsafe_paths(self):
        for supplied in (PUBLIC + "2", PUBLIC + "?test=fail", PUBLIC + "#secret",
                         "https://other.invalid/mcp", "https://user@simhours.10academy.org" + ROUTE):
            with self.assertRaises(Fault):
                world_access(dict(TOKENS, mcp_url=supplied), RUN, relay_run=RUN)
        with self.assertRaisesRegex(Fault, "order_run_mismatch"):
            world_access(dict(TOKENS, mcp_url=PUBLIC), RUN, relay_run="another")

    def test_no_token_substitutions(self):
        for field in TOKENS:
            with self.assertRaisesRegex(Fault, "missing_" + field):
                world_access({**TOKENS, field: "", "mcp_url": PUBLIC}, RUN)
        with self.assertRaisesRegex(Fault, "identical_world_tokens"):
            world_access(dict(TOKENS, app_token=TOKENS["factory_token"], mcp_url=PUBLIC), RUN)

    async def test_decline_reports_reason_without_secrets(self):
        with tempfile.TemporaryDirectory() as root:
            db = Journal(Path(root))
            try:
                app = Harness(db, "halden", "1234567")
                args = dict(order_id="original", run_id=RUN, kind="new_product",
                            client_name="Halden Trail", virtual_now="2026-12-13T18:00:00-05:00",
                            world=dict(TOKENS, mcp_url=PUBLIC, app_token=None))
                msg = dict(tool="submit_order", args=args, run_id=RUN)
                result = await app.dispatch(msg)
                self.assertEqual(result, {"accepted": False, "message": "missing_app_token"})
                self.assertFalse(app.jobs)
                evidence = (export_run(db, RUN) / "timeline.jsonl").read_text()
                self.assertNotIn(TOKENS["factory_token"], evidence)
                self.assertIn("missing_app_token", evidence)
                # The rejected order has no receipt. A corrected submission may proceed.
                app.prepare = AsyncMock()
                args["world"] = dict(TOKENS, mcp_url=PUBLIC)
                self.assertTrue((await app.dispatch(msg))["accepted"])
                await asyncio.gather(*app.jobs)
                self.assertEqual(app.prepare.await_args.args[3]["mcp_url"], PUBLIC)
            finally:
                db.close()
