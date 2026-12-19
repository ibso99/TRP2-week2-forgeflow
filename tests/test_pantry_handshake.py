"""Inject startup faults before the first real loopback Pantry build."""

import asyncio
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from mcp import ClientSession, McpError
from mcp.types import ErrorData

from pantry_fixture import PantryTeam
from rehearse_field import Reviewer
from rehearse_pantry import APP, FACTORY, NOW, RUN, LocalPantry, serve
from forgeflow.sim.factory import Harness
from forgeflow.sim.handshake import setup_error
from forgeflow.sim.journal import Journal
from forgeflow.sim.report import export_run


def rpc(code, message):
    return McpError(ErrorData(code=code, message=message))


class Classification(unittest.TestCase):
    def test_temporary(self):
        for code, text in ((-32000, "Connection closed"), (-32020, "Temporarily unavailable"),
                           (-32603, "Internal error"), (408, "Timeout"), (503, "Busy")):
            self.assertTrue(setup_error(rpc(code, text)).retryable)

    def test_permanent_or_unknown(self):
        for code, text in ((401, "Denied"), (-32000, "Unknown"), (-32603, "Expired token"),
                           (-32602, "Invalid params"), (-32601, "Method not found"),
                           (-32000, "Unauthorized, try again later")):
            self.assertFalse(setup_error(rpc(code, text)).retryable)

    def test_nested_exception_group(self):
        mixed = ExceptionGroup("outer", [TimeoutError(), ExceptionGroup("mixed", [
            rpc(-32602, "Invalid params"), rpc(-32000, "Connection closed")])])
        self.assertEqual(setup_error(mixed).number, -32602)
        self.assertFalse(setup_error(mixed).retryable)


class Startup(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db = Journal(Path(self.enterContext(tempfile.TemporaryDirectory())))
        self.addCleanup(self.db.close)

    async def launch(self, method, faults):
        local = LocalPantry(self.db)
        local.people = PantryTeam(self.db)
        original = getattr(ClientSession, method)
        errors = list(faults)
        tries = 0

        async def inject(session, *args, **kwargs):
            nonlocal tries
            tries += 1
            if errors:
                raise errors.pop(0)
            return await original(session, *args, **kwargs)

        output = io.StringIO()
        async with serve(local.app) as origin:
            harness = Harness(self.db, "larkspur", "abcdef1", local_origin=origin,
                              field=True, router=Reviewer())
            args = dict(order_id="b", run_id=RUN, product_id="desk", kind="new_product",
                        client_name="Larkspur Pantry", virtual_now=NOW, request_text="Build",
                        world=dict(mcp_url=origin+"/mcp", factory_token=FACTORY, app_token=APP))
            with patch.object(ClientSession, method, inject), redirect_stdout(output):
                self.assertTrue((await harness.submit(args, relay_run=RUN))["accepted"])
                await asyncio.gather(*tuple(harness.jobs))
        timeline = (export_run(self.db, RUN) / "timeline.jsonl").read_text()
        self.assertNotIn("PRIVATE-MARKER", output.getvalue() + timeline)
        events = [json.loads(line) for line in timeline.splitlines()]
        setup = [e["data"] for e in events if e["kind"] == "world_setup"]
        return tries, local, setup

    async def test_initialize_recovers(self):
        tries, local, setup = await self.launch("initialize", [rpc(-32000, "Connection closed")])
        self.assertEqual(tries, 3)  # Failed session, discovery, release
        self.assertEqual(len(local.releases), 1)
        self.assertEqual(len(local.people.asked), 9)
        self.assertEqual(setup[0]["stage"], "initialize")

    async def test_catalog_recovers(self):
        tries, local, setup = await self.launch("list_tools", [rpc(503, "PRIVATE-MARKER")])
        self.assertEqual(tries, 3)
        self.assertEqual(len(local.releases), 1)
        self.assertEqual(len(set(local.people.asked)), 9)
        self.assertEqual(setup[0]["stage"], "tools_list")
        self.assertEqual(setup[0]["rpc_code"], 503)

    async def test_access_denied_no_retry(self):
        tries, local, setup = await self.launch("list_tools", [rpc(403, "PRIVATE-MARKER")])
        self.assertEqual(tries, 1)
        self.assertEqual(len(local.releases), 0)
        self.assertFalse(setup[0]["retryable"])

    async def test_stops_after_one_reconnect(self):
        tries, local, setup = await self.launch("initialize", [rpc(503, "Busy"), rpc(503, "Busy")])
        self.assertEqual(tries, 2)
        self.assertEqual(len(setup), 2)
        self.assertEqual(len(local.releases), 0)

    async def test_never_retry_after_yield(self):
        local = LocalPantry(self.db)
        async with serve(local.app) as origin:
            harness = Harness(self.db, "larkspur", "abcdef1", local_origin=origin,
                              field=True, router=Reviewer())
            try:
                async with harness.services(dict(mcp_url=origin+"/mcp",factory_token=FACTORY),
                                            RUN, "factory"):
                    raise rpc(503, "Busy")
            except* McpError:
                pass
            self.assertEqual(self.db.db.execute(
                "SELECT count(*) FROM evidence WHERE kind='world_setup'").fetchone()[0], 0)

    async def test_two_catalog_transport_errors_then_real_loopback_release(self):
        import httpx
        tries, local, setup = await self.launch(
            "list_tools", [httpx.ReadTimeout("PRIVATE-MARKER"), httpx.ReadTimeout("PRIVATE-MARKER")]
        )
        self.assertEqual(tries, 4)
        self.assertEqual([item["stage"] for item in setup], ["tools_list"] * 2)
        self.assertEqual([item["exception"] for item in setup], ["ReadTimeout"] * 2)
        self.assertEqual(len(local.releases), 1)
        self.assertEqual(len(local.people.asked), 9)
