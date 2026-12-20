"""No network. Check issue attribution, idempotence, stage accounting and payment guards."""

import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

from forgeflow.larkspur.audit import expected
from forgeflow.larkspur.rules import Policy
from forgeflow.sim.factory import Harness
from forgeflow.sim.gateway import Fault
from forgeflow.sim.journal import Journal
from forgeflow.sim.product_repo import ProductBot
from forgeflow.sim.products import Build
from forgeflow.sim.publish import Release
from forgeflow.sim.release_gate import check_money
from forgeflow.sim.stages import measured


class ProductChecks(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db = Journal(Path(self.enterContext(tempfile.TemporaryDirectory())))
        self.addCleanup(self.db.close)
        self.bot = ProductBot("fixture-bot", "unit-test-only")
        self.user = dict(login="fixture-bot", id=41)
        self.repo = None
        self.issue = None
        self.file = None
        self.writes = []

    def github(self, req):
        path = req.url.path
        if req.method == "GET":
            if path == "/user":
                data = self.user
            elif path.endswith("/issues"):
                data = [self.issue] if self.issue else []
            elif path.endswith("/commits"):
                data = [dict(sha="b"*40, commit=dict(message=self.file["message"]))]
            elif "/contents/" in path:
                data = self.file
            else:
                data = self.repo
            return httpx.Response(404 if data is None else 200, json=data)
        self.writes.append(req.method)
        body = json.loads(req.content)
        if path == "/user/repos":
            self.repo = dict(owner=self.user, **body)
            data = self.repo
        elif path.endswith("/issues"):
            self.issue = dict(user=self.user, number=12, **body)
            data = self.issue
        else:
            self.file = body
            data = {"commit": {"sha": "b"*40}}
        return httpx.Response(201, json=data)

    async def archive(self, mode="larkspur", source="x=1"):
        return await self.bot.archive(mode, "run-123", "order", "1.0.0", "a"*40,
                                      source, transport=httpx.MockTransport(self.github))

    async def test_private_repo_issue_commit_and_retry(self):
        receipt = await self.archive()
        self.assertTrue(self.repo["private"])
        self.assertIn("run-123 (#12)", self.file["message"])
        self.assertEqual(await self.archive(), receipt)
        self.assertEqual(self.writes, ["POST", "POST", "PUT"])
        with self.assertRaisesRegex(Fault, "product_file_conflict"):
            await self.archive(source="changed")

    async def test_existing_issue_must_still_link_the_checked_source(self):
        await self.archive()
        self.issue["body"] = self.issue["body"].replace("a"*40, "c"*40)
        with self.assertRaisesRegex(Fault, "product_issue_conflict"):
            await self.archive()
        self.assertEqual(self.writes, ["POST", "POST", "PUT"])

    async def test_wrong_bot_stops_before_creation(self):
        self.user["login"] = "different"
        with self.assertRaisesRegex(Fault, "wrong_bot_identity"):
            await self.archive()
        self.assertFalse(self.writes)
        with self.assertRaises(Fault):
            ProductBot("ibso99", "fixture")

    async def test_refuse_public_repository(self):
        await self.archive()
        self.repo["private"] = False
        with self.assertRaisesRegex(Fault, "unsafe_product_repo"):
            await self.archive()

    async def test_halden_gate_then_archive(self):
        h = Harness(self.db, "halden", "a"*40)
        h.bot = self.bot
        release = Release("run-123", "order", "p", "1.0.0", "a"*40, False)
        build = Build("Halden", "", "", "1.0.0", False, "order")
        original = self.bot.archive

        async def local(*args):
            return await original(*args, transport=httpx.MockTransport(self.github))

        with patch.object(ProductBot, "archive", side_effect=local):
            result = await h.check_candidate(release, build, asyncio.get_running_loop().time()+10)
        self.assertEqual(result.commit, "b"*40)
        self.assertEqual(self.db.get("run-123", "product_archive", "order")["issue"], 12)

    def test_boundary_mutation_blocks_candidate(self):
        policy = Policy.model_validate(expected("first"))
        check_money(policy)
        with patch("forgeflow.sim.release_gate.compensation", return_value=("refund", 1, True)):
            with self.assertRaisesRegex(Fault, "claim_boundary_failed"):
                check_money(policy)

    def test_meter_does_not_double_count_or_invent_spend(self):
        with measured(self.db, "R", "P", "prepare", "rev"):
            self.db.log("R", "model_usage", cost_usd="0.003", total_tokens=17, model="m")
            self.db.log("R", "model", tokens=17, model="m")
        with self.assertRaises(ValueError):
            with measured(self.db, "R", "P", "prepare", "rev"):
                self.db.log("R", "model_usage", cost_usd=None, total_tokens=None, model="m")
                raise ValueError
        one, two = [json.loads(r[0]) for r in self.db.db.execute(
            "SELECT value FROM evidence WHERE kind='stage' ORDER BY seq")]
        self.assertEqual((one["cost_usd"], one["total_tokens"]), ("0.003", 17))
        self.assertEqual((two["outcome"], two["cost_usd"]), ("failed", None))
