"""Synthetic tickets and deliberate faults, independent of Sim Hours traffic."""

import asyncio
import json
from unittest.mock import AsyncMock, patch

import test_phase15 as fixtures

from forgeflow.larkspur import rules
from forgeflow.sim.gateway import Fault
from forgeflow.sim.journal import key
from forgeflow.sim.products import Build
from forgeflow.sim.publish import Release
from forgeflow.sim.schedule_checks import check_schedule

RUN = fixtures.RUN


class ReleaseBinding(fixtures.Fixture):
    harness = fixtures.QueueTests.harness
    item = fixtures.QueueTests.item

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.connections = 0
        self.failure = None
        self.ready = asyncio.Event()
        self.h = self.harness()
        self.enterContext(patch("forgeflow.larkspur.queue.WAIT_SECONDS", 0.01))
        self.enterContext(patch("forgeflow.larkspur.queue.IDLE_SECONDS", 0.01))
        self.enterContext(patch("forgeflow.larkspur.queue.backoff", return_value=0))
        self.db.put(RUN, "release_commit", "1.0.0", "a"*40)

    def switch(self):
        self.bind(self.change("Lower the refund approval threshold from €300 to €30."))
        self.h.version = "1.1.0"
        self.db.put(RUN, "release_commit", "1.1.0", "b"*40)

    def events(self, kind):
        return [json.loads(value) for value, in self.db.db.execute(
            "SELECT value FROM evidence WHERE kind=? ORDER BY seq", (kind,))]

    def claim(self, name):
        msg = self.item(name)
        msg["args"]["payload"] = self.ticket(name, "Missing soup", amount=3750)
        return msg

    async def test_restart_switch_and_new_id_replay(self):
        old = self.claim("old")
        receipt = await self.h.dispatch(old)
        self.assertEqual((receipt["status"], receipt["served_by_version"]), ("deferred", "1.0.0"))
        self.h.queue.stop()
        await asyncio.gather(self.h.queue.task, return_exceptions=True)
        self.h = self.harness()
        self.switch()
        again = dict(old, args=dict(old["args"], request_id="again"))
        for msg in (old, again):
            self.assertEqual((await self.h.dispatch(msg))["served_by_version"], "1.0.0")
        self.ready.set()
        await asyncio.wait_for(self.h.queue.task, 3)
        fresh = self.claim("fresh")
        await self.h.dispatch(fresh)
        await self.h.queue.task
        for msg, version, state in [(old, "1.0.0", "settling"), (again, "1.0.0", "settling"),
                                    (fresh, "1.1.0", "waiting")]:
            result = await self.h.dispatch(msg)
            self.assertEqual((result["served_by_version"], result["summary"]), (version, state))
        self.assertEqual(self.k.effects["payments_refund"], 1)
        self.assertEqual(len(self.k.approvals), 1)
        self.assertEqual([e["version"] for e in self.events("ticket_enqueued")[:3]], ["1.0.0"]*3)
        self.assertEqual([(e["version"], e["commit"]) for e in self.events("stage")
                          if e["stage"] == "serve"], [("1.0.0", "a"*40)]*2 + [("1.1.0", "b"*40)])

    async def test_failure_after_switch(self):
        self.failure = Fault("invalid_service_record")
        await self.h.dispatch(self.item("fail"))
        self.switch()
        self.ready.set()
        await self.h.queue.task
        failure, = self.events("delivery_failure")
        self.assertEqual((failure["request_id"], failure["version"]), ("request-fail", "1.0.0"))
        self.assertFalse(self.k.effects)

    async def test_snapshot_damage_blocks_writes(self):
        await self.h.dispatch(self.item("bad"))
        rid = key(RUN, "desk", "request-bad")
        pin = self.db.get(RUN, "delivery_pin", rid)
        self.db.put(RUN, "pantry_snapshot", pin["snapshot"], {})
        self.ready.set()
        await self.h.queue.task
        self.assertEqual(self.events("delivery_failure")[0]["code"], "invalid_pantry_snapshot")
        self.assertFalse(self.k.effects)

    async def test_fake_wire_pin_ignored(self):
        msg = self.item("spoof")
        msg["args"]["pin"] = {"version": "9.9.9"}
        self.ready.set()
        await self.h.dispatch(msg)
        await self.h.queue.task
        self.assertEqual(self.events("delivery")[0]["served_by_version"], "1.0.0")

    async def test_schedule_gate_denies_unsafe_mutations_before_archive(self):
        route = self.db.get(RUN, "pantry_route", "active")
        self.db.put(RUN, "pantry_stage", "test", route)
        self.h.bot = AsyncMock()
        build = Build("Pantry", "build", fixtures.NOW, "1.0.0", False, "test")
        release = Release(RUN, "test", "desk", "1.0.0", "a"*40, False)
        for fn in (patch.object(rules, "safe_swap", return_value=True),
                   patch.object(rules.Cutoff, "permits", return_value=True)):
            with fn, self.assertRaisesRegex(Fault, "schedule_check_failed"):
                await self.h.check_candidate(release, build, asyncio.get_running_loop().time()+5)
        self.h.bot.archive.assert_not_awaited()
        self.assertFalse(self.events("gate_passed"))

    async def test_both_cutoff_boundaries(self):
        actions = {"pause", "skip", "cancel", "address", "swap"}
        for inclusive in (False, True):
            policy = self.c.policy().model_copy(update={"allow_at_cutoff": inclusive})
            self.assertEqual(check_schedule(policy, actions), sorted(actions))
