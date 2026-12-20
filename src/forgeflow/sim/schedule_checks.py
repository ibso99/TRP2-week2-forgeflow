"""Probe enabled Pantry amendments before release. No customer or service data."""

from datetime import datetime, timedelta, timezone

from ..larkspur import rules
from .gateway import Fault


def check_schedule(policy, enabled):
    expected = {
        "skip": ("2026-W51", "subscription_skip", {"subscription_id": "S", "week": "2026-W51"}),
        "pause": ("2026-W52", "subscription_pause", {"subscription_id": "S", "until_week": "2026-W52"}),
        "swap": ("meal", "subscription_swap", {"subscription_id": "S", "meal": "meal"}),
        "cancel": ("", "subscription_cancel", {"subscription_id": "S"}),
        "address": ("1 Main Road", "orders_update_address", {"order_id": "O", "address": "1 Main Road"}),
    }
    actions = sorted(enabled.intersection(expected))
    if not actions:
        return []
    if policy.allow_at_cutoff is None:
        raise Fault("unknown_cutoff_policy")
    order = rules.Order(order_id="O", customer="C", week="2026-W51", billing="household",
                        subscription_id="S", delivered_at=None, items={})
    meal = rules.Meal(available=True, allergens=["Milk"], restrictions=[])
    sub = rules.Subscription(subscription_id="S", customer="C", status="active",
                             allergies=[], restrictions=[], menu={"meal": meal})
    cutoff = rules.Cutoff(week=order.week, day=2, time="18:00", timezone="Europe/Dublin")
    # In December, 18:00 Dublin is 18:00 UTC. The expected instant is independent of permits().
    limit = datetime(2026, 12, 15, 18, tzinfo=timezone.utc)
    before = limit - timedelta(seconds=1)

    def probe(req, subscription, when, wanted):
        try:
            actual = rules.amendment(req, order, subscription, cutoff, when, policy)
        except Fault as exc:
            actual = str(exc)
        if actual != wanted:
            raise Fault("schedule_check_failed")

    for action in actions:
        value, operation, args = expected[action]
        req = rules.Request(action=action, value=value)
        probe(req, sub, before, (operation, args))
        probe(req, sub, limit, (operation, args) if policy.allow_at_cutoff else "packing_cutoff")
        probe(req, sub, limit + timedelta(seconds=1), "packing_cutoff")
        for change in ({"customer": "other"}, {"subscription_id": "other"}, {"status": "paused"}):
            probe(req, sub.model_copy(update=change), before, "check_subscription")
        if action == "swap":
            for hazard in ({"allergies": ["milk"]}, {"restrictions": None}, {"menu": {}}):
                probe(req, sub.model_copy(update=hazard), before, "check_requested_change")
    return actions
