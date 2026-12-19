"""Pure decisions for normalized meal-box records. No live policy defaults."""

import re
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from ..sim.gateway import Fault
from .contract import local_time, work_id

Identifier = Annotated[str, StringConstraints(pattern=r"^[\w-]{1,80}$")]
Cents = Annotated[int, Field(ge=0)]
Remedy = Literal["refund", "credit", "review"]


class Record(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)


class Policy(Record):
    version: Identifier
    approval_limit: Cents | None
    approve_at_limit: bool
    allow_at_cutoff: bool | None
    complaint_hours: int | None = Field(gt=0)
    missing: Remedy
    spoiled: Remedy
    accounts: Identifier
    ops: Identifier
    office: Identifier
    signature: str = Field(min_length=1, max_length=100)


class Meal(Record):
    available: bool
    allergens: list[Identifier] | None
    restrictions: list[Identifier] | None


class Order(Record):
    order_id: Identifier
    customer: Identifier
    week: str
    billing: Literal["household", "office"]
    subscription_id: Identifier | None
    delivered_at: str | None
    items: dict[Identifier, Cents]
    quantities: dict[Identifier, Annotated[int, Field(ge=1, le=1000)]] = Field(default_factory=dict)
    names: dict[Identifier, str] = Field(default_factory=dict)


class Subscription(Record):
    subscription_id: Identifier
    customer: Identifier
    status: Literal["active", "paused", "cancelled"]
    allergies: list[Identifier] | None
    restrictions: list[Identifier] | None
    menu: dict[Identifier, Meal]


class Balance(Record):
    order_id: Identifier
    paid: Cents
    refunded: Cents
    credited: Cents
    remaining: Cents

    def covers(self, amount: int) -> bool:
        return (self.remaining == self.paid - self.refunded - self.credited
                and 0 < amount <= self.remaining)


class Request(Record):
    action: Literal["skip", "pause", "swap", "cancel", "address", "missing", "spoiled", "review"]
    value: str = ""
    credit_consent: bool = False
    quantity: int = Field(default=1, ge=1, le=100)
    whole_box: bool = False


def parse(text: str) -> Request:
    """Small, auditable grammar for rehearsal. Unrecognized text goes to a person."""
    text = text.strip().removesuffix(".")
    for action, pattern in (
        ("skip", r"skip (?:week )?(\d{4}-W\d{2})"),
        ("pause", r"pause until (\d{4}-W\d{2})"),
        ("cancel", r"cancel my subscription"),
        ("swap", r"swap to ([\w-]{1,80})"),
        ("address", r"change address to (\d{1,5} [\w .'’-]{2,60}, [\w '’-]{2,40})"),
        ("missing", r"missing ([\w-]{1,80})(, credit please)?"),
        ("spoiled", r"spoiled ([\w-]{1,80})(, credit please)?"),
    ):
        if match := re.fullmatch(r"(?:please )?" + pattern, text, re.I):
            fields = match.groups()
            value = fields[0] if fields else ""
            if action == "address" and re.search(
                r"\b(and|or|ignore|instead|cancel|refund|skip|swap|pause)\b", value, re.I
            ):
                break
            return Request(action=action, value=value, credit_consent=bool(len(fields) > 1 and fields[1]))
    return Request(action="review")


def monday(week: str) -> date:
    work_id("schedule.packing_report", {"job": "packing_report", "week": week})
    return date.fromisocalendar(int(week[:4]), int(week[-2:]), 1)


