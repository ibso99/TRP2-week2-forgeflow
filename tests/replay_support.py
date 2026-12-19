"""A deterministic fixture using support's nested records. No live data or calls."""
import unittest
from collections import Counter

from test_phase161 import Documented


class Batch(Documented):
    async def test_batch(self):
        await self.pricing("Meal price for soup: €12.50.")
        jobs = []
        for i in range(1, 210):
            sid = f"LPS-{i}"
            self.k.subs[sid] = dict(id=sid, customer="buyer", status="active",
                                    delivery_day="Thursday", allergens=[])
            if i <= 80:
                text = f"Subscription {sid}. Please skip next week's box."
            elif i <= 140:
                text = f"Please pause my subscription {sid} for two weeks."
            elif i <= 170:
                text = "Missing soup"
            elif i <= 190:
                text = "Missing curry"
            else:
                text = "Please skip next week."
            jobs.append(self.ticket(str(i), text))
        for p in jobs:
            await self.handle(p)
        for event in self.k.refunds.values():
            await self.desk.event("refund.settled", event)
        before = dict(self.k.effects)
        results = Counter([await self.handle(p) for p in reversed(jobs)])
        self.assertEqual(results, {"solved": 170, "held": 39})
        self.assertEqual(before["subscription_skip"], 80)
        self.assertEqual(before["subscription_pause"], 60)
        self.assertEqual(before["payments_refund"], 30)
        self.assertEqual(before, dict(self.k.effects))
        self.assertEqual(self.calls.count("orders_get_subscription"), 140)
        self.assertTrue(all(record["amount"] == 1250 for record in self.k.refunds.values()))
        print("Support replay | synthetic | 80 skips, 60 pauses, 30 settled refunds, "
              "39 held as intended | 209 repeats, no extra writes")


if __name__ == "__main__":
    result = unittest.TextTestRunner().run(Batch("test_batch"))
    raise SystemExit(0 if result.wasSuccessful() else 1)
