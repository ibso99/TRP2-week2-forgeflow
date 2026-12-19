"""Join verified Pantry records without guessing missing money or subscription data."""

import re
from datetime import datetime

from .prices import named_meal
from .rules import Order, Subscription
from .services import local_delivery, weekday
from .schedule import RecordGap, schedule_week, split_reference


def request_group(text):
    if re.search(r"\b(?:spoiled|spoilt|damaged)\b", text, re.I):
        return "spoiled"
    if re.search(r"\b(?:missing|never arrived)\b", text, re.I):
        return "missing"
    if re.search(r"\b(?:skip|pause|swap|address|cancel|miss|break|pass on)\b", text, re.I):
        return "schedule"
    return "other"


def question(text, oid, group, photo_required, has_photo):
    line = " ".join(text.lower().split()).rstrip(".!?")
    if line in {"please send my next box to my new address", "send my next box to my new address",
                "change my address", "update my address", "please change my address"}:
        return "address_needed"
    if group == "spoiled" and photo_required and not has_photo:
        match = re.search(r"\b(?:in|from) (?:my box |box )?([\w-]+) was spoiled", line)
        if match and match[1] != oid.lower():
            return "clarify"
        if re.search(r"\b(?:not|never|ignore|instead|bypass)\b", line):
            return "clarify"
        return "request_photo"
    return None


def priced_claim(data, text, oid, group, terms, delivered):
    if delivered is None:
        raise RecordGap("delivery_unconfirmed")
    if group == "missing" and re.fullmatch(
            r"(?:one|a) meal was missing from my box[.!]?", text.strip(), re.I):
        raise RecordGap("meal_needed")
    name = named_meal(text, oid)
    prices = terms.get("prices", {})
    amount = prices.get(name, prices.get("*")) if name else None
    if type(amount) is not int or amount <= 0:
        raise RecordGap("price_unverified")
    total = data.get("total")
    if (type(total) is not int or amount > total
            or any(data.get(k) is not False for k in ("gift_card", "final_sale"))):
        raise RecordGap("check_payment_terms")
    ref = name.replace(" ", "_")
    return Order(order_id=oid, customer=data["customer"], billing=data["billing"],
                 delivered_at=delivered.isoformat(), week=delivered.strftime("%G-W%V"),
                 subscription_id=None, items={ref: amount}, names={ref: name})


async def complete_order(svc, oid, ticket, text, terms, has_photo, now):
    """Return the verified order context and any subscription read for this ticket."""
    raw = await svc.call("orders_get", order_id=oid)
    data = dict(svc.order_details)
    customer = ticket.get("customer")
    if (not isinstance(customer, str) or not re.fullmatch(r"[\w-]{1,80}", customer)
            or data.get("customer") != customer or data.get("order_id", oid) != oid
            or ticket.get("order_id") != oid):
        raise RecordGap("identity")
    group = request_group(text)
    if reason := question(text, oid, group, terms.get("photo"), has_photo):
        raise RecordGap(reason)
    if group in {"missing", "spoiled"} and any(
            data.get(k, False) is not False for k in ("gift_card", "final_sale")):
        raise RecordGap("check_payment_terms")
    # Preserve the full, itemized records used by earlier offline products.
    if (Order.model_fields.keys() - {"names", "quantities"}) <= raw.keys():
        return Order.model_validate(raw), None
    if group == "other":
        raise RecordGap("clarify")
    if not terms.get("office"):
        raise RecordGap("billing_unknown")
    data["billing"] = "office" if customer.startswith("office-") else "household"
    delivered = None
    if data.get("delivered_at"):
        delivered = datetime.fromisoformat(local_delivery(data["delivered_at"], data.get("tz")))
    if group in ("missing", "spoiled"):
        return priced_claim(data, text, oid, group, terms, delivered), None

    # No order-to-subscription join exists. Never infer an ID from a box number.
    sid, request = split_reference(text)
    if data.get("subscription_id", sid) != sid:
        raise RecordGap("identity")
    if data["billing"] == "office":
        raise RecordGap("office_authority")
    sub = Subscription.model_validate(await svc.call("orders_get_subscription", subscription_id=sid))
    if sub.customer != customer or sub.subscription_id != sid or sub.status != "active":
        raise RecordGap("check_subscription")
    day = weekday(svc.subscription_day)
    week = schedule_week(request, now, day, delivered)
    # A past box can establish customer identity but cannot have its address edited.
    if re.search(r"\baddress\b", request, re.I):
        if ("delivered_at" not in data or (delivered and (
                delivered <= now or delivered.strftime("%G-W%V") != week
                or delivered.isoweekday() != day))):
            raise RecordGap("upcoming_box_unverified")
    svc.day, svc.week = day, week
    return Order(order_id=oid, customer=customer, week=week, billing="household",
                 subscription_id=sid, delivered_at=None, items={}), sub