class Cutoff(Record):
    week: str
    day: int = Field(ge=1, le=7)
    time: str = Field(pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")
    timezone: Literal["Europe/Dublin"]

    previous_week: bool = False

    def permits(self, now: datetime, inclusive: bool) -> bool:
        day = monday(self.week) + timedelta(days=self.day - 1 - 7 * self.previous_week)
        wall = datetime.fromisoformat(f"{day}T{self.time}")
        zone = local_time(now.isoformat(), self.timezone).tzinfo
        limit = wall.replace(tzinfo=zone)
        # Ambiguous or missing local hours need an explicit choice from the kitchen.
        if limit.utcoffset() != limit.replace(fold=1).utcoffset():
            return False
        return now < limit or (inclusive and now == limit)


def safe_swap(sub: Subscription, meal: str) -> bool:
    item = sub.menu.get(meal)
    if not item or not item.available:
        return False
    if any(x is None for x in (sub.allergies, sub.restrictions, item.allergens, item.restrictions)):
        return False
    # Both lists use canonical tags for hazards and incompatible diets.
    avoid = {x.casefold() for x in sub.allergies + sub.restrictions}
    hazards = {x.casefold() for x in item.allergens + item.restrictions}
    return avoid.isdisjoint(hazards)


def amendment(req: Request, order: Order, sub: Subscription, cutoff: Cutoff,
              now: datetime, policy: Policy) -> tuple[str, dict]:
    if (order.billing != "household" or order.delivered_at is not None
            or sub.subscription_id != order.subscription_id or sub.customer != order.customer
            or sub.status != "active" or cutoff.week != order.week):
        raise Fault("check_subscription")
    if policy.allow_at_cutoff is None or not cutoff.permits(now, policy.allow_at_cutoff):
        raise Fault("packing_cutoff")
    args = {"subscription_id": sub.subscription_id}
    if req.action == "skip" and req.value == order.week:
        return "subscription_skip", {**args, "week": order.week}
    if req.action == "pause" and monday(req.value) > monday(order.week):
        return "subscription_pause", {**args, "until_week": req.value}
    if req.action == "cancel":
        return "subscription_cancel", args
    if req.action == "address" and req.value.strip():
        return "orders_update_address", {"order_id": order.order_id, "address": req.value}
    if req.action == "swap" and safe_swap(sub, req.value):
        return "subscription_swap", {**args, "meal": req.value}
    raise Fault("check_requested_change")


def compensation(req: Request, order: Order, balance: Balance, now: datetime,
                 policy: Policy, *, require_photo=False, photo=False,
                 office_review=False) -> tuple[str, int, bool]:
    if (req.action not in ("missing", "spoiled") or (order.billing != "household" and not office_review)
            or not order.delivered_at or balance.order_id != order.order_id):
        raise Fault("check_claim")
    if policy.approval_limit is None or policy.complaint_hours is None:
        raise Fault("missing_claim_policy")
    elapsed = now.astimezone(UTC) - local_time(order.delivered_at).astimezone(UTC)
    if not timedelta() <= elapsed <= timedelta(hours=policy.complaint_hours):
        raise Fault("claim_window")
    remedy = policy.missing if req.action == "missing" else policy.spoiled
    if require_photo and req.action == "spoiled":
        if remedy != "credit":
            raise Fault("check_remedy")
        if not photo:
            raise Fault("request_photo")
    elif remedy == "review" or (remedy == "credit") != req.credit_consent:
        raise Fault("check_remedy")
    if not order.quantities.keys() <= order.items.keys():
        raise Fault("check_quantity")
    if req.whole_box:
        if (not order.items or any(price <= 0 for price in order.items.values())
                or sum(order.quantities.get(k, 1) for k in order.items) != req.quantity):
            raise Fault("check_quantity")
        amount = sum(price * order.quantities.get(k, 1) for k, price in order.items.items())
    else:
        if req.quantity > order.quantities.get(req.value, 1):
            raise Fault("check_quantity")
        amount = order.items.get(req.value, 0) * req.quantity
    # A prior payment without item attribution could already cover this claim.
    if balance.refunded or balance.credited or not balance.covers(amount):
        raise Fault("check_balance")
    approval = amount > policy.approval_limit or (
        policy.approve_at_limit and amount == policy.approval_limit
    )
    return remedy, amount, approval and (not require_photo or remedy == "refund")
