"""Simulate each return path of the optional two-request OpenRouter check."""
import asyncio
import io
import json
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

import httpx

from check_phase15_model import RUN, check
from forgeflow.larkspur.language import confirm_intent
from forgeflow.larkspur.rules import Request
from forgeflow.sim.gateway import Fault
from forgeflow.sim.journal import Journal
from forgeflow.sim.openrouter import OpenRouter


class ProbeDiagnostics(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.db = Journal(Path(self.enterContext(TemporaryDirectory())))
        self.addCleanup(self.db.close)
        self.sent = []
        self.router = OpenRouter("fake-credential", self.db, transport=httpx.MockTransport(self.reply))
        self.addAsyncCleanup(self.router.close)

    async def reply(self, request):
        self.assertEqual(request.method, "POST")
        body = json.loads(request.content)
        self.sent.append(body["messages"][1]["content"])
        self.assertNotIn("fictional", self.sent[-1])
        self.assertNotIn("fake-credential", str(body))
        self.assertEqual(body["response_format"]["json_schema"]["name"], "Intent")
        self.assertEqual(body["max_tokens"], 768)
        action = self.first if len(self.sent) == 1 else "pause"
        if action == "timeout":
            await asyncio.Future()
        if action == "503":
            return httpx.Response(503, text="fake-credential")
        content = json.dumps({"action": action})
        return httpx.Response(200, json={
            "usage": {"cost": 0.00004, "total_tokens": 150},
            "choices": [{"finish_reason": "length" if action == "short" else "stop",
                         "message": {"content": content}}],
        })

    async def run_probe(self, first, reason):
        self.first = first
        buf = io.StringIO()
        with redirect_stdout(buf):
            if first == "skip":
                await check(self.db, self.router, intents_only=True)
            else:
                with self.assertRaisesRegex(Fault, "intent_probe_incomplete"):
                    await check(self.db, self.router, intents_only=True)
        lines = buf.getvalue().splitlines()
        self.assertEqual(self.sent, ["i would like to pass on next week's box",
                                     "take a break for two weeks"])
        self.assertIn(reason, lines[0])
        self.assertIn("expected pause | got pause", lines[1])
        self.assertIn("Intent usage records 2", lines[2])
        self.assertNotIn("fake-credential", buf.getvalue())
        if first != "skip":
            self.assertIn("got review", lines[0])
            self.assertNotIn("check passed", buf.getvalue())
        return lines

    async def test_two_requests_no_policy_repeat(self):
        lines = await self.run_probe("skip", "confirmed")
        self.assertIn("reported USD 0.00008", lines[2])

    async def test_model_abstention(self):
        await self.run_probe("review", "model_review")

    async def test_model_disagreement(self):
        await self.run_probe("pause", "model_disagreement")

    async def test_length_limit(self):
        await self.run_probe("short", "model_incomplete")

    async def test_bad_schema(self):
        await self.run_probe("pay", "model_invalid_output")

    async def test_http_error(self):
        lines = await self.run_probe("503", "model_http_503")
        self.assertIn("unconfirmed 1", lines[2])

    async def test_timeout_is_not_a_refusal(self):
        with patch("forgeflow.larkspur.language.INTENT_TIMEOUT", 0.04):
            lines = await self.run_probe("timeout", "intent_timeout")
        self.assertIn("unconfirmed 1", lines[2])

    async def test_allowlist_cannot_leak_address(self):
        svc = SimpleNamespace(source=SimpleNamespace(router=self.router), journal=self.db, run=RUN)
        req = await confirm_intent(svc, "home at 17 private road", Request(action="skip"))
        self.assertEqual(req.action, "review")
        self.assertFalse(self.sent)
        raw = self.db.db.execute("SELECT value FROM evidence WHERE kind='schedule_intent'").fetchone()[0]
        self.assertEqual(json.loads(raw)["reason"], "input_blocked")
        self.assertNotIn("private", raw)

    async def test_exhausted_budget_never_sent(self):
        self.router.limit = 0
        buf = io.StringIO()
        with redirect_stdout(buf), self.assertRaisesRegex(Fault, "intent_probe_incomplete"):
            await check(self.db, self.router, intents_only=True)
        self.assertEqual(buf.getvalue().count("model_budget_exhausted"), 2)
        self.assertFalse(self.sent)
