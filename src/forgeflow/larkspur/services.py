"""Normalize the Pantry service records at the app boundary."""

import re
from datetime import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from ..sim.gateway import Fault
from .rules import Balance, Order, Subscription
from .schedule import RecordGap

DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


def weekday(value):
    if type(value) is int and 1 <= value <= 7:
        return value
    if isinstance(value, str) and value.lower() in DAYS:
        return DAYS.index(value.lower()) + 1
    raise Fault("unknown_delivery_day")


def local_delivery(value, zone):
    try:
        dt = datetime.fromisoformat(value)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=ZoneInfo(zone))
            if dt.utcoffset() != dt.replace(fold=1).utcoffset():
                raise Fault("ambiguous_delivery_time")
        return dt.isoformat()
    except (ValueError, TypeError, ZoneInfoNotFoundError):
        raise Fault("invalid_delivery_time") from None


def extract(raw, field):
    if not isinstance(raw, dict):
        raise Fault("invalid_service_record")
    data = raw.get(field, raw)
    if not isinstance(data, dict) or data.get("error") or data.get("ok") is False:
        raise Fault("invalid_service_record")
    for name in ("order_id", "ticket_id", "customer", "subscription_id", "approval_id", "amount"):
        if name in data and name in raw and raw[name] != data[name]:
            raise Fault("conflicting_service_record")
    return data


def invoice_flag(record):
    """An invoice needs manual reconciliation before any card or credit action."""
    for field in ("invoice", "invoice_id", "invoiced", "invoice_number", "invoice_adjustment"):
        value = record.get(field)
        if value is not None and value is not False and value != "":
            return True
    for field in ("billing", "payment_method", "billing_method"):
        if "invoice" in str(record.get(field, "")).casefold():
            return True
    return False


def select_cutoff(raw, week, day):
    if not isinstance(raw, dict):
        raise Fault("missing_cutoffs")
    zone = raw.get("tz", raw.get("timezone", "Europe/Dublin"))
    if "cutoffs" in raw:
        day = weekday(day)
        rows = raw["cutoffs"]
        if isinstance(rows, dict) and any(not isinstance(v, dict) for v in rows.values()):
            raise Fault("invalid_cutoffs")
        if isinstance(rows, dict):
            rows = [dict(v, delivery_day=k) for k, v in rows.items()]
        if not isinstance(rows, list):
            raise Fault("invalid_cutoffs")
        choices = [r for r in rows if isinstance(r, dict) and weekday(r.get("delivery_day")) == day]
        if len(choices) != 1:
            raise Fault("ambiguous_cutoff")
        row = choices[0]
    else:
        row = raw
    if row.get("week", week) != week or raw.get("week", week) != week:
        raise Fault("wrong_cutoff_week")
    return dict(week=week, day=weekday(row.get("day", row.get("cutoff_day"))),
                time=row.get("time", row.get("cutoff_time")), timezone=row.get("tz", zone))


def ticket_record(raw):
    """Combine envelope metadata with the ticket. Keep real replies and merge references."""
    ticket = dict(extract(raw, "ticket"))
    counter = (type(ticket.get("replies", raw.get("replies"))) is int
               and not isinstance(raw.get("replies"), list))
    for name in ("ticket_id", "order_id", "customer", "status", "merged_into", "replies",
                 "photo", "photo_attached", "has_photo"):
        if name == "status" and "ticket" in raw and raw.get("status") == "ok":
            continue
        values = [r[name] for r in (ticket, raw) if name in r]
        if not values:
            continue
        if name == "merged_into":
            values = [None if v == "" else v for v in values]
            if any(v is not None and (not isinstance(v, str) or not v.strip()) for v in values):
                raise ValueError("invalid_merge")
        if name == "replies":
            counts = [v for v in values if type(v) is int and v >= 0]
            histories = [v for v in values if isinstance(v, list)]
            if (len(histories) + len(counts) != len(values)
                    or len(set(counts + [len(h) for h in histories])) != 1):
                raise ValueError("invalid_reply_history")
            values = histories or [counts[0] or []]
        if any(type(v) is not type(values[0]) or v != values[0] for v in values):
            raise ValueError("conflicting_ticket")
        ticket[name] = values[0]
    if invoice_flag(raw) or invoice_flag(ticket):
        ticket["invoiced"] = True
    result = {"ticket": ticket, "text": raw.get("text")}
    if counter:
        result["count_only"] = True
    return result


def alias(data, name, *alternatives):
    choices = [data[k] for k in (name, *alternatives) if k in data]
    if choices:
        if any(type(v) is not type(choices[0]) or v != choices[0] for v in choices):
            raise ValueError("conflicting_record")
        data[name] = choices[0]


