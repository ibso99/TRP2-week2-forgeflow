"""Replay 209 synthetic tickets with six-field orders. No live payloads needed."""
import collections
import json
import unittest

from test_phase16 import CompactOrders
from test_phase15 import RUN


class Batch(CompactOrders):
    async def test_batch(self):
        texts = [
            "Please send my next box to my new address.",
            "One meal was missing from my box.",
            "Please pause my subscription for two weeks.",
            "The cream in box-{i} was spoiled. No photo sorry, threw it out.",
            "One meal (the soup) was missing from my box box-{i}. 12.50 please.",
            "Whole box box-{i} never arrived! Refund the full 299.99 please.",
            "Can I swap the curry for the veggie option next week?",
        ]
        jobs = [self.ticket(str(i), texts[i % len(texts)].format(i=i)) for i in range(209)]
        for p in jobs:
            await self.handle(p)
        before = dict(self.k.effects)
        for p in reversed(jobs):
            await self.handle(p)
        self.assertEqual(before, dict(self.k.effects))
        self.assertEqual(before["helpdesk_reply"], len(jobs))
        self.assertFalse(self.k.refunds or self.k.approvals)
        self.assertFalse(any(tool.startswith(("payments_", "subscription_", "orders_update"))
                             for tool in before))
        reasons = collections.Counter(json.loads(row[0])["reason"] for row in self.db.db.execute(
            "SELECT value FROM state WHERE scope=? AND kind='box_case'", (RUN,)))
        self.assertEqual(sum(reasons.values()), len(jobs))
        self.assertEqual(set(reasons), {"address_needed", "request_photo", "price_unverified",
                                        "subscription_unlinked", "meal_needed"})
        print("Compact replay | 209 synthetic tickets + 209 repeats | no extra writes")
        print("No supplemental records supplied | all pending |", dict(reasons))


if __name__ == "__main__":
    result = unittest.TextTestRunner().run(Batch("test_batch"))
    raise SystemExit(0 if result.wasSuccessful() else 1)
