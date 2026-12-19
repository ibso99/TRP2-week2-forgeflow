"""Convert verified world facts and constrained customer intent into policy input."""

import json
import re
from datetime import date, datetime
from zoneinfo import ZoneInfo

from ..halden.models import Item, Kit, Ticket
from .gateway import Fault, Services
from .intent import classify
from .journal import key

EASTERN = ZoneInfo("America/New_York")


def clock(value: str) -> datetime:
    instant = datetime.fromisoformat(value)
    if not instant.tzinfo:
        raise Fault("missing_timezone")
    return instant.astimezone(EASTERN)


def cents(value) -> int:
    if type(value) is not int or value < 0:
        raise Fault("invalid_cents")
    return value


def flag(value, name: str) -> bool:
    if type(value) is not bool:
        raise Fault("unknown_" + name)
    return value


def order_flag(order, name, alias, label):
    value = flag(order.get(name, order.get(alias)), label)
    if alias in order and order[alias] is not value:
        raise Fault("conflicting_" + label)
    return value


async def return_count(svc, customer):
    history = await svc.call("helpdesk_customer_returns", customer=customer, days=90)
    if isinstance(history, dict):
        history = next((history[k] for k in ("count", "return_count", "returns_90d", "returns")
                        if k in history), None)
    return cents(len(history) if isinstance(history, list) else history)


def available(line):
    paid = cents(line["paid"])
    prior = cents(line.get("refunded", 0)) + cents(line.get("credited", 0))
    remaining = cents(line.get("remaining", paid - prior))
    if prior + remaining > paid:
        raise Fault("inconsistent_balance")
    return remaining


def shipping_balance(order, shipping):
    if isinstance(shipping, dict):
        ship_id = shipping.get("line_id") or shipping.get("id")
        fee = available(shipping) if "paid" in shipping else cents(shipping["remaining"])
    else:
        ship_id = order.get("shipping_line_id")
        fee = cents(order.get("shipping_fee", 0))
    if flag(order.get("shipping_refunded", False), "shipping_refunded"):
        fee = 0
    return ship_id, fee


def line_of(order, ticket, text):
    lines = order.get("lines", [])
    if isinstance(lines, dict):
        if any(not isinstance(v, dict) or v.get("line_id", k) != k for k, v in lines.items()):
            raise Fault("invalid_lines")
        lines = [dict(v, line_id=k) for k, v in lines.items()]
    if not isinstance(lines, list) or not all(isinstance(v, dict) for v in lines):
        raise Fault("invalid_lines")
    shipping = order.get("shipping_line")
    items = []
    ids = [line.get("line_id") or line.get("id") for line in lines]
    if len(set(ids)) != len(ids):
        raise Fault("duplicate_line")
    for line in lines:
        if (line.get("kind") == "shipping" or line.get("type") == "shipping"
                or str(line.get("line_id", "")).lower() in {"shipping", "ship"}
                or str(line.get("sku", "")).lower() == "shipping"):
            if shipping and shipping != line:
                raise Fault("ambiguous_shipping")
            shipping = line
        else:
            items.append(line)
    if ticket.get("line_id"):
        items = [i for i in items if (i.get("line_id") or i.get("id")) == ticket["line_id"]]
    if len(items) > 1:
        items = [i for i in items if any(
            str(i.get(k) or "").lower() in text.lower() and i.get(k) for k in ("name", "sku")
        )]
    if len(items) != 1:
        raise Fault("ambiguous_line")
    return items[0], shipping


def kit_share(line, text):
    parts = line.get("kit_parts") or line.get("parts")
    if not parts:
        return None
    if isinstance(parts, dict):
        parts = [dict(name=k, list_price=v) if isinstance(v, int) else dict(v, name=k)
                 for k, v in parts.items()]
    # A mentioned component may be the one the customer intends to keep.
    keep = r"\b(?:keep(?:ing)?|retain(?:ing)?|not returning|except|excluding|not)\s+(?:the |my |a )?$"
    choices, retained = [], []
    for part in parts:
        aliases = [re.escape(str(part[k])) for k in ("name", "sku", "part_id") if part.get(k)]
        if not aliases:
            raise Fault("ambiguous_kit")
        for match in re.finditer(r"\b(?:" + "|".join(aliases) + r")\b", text, re.I):
            if re.search(keep, text[:match.start()], re.I):
                retained.append(part)
            else:
                choices.append(part)
    if re.search(r"\b(entire|whole|complete) (?:\w+ )?kit\b", text, re.I) and not retained:
        if not choices:
            return None
    if len(choices) != 1 or choices[0] in retained:
        raise Fault("ambiguous_kit")
    return Kit(part_list_cents=cents(choices[0]["list_price"]),
               total_list_cents=sum(cents(p["list_price"]) for p in parts))