def order_lines(data):
    """Map line IDs to unit prices in cents. Never derive a price from customer text."""
    rows = data.get("items")
    if not isinstance(rows, list):
        return
    if "quantities" in data or "names" in data:
        raise ValueError("ambiguous_lines")
    prices, quantities, names = {}, {}, {}
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("invalid_line")
        line = row.copy()
        alias(line, "quantity", "qty")
        alias(line, "unit_price_cents", "price_cents")
        alias(line, "name", "meal_name")
        name = line.get("name", line.get("meal"))
        ref = line.get("line_id", line.get("meal_id", line.get("sku")))
        if ref is None and isinstance(name, str):
            ref = re.sub(r"\s+", "_", name.strip())
        if not ref or ref in prices or line.get("currency", "EUR") != "EUR":
            raise ValueError("ambiguous_line")
        prices[ref] = line["unit_price_cents"]
        quantities[ref] = line.get("quantity", 1)
        if name:
            names[ref] = name
    data.update(items=prices, quantities=quantities, names=names)


def log_shape(svc, operation, data):
    if (not isinstance(data, dict)
            or svc.journal.get(svc.run, "record_shape", operation) is not None):
        return
    fields = {k: type(v).__name__ for k, v in data.items()
              if isinstance(k, str) and re.fullmatch("[a-z_]{1,40}", k)
              and not any(w in k for w in ("token", "secret", "password", "key"))}
    svc.journal.put(svc.run, "record_shape", operation, fields)
    svc.journal.log(svc.run, "record_shape", operation=operation, fields=fields)


class PantryServices:
    def __init__(self, svc):
        if svc.role != "app":
            raise Fault("app_token_required")
        self.source = svc
        self.role, self.run, self.journal = svc.role, svc.run, svc.journal
        self.day = self.week = None
        self.order_details = {}
        self.subscription_day = None

    async def call(self, operation, **args):
        raw = await self.source.call(operation, **args)
        if operation == "helpdesk_get_ticket":
            return ticket_record(raw)
        if operation == "kitchen_get_cutoffs":
            if not self.week:
                raise Fault("missing_order_context")
            return select_cutoff(raw, self.week, self.day)
        if operation == "teamchat_get_approval":
            return extract(raw, "approval")
        records = {
            "orders_get": ("order", Order),
            "orders_get_subscription": ("subscription", Subscription),
            "payments_get": ("payment", Balance),
        }
        if operation in records:
            field, schema = records[operation]
            data = dict(extract(raw, field))
            if operation in ("orders_get", "payments_get"):
                if invoice_flag(raw) or invoice_flag(data):
                    raise RecordGap("invoice_review")
            for name in schema.model_fields:
                if name == "status" and raw.get("status") == "ok":
                    continue
                if name in raw:
                    if name in data and (type(raw[name]) is not type(data[name]) or raw[name] != data[name]):
                        raise ValueError("conflicting_record")
                    data[name] = raw[name]
            log_shape(self, operation, data)
            if data.get("currency", "EUR") != "EUR" or raw.get("currency", "EUR") != "EUR":
                raise ValueError("wrong_currency")
            if operation == "orders_get":
                alias(data, "customer", "customer_id")
                alias(data, "week", "delivery_week")
                if data.get("order_id", args["order_id"]) != args["order_id"]:
                    raise ValueError("order_identity")
                if "id" in data and data["id"] != args["order_id"]:
                    raise ValueError("order_identity")
                for k in ("delivery_day", "tz", "timezone", "gift_card", "final_sale", "total"):
                    if k in raw:
                        if k in data and data[k] != raw[k]:
                            raise ValueError("conflicting_delivery")
                        data[k] = raw[k]
                alias(data, "tz", "timezone")
                alias(data, "items", "meals")
                self.order_details = data.copy()
                order_lines(data)
            elif operation == "payments_get":
                if data.get("order_id", data.get("id")) != args["order_id"]:
                    raise ValueError("payment_identity")
                data.setdefault("order_id", args["order_id"])
                for name in ("paid", "credited", "refunded", "remaining"):
                    alias(data, name, name + "_cents")
            else:
                alias(data, "customer", "customer_id")
                alias(data, "allergies", "allergens")
                alias(data, "subscription_id", "id")
                if data.get("subscription_id") != args["subscription_id"]:
                    raise ValueError("subscription_identity")
                self.subscription_day = data.get("delivery_day")
                # Missing diet or menu evidence must never authorize a swap.
                data.setdefault("restrictions", None)
                data.setdefault("allergies", None)
                meals = data.get("meals")
                if isinstance(meals, dict) and all(
                        isinstance(v, dict) and {"available", "allergens", "restrictions"} <= v.keys()
                        for v in meals.values()):
                    alias(data, "menu", "meals")
                data.setdefault("menu", {})
            result = {k: data[k] for k in schema.model_fields if k in data}
            if operation == "orders_get":
                self.day, self.week = data.get("delivery_day"), data.get("week")
                if result.get("delivered_at"):
                    result["delivered_at"] = local_delivery(data["delivered_at"], data.get("tz"))
            return result
        return raw
