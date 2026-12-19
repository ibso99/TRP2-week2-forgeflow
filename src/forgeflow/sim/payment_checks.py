"""Collect synthetic decisions from the installed engines without making any writes."""

import asyncio
import json
import subprocess
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from ..halden.models import Item, Kit, Ticket
from ..halden.policy import decide
from ..larkspur.rules import Balance, Order, Policy, Request, compensation
from .gateway import Fault


def halden_samples(version):
    def line(price=10000, **kw):
        return Item(line_id="one", paid_cents=price, original_unused=True, **kw)

    def run(item=None, days=1, **kw):
        delivered = date(2026, 12, 1)
        opened = datetime(2026, 12, 1, tzinfo=UTC) + timedelta(days=days)
        case = Ticket(ticket_id="probe", order_id=kw.pop("order_id", "order"),
                      delivered_on=delivered, opened_at=opened, items=(item or line(),), **kw)
        result = decide(case, version)
        return [result.action, result.amount_cents, result.approval_required, result.destination]

    return {
        "day30": run(days=30), "day31": run(days=31), "day46": run(days=46),
        "defect": run(line(fault="defect", final_sale=True), days=365),
        "final": run(line(final_sale=True)),
        "wrong": run(line(fault="wrong_item"), shipping_cents=600),
        "prior": run(line(prior_cents=1500)), "parts": run(line(missing_parts=True)),
        "gift": run(gift_recipient=True), "unknown": run(order_id=None),
        "at150": run(line(15800)), "above150": run(line(15801)),
        "at250": run(line(25800)), "above250": run(line(25801)),
        "dispute": run(dispute=True), "kit": run(line(kit=Kit(part_list_cents=1, total_list_cents=4))),
    }


def pantry_samples(policy, photo_rule, enabled):
    now = datetime(2026, 12, 14, tzinfo=UTC)
    result = {}
    for kind in enabled:
        def probe(price, *, action=kind, photo=True, prior=None, quantity=1,
                  order_id="O", remaining=None, offset=0, office=False):
            order = Order(order_id="O", customer="C", week="2026-W51",
                          billing="office" if office else "household", subscription_id=None,
                          delivered_at=(now - timedelta(seconds=offset)).isoformat(),
                          items={"meal": price})
            request = Request(action=action, value="meal", quantity=quantity,
                              credit_consent=getattr(policy, action) == "credit")
            # Prior reimbursements still leave enough funds for a second payment.
            balance = Balance(order_id=order_id, paid=price + int(prior is not None),
                              refunded=int(prior == "refund"), credited=int(prior == "credit"),
                              remaining=price if remaining is None else remaining)
            try:
                return list(compensation(request, order, balance, now, policy,
                                         require_photo=photo_rule, photo=photo))
            except Fault as exc:
                return str(exc)

        limit = policy.approval_limit
        result[kind] = {
            "below": probe(max(0, limit - 1)), "equal": probe(limit), "above": probe(limit + 1),
            "zero": probe(0), "refund": probe(100, prior="refund"),
            "credit": probe(100, prior="credit"), "unbalanced": probe(100, remaining=101),
            "quantity": probe(100, quantity=2), "other_order": probe(100, order_id="other"),
            "office": probe(100, office=True), "future": probe(100, offset=-1),
            "late": probe(100, offset=3600 * policy.complaint_hours + 1),
            "no_photo": probe(100, photo=False),
        }
    return result


def observations(mode, db, run, build):
    if mode == "halden":
        version = "v2" if build.change else "v1"
        return dict(mode=mode, version=version, samples=[halden_samples(version) for _ in range(2)])
    stage = db.get(run, "pantry_stage", build.order_id)
    controls = stage["candidate"]["controls"]
    enabled = sorted({"missing", "spoiled"}.intersection(controls["enabled"]))
    if not enabled:
        return None
    policy = Policy.model_validate(stage["policy"])
    focused = bool(controls.get("pantry"))
    photo = controls.get("pantry", {}).get("photo", False)
    return dict(mode=mode, focused=focused, photo=photo, limit=policy.approval_limit,
                inclusive=policy.approve_at_limit, remedies={k: getattr(policy, k) for k in enabled},
                samples=[pantry_samples(policy, photo, enabled) for _ in range(2)])


def compare(report):
    # The child receives only synthetic results and selected policy flags.
    script = Path(__file__).resolve().with_name("payment_oracle.py")
    try:
        with TemporaryDirectory() as work:
            result = subprocess.run(
                [sys.executable, "-I", "-S", str(script)], input=json.dumps(report).encode(),
                cwd=work, env={}, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=3,
            )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Fault("payment_checker_unavailable") from exc
    if result.returncode != 0 or result.stdout != b"pass\n":
        raise Fault("payment_check_failed")


async def check_payments(mode, db, run, build):
    report = observations(mode, db, run, build)
    if report is None:
        return []
    await asyncio.to_thread(compare, report)
    return ["independent_payment_cases_twice"]
