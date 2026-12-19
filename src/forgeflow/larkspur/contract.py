"""Public Larkspur service contract. Business rules must come from discovery."""

import re
from datetime import date, datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from ..sim.gateway import Fault, Services

FIELDS = {
    "helpdesk_get_ticket": "ticket_id",
    "helpdesk_search": "query",
    "helpdesk_merge": "ticket_id into_ticket_id idempotency_key",
    "helpdesk_reply": "ticket_id text idempotency_key",
    "helpdesk_set_status": "ticket_id status idempotency_key",
    "orders_get": "order_id",
    "orders_search": "customer",
    "orders_update_address": "order_id address idempotency_key",
    "orders_get_subscription": "subscription_id",
    "subscription_skip": "subscription_id week idempotency_key",
    "subscription_swap": "subscription_id meal idempotency_key",
    "subscription_pause": "subscription_id until_week idempotency_key",
    "subscription_cancel": "subscription_id idempotency_key",
    "payments_get": "order_id",
    "payments_refund": "order_id amount reason idempotency_key",
    "payments_issue_credit": "order_id amount reason idempotency_key",
    "teamchat_post": "channel text idempotency_key",
    "teamchat_request_approval": "amount reason channel subject idempotency_key",
    "teamchat_get_approval": "approval_id",
    "kitchen_get_cutoffs": "",
    "kitchen_file_packing_report": "week summary idempotency_key",
    "policy_list": "",
    "policy_read": "page_id",
}


def local_time(virtual_now: str, tz: str = "Europe/Dublin") -> datetime:
    try:
        now = datetime.fromisoformat(virtual_now)
        if now.tzinfo is None:
            raise ValueError
        return now.astimezone(ZoneInfo(tz))
    except (TypeError, ValueError, ZoneInfoNotFoundError):
        raise Fault("invalid_virtual_time") from None


def work_id(kind: str, payload: dict) -> str:
    """A retry can have a new request ID. Scope this identity to the run and product."""
    if kind == "ticket.created":
        ticket = payload.get("ticket_id")
        if isinstance(ticket, str) and ticket.strip():
            return "ticket:" + ticket
    elif kind == "schedule.packing_report" and payload.get("job") == "packing_report":
        week = payload.get("week")
        if isinstance(week, str) and re.fullmatch(r"\d{4}-W\d{2}", week):
            try:
                date.fromisocalendar(int(week[:4]), int(week[-2:]), 1)
            except ValueError:
                pass
            else:
                return "packing:" + week
    raise Fault("invalid_larkspur_delivery")


def verify_catalog(svc: Services):
    return svc.check_contract(FIELDS)
