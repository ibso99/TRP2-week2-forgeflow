"""Start both sides on loopback and exercise the actual MCP transports."""

import asyncio
import hmac
import json
import logging
import secrets
import socket
import tempfile
import time
import unittest
from contextlib import AsyncExitStack, asynccontextmanager
from pathlib import Path

import httpx
import uvicorn
from mcp.server.fastmcp import FastMCP
from starlette.requests import Request

from forgeflow.config import Settings
from forgeflow.probe import probe, signed_session
from forgeflow.server import create_app
from forgeflow.store import Store

NOW = "2026-12-14T12:00:00Z"
REPO = "https://example.invalid/test-fixture"


@asynccontextmanager
async def serve(app):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        config = uvicorn.Config(app, log_level="error", access_log=False, ws="none")
        server = uvicorn.Server(config)
        task = asyncio.create_task(server.serve(sockets=[sock]))
        try:
            async with asyncio.timeout(5):
                while not server.started:
                    if task.done():
                        await task
                        raise RuntimeError("Server did not start")
                    await asyncio.sleep(0.01)
            yield f"http://127.0.0.1:{sock.getsockname()[1]}"
        finally:
            server.should_exit = True
            await task


class PracticeWorld:
    def __init__(self):
        self.releases = []
        self.changes = []
        self.auth = set()
        self.reject_change = False
        self.ready = asyncio.Event()
        self.ready.set()
        world = FastMCP("Local practice world", stateless_http=True, json_response=True)

        @world.tool()
        async def view() -> dict:
            await self.ready.wait()
            return {"virtual_now": NOW, "people": []}

        @world.tool()
        async def ask_person(persona_id: str, question: str) -> dict:
            raise AssertionError("Phase 1 must not use the interview quota")

        @world.tool()
        async def mark_build_complete(order_id: str, release: dict) -> dict:
            self.releases.append((order_id, release))
            return {"ok": True}

        @world.tool()
        async def report_change_live(order_id: str, version: str, commit_sha: str) -> dict:
            self.changes.append((order_id, version, commit_sha))
            return {"ok": not self.reject_change}

        self.app = world.streamable_http_app()

        async def capture(scope, receive, send):
            if scope["type"] == "http":
                self.auth.add(Request(scope).headers.get("authorization"))
            await self.app(scope, receive, send)

        self.endpoint = capture


class ContractTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        logging.getLogger("asyncio").setLevel(logging.WARNING)
        logging.getLogger("mcp").setLevel(logging.CRITICAL)
        logging.getLogger("httpx").setLevel(logging.ERROR)
        stack = AsyncExitStack()
        self.addAsyncCleanup(stack.aclose)
        self.directory = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.secret = secrets.token_urlsafe()
        self.world = PracticeWorld()
        base = await stack.enter_async_context(serve(self.world.endpoint))
        self.settings = Settings(
            self.secret, self.directory, REPO, "1" * 40, (base.split("//")[1],),
            contract_check=True, local_world=True,
        )
        self.base = await stack.enter_async_context(serve(create_app(self.settings)))
        self.url = self.base + "/mcp"
        self.order = dict(
            order_id="o1", run_id="r1", kind="new_product", client_name="Diagnostic",
            request_text="Test", virtual_now=NOW,
            world=dict(mcp_url=base + "/mcp", factory_token="test-factory-only",
                       app_token="test-app-only", expires_at="2099-01-01T00:00:00Z"),
            model_gateway={"api_key": "test-gateway-only"},
        )

    async def call(self, name, **args):
        limit = {"submit_order": 10, "deliver": 60}.get(name, 5)
        async with asyncio.timeout(limit), signed_session(self.url, self.secret) as session:
            result = await session.call_tool(name, args)
        self.assertFalse(result.isError, result.content)
        self.assertIsInstance(result.structuredContent, dict)
        return result.structuredContent

    async def wait_for_order(self, order="o1", expected="live"):
        async with asyncio.timeout(5):
            while True:
                status = await self.call("order_status", order_id=order)
                if status["state"] in {"live", "failed"}:
                    self.assertEqual(status["state"], expected, status)
                    return status
                await asyncio.sleep(0.02)

    async def start_product(self):
        product = (await self.call("submit_order", **self.order))["product_id"]
        status = await self.wait_for_order()
        self.delivery = dict(product_id=product, request_id="d1", kind="ticket.created",
                             payload={"text": "test-payload-only"}, virtual_now=NOW)
        self.change = dict(self.order, order_id="o2", kind="change", product_id=product)
        return status["release"]["version"]

    async def test_signed_handshake_and_shapes(self):
        info = await probe(self.url, self.secret)
        self.assertEqual(info.contract_version, "1")
        async with signed_session(self.url, self.secret) as session:
            tools = (await session.list_tools()).tools
        expected = {
            "describe": set(),
            "submit_order": {"order_id", "run_id", "kind", "client_name", "request_text",
                             "world", "virtual_now"},
            "order_status": {"order_id"},
            "deliver": {"product_id", "request_id", "kind", "virtual_now", "payload"},
        }
        for tool in tools:
            self.assertEqual(set(tool.inputSchema.get("required", [])), expected[tool.name])
        self.assertEqual((await self.call("order_status", order_id="absent"))["state"], "failed")

    async def test_async_duplicate_order_and_separate_tokens(self):
        self.world.ready.clear()
        try:
            calls = (self.call("submit_order", **self.order) for _ in range(4))
            results = await asyncio.gather(*calls)
            self.assertTrue(all(result == results[0] for result in results))
            self.assertIn((await self.call("order_status", order_id="o1"))["state"],
                          {"queued", "discovering"})
        finally:
            self.world.ready.set()
        await self.wait_for_order()
        self.assertEqual(len(self.world.releases), 1)
        self.assertEqual(self.world.auth, {"Bearer test-factory-only"})

    async def test_version_switch_replay_and_persistence(self):
        version = await self.start_product()
        results = await asyncio.gather(*(self.call("deliver", **self.delivery) for _ in range(6)))
        self.assertEqual(results[0]["status"], "handled")
        self.assertTrue(all(result == results[0] for result in results))
        self.assertEqual(results[0]["served_by_version"], version)
        self.world.ready.clear()
        try:
            await self.call("submit_order", **self.change)
            during = await self.call("deliver", **dict(self.delivery, request_id="during"))
            self.assertEqual(during["served_by_version"], version)
        finally:
            self.world.ready.set()
        changed = await self.wait_for_order("o2")
        self.assertEqual(len(self.world.changes), 1)
        new = await self.call("deliver", **dict(self.delivery, request_id="d2"))
        self.assertNotEqual(version, new["served_by_version"])
        self.assertEqual(changed["release"]["version"], new["served_by_version"])
        self.assertEqual(await self.call("deliver", **self.delivery), results[0])
        db = Store(self.directory)
        replay = db.deliver(self.delivery["product_id"], "d1", "different", NOW)
        self.assertEqual(replay.model_dump(), results[0])
        with db.transaction() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM deliveries").fetchone()[0], 3)
        for file in self.directory.glob("factory.sqlite3*"):
            for value in ["test-app-only", "test-factory-only", "test-gateway-only",
                          "test-payload-only", self.secret]:
                self.assertNotIn(value.encode(), file.read_bytes())

    async def test_failed_change_restores_previous_route(self):
        version = await self.start_product()
        self.world.reject_change = True
        await self.call("submit_order", **self.change)
        await self.wait_for_order("o2", "failed")
        replayed = await self.call("deliver", **self.delivery)
        self.assertEqual(replayed["served_by_version"], version)

    async def test_untrusted_world_and_unknown_product(self):
        self.order["world"]["mcp_url"] = "https://example.invalid/mcp"
        self.assertFalse((await self.call("submit_order", **self.order))["accepted"])
        bad = await self.call("deliver", product_id="missing", request_id="r",
                              virtual_now=NOW, kind="ping", payload={})
        self.assertEqual(bad["status"], "rejected")
        self.assertFalse(self.world.auth)

    async def test_signature_failures_and_health(self):
        async with httpx.AsyncClient(base_url=self.base, trust_env=False) as client:
            self.assertEqual((await client.get("/healthz")).status_code, 200)
            raw = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"}).encode()
            self.assertEqual((await client.post("/mcp", content=raw)).status_code, 401)
            for age, token, extra in [(301, self.secret, b""), (-320, self.secret, b""),
                                      (0, "wrong", b""), (0, self.secret, b" ")]:
                stamp = str(int(time.time()) - age)
                digest = hmac.digest(self.secret.encode(), stamp.encode() + b"." + raw, "sha256")
                headers = {"Authorization": "Bearer " + token,
                           "X-SimHours-Signature": f"t={stamp},v1={digest.hex()}"}
                response = await client.post("/mcp", headers=headers, content=raw + extra)
                self.assertEqual(response.status_code, 401)


class LocalHaldenTests(unittest.IsolatedAsyncioTestCase):
    async def test_signed_ticket_change_and_approval(self):
        from forgeflow.halden.desk import Desk
        from forgeflow.halden.models import Change

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            key = secrets.token_urlsafe()
            desk = Desk(root / "local.sqlite3")
            app = create_app(Settings(key, root, REPO, "", ()), local_desk=desk)
            async with serve(app) as url, signed_session(url + "/mcp", key) as session:
                async def deliver(request, payload, kind="ticket.created"):
                    result = await session.call_tool("deliver", dict(
                        product_id="halden-local", request_id=request, virtual_now=NOW,
                        kind=kind, payload=payload,
                    ))
                    self.assertFalse(result.isError)
                    return result.structuredContent

                case = dict(ticket_id="t1", order_id="o1", opened_at=NOW,
                            delivered_on="2026-12-01",
                            items=[dict(line_id="j", paid_cents=18000, original_unused=True)])
                first = await deliver("d1", case)
                self.assertEqual(first["served_by_version"], "halden-v1")
                self.assertEqual(first["status"], "handled")
                desk.handle(Change(request_id="switch", virtual_now=NOW))
                self.assertEqual(await deliver("d1", case), first)
                pending = await deliver("d2", dict(case, ticket_id="t2", order_id="o2"))
                self.assertEqual(pending["status"], "deferred")
                self.assertEqual(pending["served_by_version"], "halden-v2")
                key = json.loads(pending["summary"])["approval_id"]
                decision = dict(approval_id=key, event_id="event", approved=True)
                approved = await deliver("d3", decision, "approval.decided")
                self.assertEqual(approved["status"], "handled")
                await deliver("d4", decision, "approval.decided")
                self.assertEqual([e["cents"] for e in desk.effects()], [17200, 17200])
                result = await deliver("d5", {"message": "approve", "approved": True})
                self.assertEqual(result["status"], "rejected")
