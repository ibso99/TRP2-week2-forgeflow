"""Exercise the actual OpenRouter client against a simulated HTTP provider."""

import io
import json
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx
from pydantic import ValidationError

from check_pantry_model import exercise
from forgeflow.larkspur.review import implementation, verdict_schema
from forgeflow.larkspur.workflow_demo import EXAMPLE
from forgeflow.sim.gateway import Fault
from forgeflow.sim.journal import Journal
from forgeflow.sim.openrouter import OpenRouter


class Contract(unittest.TestCase):
    def test_schema_requires_every_verdict_and_no_others(self):
        schema = verdict_schema(("missing", "spoiled"))
        for invalid in [
            {}, {"missing": "covered"}, {"hold": []},
            {"missing": "covered", "spoiled": "covered", "skip": "covered"},
            {"missing": "covered", "spoiled": "maybe"},
        ]:
            with self.subTest(invalid=invalid), self.assertRaises(ValidationError):
                schema.model_validate(invalid)

    def test_uses_runtime_values_not_demo_constants(self):
        changed = EXAMPLE.model_copy(update={
            "approval_limit": 876, "approve_at_limit": True, "complaint_hours": 36,
            "allow_at_cutoff": True, "spoiled": "refund", "missing": "credit",
        })
        actual = implementation(changed, {"missing", "spoiled"})
        self.assertIn("at or above €8.76", actual["checks"])
        self.assertIn("36 hours", actual["checks"])
        self.assertIn("explicit customer consent", actual["missing"])
        self.assertIn("Refund", actual["spoiled"])
        self.assertIn("up to and including", implementation(changed, {"skip"})["checks"])


class ModelProbe(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.db = Journal(Path(self.enterContext(TemporaryDirectory())))
        self.addCleanup(self.db.close)
        self.responses = {}
        self.requests = {}
        self.out = io.StringIO()
        self.router = OpenRouter("fake-private-key", self.db, transport=httpx.MockTransport(self.reply))
        self.addAsyncCleanup(self.router.close)

    def reply(self, request):
        self.assertEqual(str(request.url), "https://openrouter.ai/api/v1/chat/completions")
        body = json.loads(request.content)
        self.assertNotIn("fake-private-key", str(body))
        spec = body["response_format"]["json_schema"]
        self.assertTrue(spec["strict"])
        self.assertFalse(spec["schema"]["additionalProperties"])
        if spec["name"] == "Priorities":
            reply = {"topics": []}
        else:
            data = json.loads(body["messages"][1]["content"])
            actions = tuple(data["actions"])
            self.requests[actions] = data
            self.assertEqual(spec["schema"]["required"], list(actions))
            reply = self.responses.get(actions, dict.fromkeys(actions, "covered"))
        return httpx.Response(200, json={
            "usage": {"cost": 0.00004, "total_tokens": 320},
            "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(reply)}}],
        })

    async def test_covered_actions(self):
        with redirect_stdout(self.out):
            await exercise(self.db, self.router)
        output = self.out.getvalue()
        self.assertEqual(output.count("verify | ok"), 3)
        self.assertIn("Pantry review passed", output)
        self.assertEqual(output.count("| covered"), 4)
        self.assertIn("strictly before", self.requests[("skip",)]["implementation"]["checks"])
        self.assertIn("grouped by action", self.requests[("report",)]["implementation"]["report"])
        claims = self.requests[("missing", "spoiled")]["implementation"]
        self.assertIn("explicit customer consent", claims["spoiled"])
        self.assertIn("above €10.00", claims["checks"])
        self.assertIn("Refund", claims["missing"])
        self.assertNotIn("€10.00", output)

    async def test_only_missing_reproduces_failure_with_diagnostics(self):
        # The observed action set is real. These reason codes are test inputs.
        self.responses = {
            ("missing", "spoiled"): {"missing": "covered", "spoiled": "unsupported_condition"},
            ("skip",): {"skip": "conflicting_rule"},
            ("report",): {"report": "unclear_evidence"},
        }
        with redirect_stdout(self.out), self.assertRaisesRegex(Fault, "review_probe_incomplete"):
            await exercise(self.db, self.router)
        output = self.out.getvalue()
        self.assertIn("Before review | missing, report, skip, spoiled", output)
        self.assertIn("Enabled | missing\n", output)
        self.assertIn("Review | spoiled | unsupported_condition", output)
        self.assertIn("Review | skip | conflicting_rule", output)
        self.assertIn("Review | report | unclear_evidence", output)
        self.assertNotIn("Pantry review passed", output)

    async def test_incomplete_response_cannot_enable_sibling(self):
        self.responses[("missing", "spoiled")] = {"missing": "covered"}
        with redirect_stdout(self.out), self.assertRaisesRegex(Fault, "review_probe_incomplete"):
            await exercise(self.db, self.router)
        self.assertIn("Review | missing | model_invalid_output", self.out.getvalue())
        self.assertIn("Review | spoiled | model_invalid_output", self.out.getvalue())
        self.assertIn("Enabled | report, skip", self.out.getvalue())

    async def test_unknown_action_blocks_group_and_hides_untrusted_content(self):
        self.responses[("skip",)] = {"skip": "covered", "cancel": "untrusted-output"}
        with redirect_stdout(self.out), self.assertRaisesRegex(Fault, "review_probe_incomplete"):
            await exercise(self.db, self.router)
        self.assertIn("Review | skip | model_invalid_output", self.out.getvalue())
        self.assertNotIn("untrusted-output", self.out.getvalue())

    async def test_all_held_still_prints_reasons(self):
        for group in [("skip",), ("report",), ("missing", "spoiled")]:
            self.responses[group] = dict.fromkeys(group, "conflicting_rule")
        with redirect_stdout(self.out), self.assertRaisesRegex(Fault, "review_probe_incomplete"):
            await exercise(self.db, self.router)
        self.assertEqual(self.out.getvalue().count("conflicting_rule"), 4)
        self.assertIn("Enabled | none", self.out.getvalue())
