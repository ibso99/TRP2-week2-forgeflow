"""Small independent controls for the published Halden policy. No network calls."""

import re
from datetime import date, datetime, timezone

from ..halden.models import Decision, Item, Ticket
from ..halden.policy import decide
from .responses import Fault


def supported_change(text: str) -> bool:
    """Recognize the published holiday change and reject conflicting numeric terms."""
    text = text.lower().replace(",", "")
    windows = set(re.findall(r"\b(\d+)[\s-]*(?:calendar )?days?\b", text))
    rates = set(re.findall(r"\b(\d+(?:\.\d+)?)\s*(?:%|percent)", text))
    limits = set(re.findall(r"\$\s*(\d+(?:\.\d+)?)", text))
    cents = set(re.findall(r"\b(\d+)\s*cents?\b", text))
    dates = re.findall(r"\b(nov|dec)[a-z]*\s+(\d+)", text)
    if any(day != {"nov": "15", "dec": "31"}[month] for month, day in dates):
        return False
    return bool(
        "45" in windows and windows <= {"30", "45", "60"}
        and rates == {"10"} and ("150" in limits or "150.00" in limits or "15000" in cents)
        and limits <= {"150", "150.00", "250", "250.00"} and cents <= {"15000", "25000"}
        and re.search(r"\b(?:approval|approve|finance)\b", text)
        and re.search(r"\b(?:bonus|extra|increase)\b", text)
        and not re.search(r"(?:no|skip|without|waive) (?:an? )?approvals?\b|no bonus\b", text)
    )


def check_release(version: str) -> None:
    """Run E1, E2 and E3 through the installed engine before announcing a release."""
    examples = (
        (date(2026, 12, 1), 18000, "refund", 17200, version == "v2"),
        (date(2026, 10, 20), 16000, "offer", 16720 if version == "v2" else 15200, False),
        (date(2026, 11, 28), 42000, "refund", 41200, True),
    )
    for delivered, paid, action, amount, approval in examples:
        case = Ticket(ticket_id="local", order_id="local", delivered_on=delivered,
                      opened_at=datetime(2026, 12, 14, tzinfo=timezone.utc),
                      items=(Item(line_id="L", paid_cents=paid, original_unused=True),))
        result = decide(case, version)
        if (result.action, result.amount_cents, result.approval_required) != (action, amount, approval):
            raise Fault("release_check_failed")


def verify_benefit(case: dict, decision: Decision, *, issuing: bool) -> None:
    """Independently enforce R6, R8 and R10 on a persisted plan before side effects."""
    if (case["id"] != decision.ticket_id or case["version"] != decision.version
            or case.get("gift") is True and decision.action != "credit"):
        raise Fault("beneficiary_mismatch")
    if decision.action not in {"refund", "credit"}:
        return
    item = decision.base_cents + decision.bonus_cents
    if not 0 < item <= case["balance"]:
        raise Fault("credit_exceeds_remaining" if decision.action == "credit" else "balance_changed")
    if (decision.amount_cents != item + decision.shipping_cents
            or decision.shipping_cents > case.get("shipping_balance", 0)
            or decision.bonus_cents and decision.action != "credit"):
        raise Fault("inconsistent_balance")
    required = decision.amount_cents > (15000 if decision.version == "v2" else 25000)
    if decision.approval_required != required:
        raise Fault("approval_mismatch")
    if issuing and required and (case.get("approved") is not True
                                or case.get("authorized_cents") != decision.amount_cents):
        raise Fault("approval_mismatch")
