"""Exercise transactional settlement, approvals and the policy cutover."""

import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from forgeflow.halden.desk import Desk
from forgeflow.halden.models import Approval, Change, Open

BEFORE = "2026-12-14T10:00:00Z"
AFTER = "2026-12-14T11:00:00Z"


def event(name="A", paid=42000, now=BEFORE, **extra):
    data = dict(
        ticket_id=name, opened_at=now, order_id=name, delivered_on="2026-11-28",
        items=[dict(line_id="x", paid_cents=paid, original_unused=True)],
    )
    return Open(request_id=name, virtual_now=now, ticket=data | extra)


def approval(key, approved=True):
    return Approval(request_id="decision", event_id="evt", approval_id=key,
                    approved=approved, virtual_now=AFTER)


class Shift(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "desk.sqlite3"
        self.desk = Desk(self.path)

    def change(self):
        return self.desk.handle(Change(request_id="policy", virtual_now=AFTER))

    def test_e2_approval_after_policy_switch(self):
        first = self.desk.handle(event())
        self.assertEqual(first.status, "deferred")
        self.assertFalse(self.desk.effects())
        self.change()
        restarted = Desk(self.path)
        result = restarted.handle(approval(first.approval_id))
        self.assertEqual(result.version, "v1")
        self.assertIn("R10", result.reply)
        self.assertTrue(result.reply.endswith("Halden Trail Support"))
        self.assertEqual(result.ticket_status, "solved")
        self.assertEqual(restarted.effects()[0]["cents"], 41200)

    def test_new_ids_and_concurrent_duplicate_events(self):
        pending = self.desk.handle(event())
        self.assertEqual(self.desk.handle(event().model_copy(update={"request_id": "new"})),
                         pending)
        base = approval(pending.approval_id)
        events = [base.model_copy(update={"request_id": f"r{i}", "event_id": f"e{i % 2}"})
                  for i in range(12)]
        with ThreadPoolExecutor(max_workers=6) as workers:
            results = list(workers.map(self.desk.handle, events))
        self.assertTrue(all(result == results[0] for result in results))
        self.assertEqual(len(self.desk.effects()), 1)
        self.assertEqual(self.desk.handle(event()), pending)

    def test_denied_then_contradictory_event(self):
        pending = self.desk.handle(event())
        result = self.desk.handle(approval(pending.approval_id, False))
        self.assertEqual(result.ticket_status, "with_person")
        later = approval(pending.approval_id).model_copy(
            update={"request_id": "other", "event_id": "other"}
        )
        self.assertEqual(self.desk.handle(later), result)
        self.assertFalse(self.desk.effects())

    def test_unknown_approval(self):
        self.assertEqual(self.desk.handle(approval("unknown")).status, "rejected")
        self.assertFalse(self.desk.effects())

    def test_ticket_time_and_request_replay(self):
        first = self.desk.handle(event(paid=18000))
        self.change()
        self.assertEqual(self.desk.handle(event(paid=18000)), first)
        delayed = event("B", 18000).model_copy(update={"virtual_now": datetime.fromisoformat(AFTER)})
        self.assertEqual(self.desk.handle(delayed).version, "v1")
        changed = self.desk.handle(event("C", 18000, AFTER))
        self.assertEqual((changed.version, changed.status), ("v2", "deferred"))
        self.assertEqual(len(self.desk.effects()), 2)

    def test_no_automatic_money_on_offer_or_handoff(self):
        for index, data in enumerate([
            {"delivered_on": "2026-10-20"}, {"order_id": None}, {"safety": True},
            {"dispute": True}, {"returns_90d": 4},
        ]):
            result = self.desk.handle(event(str(index), **data))
            self.assertIn(result.ticket_status, ("waiting_on_customer", "with_person"))
        self.assertFalse(self.desk.effects())

    def test_overlapping_claims(self):
        self.desk.handle(event())
        duplicate = self.desk.handle(event("B", order_id="A"))
        self.assertEqual(duplicate.ticket_status, "with_person")
        self.assertEqual(duplicate.decision.clauses, ("R6",))
        self.assertFalse(self.desk.effects())

    def test_shipping_is_returned_once(self):
        for key in ["A", "B"]:
            line = dict(line_id=key, paid_cents=4500, fault="damaged")
            self.desk.handle(event(key, order_id="O", items=[line],
                                   shipping_cents=695, replacement="declined"))
        self.assertEqual([row["cents"] for row in self.desk.effects()], [5195, 4500])

    def test_future_ticket_rejected(self):
        future = event(now=AFTER).model_copy(update={"virtual_now": datetime.fromisoformat(BEFORE)})
        self.assertEqual(self.desk.handle(future).status, "rejected")
        self.assertFalse(self.desk.effects())

    def test_offer_followup_keeps_policy_and_rejects_changed_price(self):
        case = event(paid=16000, delivered_on="2026-10-20")
        offer = self.desk.handle(case)
        self.assertEqual(offer.ticket_status, "waiting_on_customer")
        self.change()
        followup = case.model_dump()
        followup.update(kind="ticket.updated", request_id="accepted", virtual_now=AFTER)
        followup["ticket"]["choice"] = "credit"
        valid = Open.model_validate(followup)
        followup["ticket"]["items"][0]["paid_cents"] = 50000
        followup["request_id"] = "wrong-price"
        self.assertEqual(self.desk.handle(Open.model_validate(followup)).status, "rejected")
        result = self.desk.handle(valid)
        self.assertEqual(result.version, "v1")
        self.assertEqual(result.ticket_status, "solved")
        self.assertEqual(self.desk.effects()[0]["cents"], 15200)

    def test_missing_id_then_customer_supplies_order(self):
        missing = event("T", paid=18000, order_id=None)
        self.assertEqual(self.desk.handle(missing).decision.action, "identify")
        followup = event("T", paid=18000).model_copy(
            update={"kind": "ticket.updated", "request_id": "identified"}
        )
        self.assertEqual(self.desk.handle(followup).ticket_status, "solved")
        self.assertEqual(self.desk.effects()[0]["cents"], 17200)
