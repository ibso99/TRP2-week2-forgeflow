"""Pure policy evaluation. Input amounts and output amounts are integer cents."""

import json
from datetime import date
from importlib.resources import files

from .models import Action, Decision, Item, Ticket, Version

RULES = json.loads(files(__package__).joinpath("mold.json").read_text())["settings"]
HOLIDAY = RULES["holiday"]


def rounded(numerator: int, denominator: int) -> int:
    """Round a nonnegative fraction half up without floating-point arithmetic."""
    return (2 * numerator + denominator) // (2 * denominator)


def anniversary(day: date) -> date:
    try:
        return day.replace(year=day.year + 1)
    except ValueError:
        return day.replace(year=day.year + 1, day=28)


def line_value(item: Item) -> int:
    value = item.paid_cents
    if item.kit:
        value = rounded(value * item.kit.part_list_cents, item.kit.total_list_cents)
    if item.missing_parts:
        value = rounded(value * (100 - RULES["missing_percent"]), 100)
    return min(value, item.paid_cents - item.prior_cents)


def decide(ticket: Ticket, version: Version = "v1") -> Decision:
    if version not in ("v1", "v2"):
        raise ValueError("Unsupported policy version")
    clauses: list[str] = []

    def result(action: Action, reason: str, **values) -> Decision:
        return Decision(
            ticket_id=ticket.ticket_id, version=version, action=action,
            clauses=tuple(dict.fromkeys(clauses)), reason=reason, **values,
        )

    if ticket.safety or ticket.legal or ticket.dispute or (
        ticket.returns_90d > RULES["return_limit_90d"]
    ):
        clauses.append("R11")
        return result("handoff", "A support specialist will review this case.")

    if not ticket.order_id and not ticket.matched_email:
        clauses.append("R9")
        return result("identify", "Please send your order number or the email used to order.")
    if not ticket.order_id or not ticket.items or not ticket.delivered_on:
        clauses.append("R9")
        return result("handoff", "We need to check your order details.")

    delivered = ticket.delivered_on
    opened = ticket.opened_at.date()
    days = (opened - delivered).days
    if days < 0 or delivered.year == 9999:
        clauses.append("R1")
        return result("handoff", "We need to check the delivery date.")

    window = RULES["refund_days"]
    mmdd = delivered.month * 100 + delivered.day
    if version == "v2" and HOLIDAY["start_mmdd"] <= mmdd <= HOLIDAY["end_mmdd"]:
        window = HOLIDAY["refund_days"]

    faults = {item.fault for item in ticket.items}
    if len(faults) > 1 or len({item.final_sale for item in ticket.items}) > 1:
        clauses.extend(["R3", "R4", "R5"])
        return result("handoff", "We need to review these items separately.")
    fault = ticket.items[0].fault
    defective = fault in {"defect", "damaged"}
    late = days > window and not defective
    if defective:
        clauses.append("R3")
        if opened > anniversary(delivered):
            return result("decline", "The one-year defect coverage has expired.")
        if ticket.replacement == "available":
            if ticket.gift_recipient:
                clauses.append("R8")
                return result("handoff", "We need to check the gift replacement options.")
            clauses.append("R5")
            return result("replacement", "We can replace the item with a free return label.")
    elif ticket.items[0].final_sale:
        clauses.append("R4")
        return result("decline", "Final-sale items are only eligible for covered defects.")
    else:
        clauses.append("R2" if late else "R1")
        if days > RULES["late_days"]:
            return result("decline", "The return period has ended.")
        conditions = {item.original_unused for item in ticket.items}
        # E7 permits credit on a verified, in-window gift request with no wear reported.
        gift_request = (ticket.gift_recipient and not late and len(ticket.items) == 1
                        and ticket.choice in {"refund", "credit"} and fault == "none")
        if len(conditions) > 1 or (None in conditions and not gift_request):
            return result("handoff", "We need to confirm the condition of the items.")
        if False in conditions:
            return result("decline", "Returns require unused items in original condition.")

    if ticket.gift_recipient:
        clauses.append("R8")
        action = "credit"
    elif not defective and ticket.choice == "exchange":
        clauses.append("R5")
        if fault == "none":
            return result("exchange", "You can exchange this item.", label_cents=RULES["label_cents"])
        return result("exchange", "You can exchange this item with a free label.")
    elif late and ticket.choice != "credit":
        action = "offer"
    elif ticket.choice == "credit" and not defective:
        action = "credit"
    else:
        action = "refund"

    if any(item.kit for item in ticket.items):
        clauses.append("R12")
    if any(item.missing_parts for item in ticket.items):
        clauses.append("R7")
    clauses.extend(["R5", "R6"])
    item_total = sum(line_value(item) for item in ticket.items)
    label = RULES["label_cents"] if fault == "none" else 0
    shipping = ticket.shipping_cents if fault != "none" and not ticket.shipping_refunded else 0
    base = max(0, item_total - label)
    if not base:
        return result("handoff", "We need to review the remaining balance and fees.")

    bonus = 0
    if late and version == "v2" and action in ("offer", "credit"):
        bonus = rounded(base * HOLIDAY["credit_bonus_percent"], 100)
    amount = base + bonus + shipping
    limit = HOLIDAY["approval_cents"] if version == "v2" else RULES["approval_cents"]
    needs_approval = action != "offer" and amount > limit
    if needs_approval:
        clauses.append("R10")
    dollars = f"${amount // 100}.{amount % 100:02d}"
    reason = {
        "offer": f"Would you prefer {dollars} in store credit or an exchange?",
        "credit": f"Your store credit is {dollars}.",
        "refund": f"Your refund is {dollars} to the original payment method.",
    }[action]
    return result(
        action, reason, amount_cents=amount, base_cents=base, label_cents=label,
        shipping_cents=shipping, bonus_cents=bonus, approval_required=needs_approval,
        destination="original_payment" if action == "refund" else "store_credit",
    )
