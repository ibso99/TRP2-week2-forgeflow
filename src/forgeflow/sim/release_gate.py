"""Deterministic release checks outside the model's prompt and tool set."""

from datetime import datetime, timezone

from ..larkspur.rules import Balance, Order, Policy, Request, compensation
from .gateway import Fault
from .verification import check_release
from .schedule_checks import check_schedule


def check_money(policy):
    limit = policy.approval_limit
    if limit is None or policy.complaint_hours is None:
        raise Fault("unverified_claim_settings")
    for value, relation in [(limit - 1, False), (limit, policy.approve_at_limit), (limit + 1, True)]:
        if value <= 0:
            continue
        order = Order(order_id="O", customer="C", week="2026-W51", billing="household",
                      subscription_id=None, delivered_at="2026-12-14T12:00:00Z", items={"meal": value})
        balance = Balance(order_id="O", paid=value, refunded=0, credited=0, remaining=value)
        for kind in ("missing", "spoiled"):
            remedy = getattr(policy, kind)
            if remedy == "review":
                continue
            request = Request(action=kind, value="meal", credit_consent=remedy == "credit")
            now = datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc)
            if compensation(request, order, balance, now, policy) != (remedy, value, relation):
                raise Fault("claim_boundary_failed")
            prior = balance.model_copy(update={"refunded": 1, "remaining": value - 1})
            try:
                compensation(request, order, prior, now, policy)
            except Fault as exc:
                if str(exc) == "check_balance":
                    continue
                raise
            raise Fault("prior_payment_ignored")


def examine(mode, db, run, build):
    checks = []
    if mode == "halden":
        for _ in range(2):
            check_release("v2" if build.change else "v1")
        checks.append("halden_examples_twice")
    elif mode == "larkspur":
        stage = db.get(run, "pantry_stage", build.order_id)
        controls = stage["candidate"]["controls"] or {}
        enabled = set(controls.get("enabled", []))
        if not controls.get("verified") or not enabled:
            raise Fault("no_verified_actions")
        checks.append("verified_permissions")
        policy = Policy.model_validate(stage["policy"])
        for _ in range(2):
            actions = check_schedule(policy, enabled)
        checks.extend(f"schedule_{action}_twice" for action in actions)
        if enabled.intersection({"missing", "spoiled"}):
            if any(getattr(policy, a) == "review" for a in enabled & {"missing", "spoiled"}):
                raise Fault("unverified_claim_settings")
            for _ in range(2):
                check_money(policy)
            checks.append("claim_boundaries_and_balance_twice")
    return checks
