"""All model calls stay on an in-memory HTTP transport."""

import asyncio
import json
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import httpx

from forgeflow.sim.intent import classify, interpret
from forgeflow.sim.journal import Journal
from forgeflow.sim.openrouter import BASE, OpenRouter, Probe
from forgeflow.sim.report import export_run
from forgeflow.sim.responses import Fault


def completion(content='{"action":"skip"}', cost=0.0002):
    return {"choices": [{"finish_reason": "stop", "message": {"content": content}}],
            "usage": {"total_tokens": 99, "cost": cost}}


class Routing(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db = Journal(Path(self.enterContext(tempfile.TemporaryDirectory())))
        self.addCleanup(self.db.close)
        self.calls = []
        self.status = 200
        self.response = completion()
        self.secret = "sk-or-example-private"

    def client(self, budget="0.05"):
        async def fake(request):
            self.calls.append(request)
            await asyncio.sleep(0)
            if self.status == 0:
                raise httpx.ReadTimeout(self.secret)
            return httpx.Response(self.status, json=self.response)

        router = OpenRouter(self.secret, self.db, budget, transport=httpx.MockTransport(fake))
        self.addAsyncCleanup(router.close)
        return router

    async def test_key_read_and_optional_probe(self):
        router = self.client()
        self.response = {"data": {"limit_remaining": 0.012}}
        self.assertEqual(await router.remaining(), Decimal("0.012"))
        self.assertEqual(router.limit, Decimal("0.012"))
        self.assertEqual([(req.method, str(req.url)) for req in self.calls], [("GET", BASE + "/key")])
        self.response = completion()
        self.assertEqual(await router.probe("R"), (99, Decimal("0.0002")))
        request = self.calls[-1]
        self.assertEqual(request.headers["Authorization"], "Bearer " + self.secret)
        self.assertEqual(str(request.url), BASE + "/chat/completions")
        payload = json.loads(request.content)
        self.assertEqual(payload["provider"]["max_price"]["request"], 0)
        self.assertEqual(payload["response_format"]["type"], "json_schema")
        self.assertEqual(Decimal(self.db.get("R", "openrouter", "allocated")), Decimal("0.0002"))
        log = (export_run(self.db, "R") / "timeline.jsonl").read_text()
        self.assertNotIn(self.secret, log)
        self.assertNotIn("Please skip", log)
        self.assertIn("cost_usd", log)

    async def test_unlimited_key_does_not_remove_local_limit(self):
        router = self.client("0")
        self.response = {"data": {"limit_remaining": None}}
        self.assertIsNone(await router.remaining())
        with self.assertRaisesRegex(Fault, "model_budget_exhausted"):
            await router.probe("R")
        self.assertEqual(len(self.calls), 1)

    async def test_configurable_stage_and_redaction(self):
        with patch.dict("os.environ", FORGEFLOW_MODEL_VERIFY="vendor/model"):
            router = self.client()
        await router.structured("R", "verify", "Classify.", "hello a@b.com Bearer abc", Probe)
        body = json.loads(self.calls[0].content)
        self.assertEqual(body["model"], "vendor/model")
        self.assertNotIn("a@b.com", str(body))
        self.assertNotIn("Bearer abc", str(body))

    async def test_unknown_billing_keeps_reservation_across_restarts(self):
        router = self.client("0.004")
        self.status = 0
        with self.assertRaisesRegex(Fault, "^model_unreachable$"):
            await router.probe("R")
        with self.assertRaisesRegex(Fault, "model_budget_exhausted"):
            await self.client("0.004").probe("R")
        self.assertEqual(len(self.calls), 1)

    async def test_atomic_concurrent_budget(self):
        router = self.client("0.004")
        outcomes = await asyncio.gather(router.probe("R"), router.probe("R"), return_exceptions=True)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(sum(isinstance(x, Fault) for x in outcomes), 1)

    async def test_reject_malformed_structured_output_and_missing_usage(self):
        router = self.client()
        for response in (completion("oops"), completion('{"action":"skip","pay":100}'),
                         completion(cost=None), completion(cost=-3), {"choices": []}):
            self.response = response
            with self.assertRaises(Fault):
                await router.probe("R")

    async def test_http_errors_are_sanitized_and_never_retried(self):
        router = self.client()
        self.response = {"error": {"message": self.secret}}
        for i, code in enumerate((302, 401, 402, 429, 503), 1):
            self.status = code
            with self.assertRaisesRegex(Fault, f"^model_http_{code}$"):
                await router.probe("R")
            self.assertEqual(len(self.calls), i)

    async def test_budget_validation_and_stop(self):
        for invalid in ("NaN", "-1", "Infinity", "abc"):
            with self.assertRaises(Fault):
                self.client(invalid)
        (self.db.root / "STOP").touch()
        with self.assertRaisesRegex(Fault, "stopped"):
            await self.client().probe("R")
        self.assertFalse(self.calls)

    async def test_existing_rules_first_then_openrouter(self):
        svc = SimpleNamespace(journal=self.db, run="R", router=self.client())
        self.assertEqual((await classify("Unused, refund please.", svc)).choice, "refund")
        self.assertEqual(len(self.calls), 0)
        self.response = completion(interpret("Please give store credit").model_dump_json())
        self.assertEqual((await classify("I prefer a voucher.", svc)).choice, "credit")
        self.status = 402
        text = "Could I send it back?"
        self.assertEqual(await classify(text, svc), interpret(text))
        self.assertEqual(len(self.calls), 2)