def purchase_signature(order: dict, line: dict) -> str:
    """Detect changes to the facts used to authorize this line."""
    values = [order.get(field) for field in (
        "customer", "customer_id", "email", "customer_email", "gift", "is_gift", "delivered_on", "delivered_at",
        "delivery_date", "shipping_refunded",
    )]
    values.extend(line.get(field) for field in (
        "paid", "final_sale", "refunded", "credited", "remaining", "sku", "qty", "kit_parts", "parts",
    ))
    return key(json.dumps(values, sort_keys=True, separators=(",", ":")))


async def read_ticket(svc: Services, payload: dict, virtual_now: str) -> tuple[Ticket, dict]:
    tid = payload["ticket_id"]
    raw = await svc.call("helpdesk_get_ticket", ticket_id=tid)
    info = raw.get("ticket", raw)
    if info.get("id", tid) != tid or any(
        obj.get("merged_into") or obj.get("ticket_id", tid) != tid for obj in (raw, info)
    ):
        raise Fault("ticket_mismatch")
    text = raw.get("text") or info.get("text") or ""
    if not isinstance(text, str) or not text.strip():
        raise Fault("missing_ticket_text")
    opened = clock(info.get("opened_at") or info.get("created_at") or virtual_now)
    if opened > clock(virtual_now):
        raise Fault("future_open")
    intent = await classify(text, svc)
    base = dict(ticket_id=tid, opened_at=opened, safety=intent.safety, legal=intent.legal)
    if intent.legal or intent.safety:
        return Ticket(**base), {}
    oid = payload.get("order_id") or info.get("order_id")
    if oid and info.get("order_id") and info["order_id"] != oid:
        raise Fault("order_mismatch")
    lookup_email = None
    if not oid:
        email = info.get("email") or info.get("customer_email")
        if not email:
            emails = set(re.findall(r"[\w.+-]+@[\w.-]+\.[a-zA-Z]{2,}", text))
            if len(emails) == 1:
                email = emails.pop()
        if email:
            lookup_email = email
            found = await svc.call("payments_find_orders", query=email)
            ids = found
            if isinstance(found, dict):
                ids = found.get("order_ids", found.get("orders", found.get("matches", [])))
            if isinstance(ids, list) and len(ids) == 1:
                oid = (ids[0].get("order_id") or ids[0].get("id")) if isinstance(ids[0], dict) else ids[0]
        if not oid:
            return Ticket(**base), {}
    raw_order = await svc.call("payments_get_order", order_id=oid)
    order = raw_order.get("order", raw_order)
    if order.get("order_id", oid) != oid or order.get("id", oid) != oid:
        raise Fault("order_mismatch")
    order_email = order.get("customer_email") or order.get("email")
    if lookup_email and order_email and lookup_email.casefold() != order_email.casefold():
        raise Fault("customer_mismatch")
    gift = order_flag(order, "gift", "is_gift", "gift")
    buyer = order.get("customer") or order.get("customer_id")
    customer = info.get("customer") or info.get("customer_id")
    if buyer and customer and buyer != customer and not gift:
        raise Fault("customer_mismatch")
    if not customer:
        raise Fault("customer_missing")
    dispute = order_flag(order, "dispute_open", "open_dispute", "dispute")
    count = 0 if dispute else await return_count(svc, customer)
    if dispute or count > 3:
        return Ticket(**base, dispute=dispute, returns_90d=count), {}
    if intent.choice == "undecided" and intent.fault in {"none", "wrong_item"}:
        raise Fault("unclear_request")
    line, shipping = line_of(order, info, text)
    if cents(line.get("qty", 1)) != 1:
        raise Fault("ambiguous_quantity")
    paid = cents(line["paid"])
    remaining = available(line)
    item = Item(
        line_id=line.get("line_id") or line["id"], paid_cents=paid,
        prior_cents=paid - remaining, final_sale=flag(line.get("final_sale"), "final_sale"),
        original_unused=intent.unused, missing_parts=intent.missing_parts,
        fault=intent.fault, kit=kit_share(line, text),
    )
    ship_id, fee = shipping_balance(order, shipping)
    if ship_id == item.line_id:
        raise Fault("ambiguous_shipping")
    delivered = order.get("delivered_on") or order.get("delivered_at") or order["delivery_date"]
    day = clock(delivered).date() if "T" in delivered else date.fromisoformat(delivered)
    ticket = Ticket(
        **base, order_id=oid, items=(item,), delivered_on=day, shipping_cents=fee,
        gift_recipient=gift, returns_90d=count, choice=intent.choice,
        replacement="declined" if intent.declines_replacement else "available",
    )
    return ticket, {
        "purchase": purchase_signature(order, line), "balance": remaining, "order": oid,
        "line": item.line_id, "customer": customer, "gift": gift, "shipping_balance": fee,
        "shipping_line": ship_id, "exchange_sku": info.get("exchange_sku"),
    }
