"""Check registration defaults, discovery compatibility and recovery."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from forgeflow.config import Settings
from forgeflow.models import Release, World
from forgeflow.server import Factory
from forgeflow.store import Store
from forgeflow.world import Discovery


class SettingsTests(unittest.TestCase):
    def test_only_explicit_https_hosts(self):
        cfg = Settings("secret", Path("."), "https://example.invalid/repo", "", ("world.test",))
        self.assertTrue(cfg.permits("https://world.test/mcp"))
        for url in ("http://world.test/mcp", "https://world.test.other/mcp",
                    "https://world.test:8443/mcp", "https://me@world.test/mcp",
                    "https://127.0.0.1/mcp", "https://world.test:bad/mcp"):
            with self.subTest(url=url):
                self.assertFalse(cfg.permits(url))

    def test_fail_closed_without_settings(self):
        with patch.dict("os.environ", {}, clear=True), self.assertRaises(ValueError):
            Settings.from_env()
        with self.assertRaises(ValueError):
            Settings("a", Path("."), "https://example.invalid/repo", "", (), contract_check=True)

    def test_discovery_aliases(self):
        for overview, ask, field in (("view", "ask_person", "persona_id"),
                                     ("world_brief", "world_ask", "person_id")):
            tools = {overview: {}, ask: {"properties": {field: {}, "question": {}}}}
            self.assertEqual(Discovery.resolve(tools), Discovery(overview, ask, field))
        with self.assertRaises(ValueError):
            Discovery.resolve({"view": {}, "ask_person": {"properties": {}}})

    def test_recover_interrupted_activation(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp))
            receipt, _ = store.accept("o", "run", "new_product", None)
            release = Release(product_id=receipt.product_id, version="v1",
                              repo_url="https://example.invalid/repo", commit_sha="1" * 40)
            store.activate("o", release)
            reopened = Store(Path(tmp))
            self.assertEqual(reopened.status("o").state, "failed")
            result = reopened.deliver(receipt.product_id, "d", "ping", "2026-12-14T00:00:00Z")
            self.assertEqual(result.status, "rejected")


class RegistrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_default_mode_cannot_start_shift(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = Settings("a", Path(tmp), "https://example.invalid/repo", "", ())
            factory = Factory(settings)
            world = World(mcp_url="https://example.invalid", factory_token="x",
                          app_token="y", expires_at="2099-01-01T00:00:00Z")
            result = await factory.submit_order(
                "o", "run", "new_product", "Demo", "Probe", world, "2026-12-14T00:00:00Z"
            )
            self.assertFalse(result.accepted)
            self.assertFalse(factory.jobs)
