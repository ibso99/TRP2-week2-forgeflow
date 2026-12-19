"""Read world tool replies without interpreting customer text as protocol data."""

import json
from typing import Any


class Fault(Exception):
    """Expose a short error code only. Never include a remote body or token."""


def access_error(value):
    """Only use protocol errors, never customer text or a ticket identifier."""
    if isinstance(value, dict):
        for field in ("code", "status", "error_code", "error", "message"):
            if code := access_error(value.get(field)):
                return code
    if isinstance(value, (int, str)):
        label = str(value).casefold().strip(" .").replace(" ", "_")
        if label in {"401", "unauthorized", "expired", "token_expired", "expired_token",
                     "invalid_token", "token_has_expired", "access_token_expired"}:
            return "token_expired"
        if label in {"run_closed", "run_ended", "run_expired", "run_is_closed"}:
            return "run_closed"
    return None


def error_code(raw) -> str:
    if reason := access_error(raw):
        return reason
    text = str(raw).lower()
    for code in ("exceeds_remaining", "phase_closed", "tool_not_allowed",
                 "channel_unknown", "timeout", "503", "429", "502", "504", "unavailable"):
        if code in text:
            return code
    return "tool_failed"


# Only known transport fields can be followed. Business objects end the traversal.
WRAPPERS = ("result", "data", "output", "value", "response", "payload", "body",
            "observation", "service_result", "structuredContent")
FIELDS = {
    "view": {"people", "personas", "stakeholders"},
    "ask_person": {"answer", "reply", "text"},
    "policy_list": {"pages", "items", "policies"},
    "policy_read": {"page", "text", "body", "content"},
    "payments_get_order": {"order", "lines"},
    "helpdesk_get_ticket": {"ticket", "text", "merged_into"},
    "helpdesk_customer_returns": {"count", "returns", "return_count", "returns_90d"},
    "payments_find_orders": {"orders", "order_ids", "matches"},
    "teamchat_request_approval": {"approval_id", "approval"},
    "payments_refund": {"refund_id", "refund"},
}


def _check(data: Any) -> None:
    if data is False:
        raise Fault("tool_failed")
    if not isinstance(data, dict):
        return
    status = data.get("status")
    if isinstance(status, str):
        status = status.strip().lower()
        if status.isdigit():
            status = int(status)
    if status != "expired" and (reason := access_error(status)):
        raise Fault(reason)
    if (data.get("ok") is False or data.get("success") is False or data.get("error")
            or data.get("accepted") is False or data.get("isError") is True
            or status in ("error", "failed", "refused", "out_of_stock", "unavailable",
                          "declined", "denied", "rejected", "cancelled", "canceled")
            or (type(status) is int and status >= 400)):
        if reason := access_error(data):
            raise Fault(reason)
        raise Fault(error_code((status, data.get("error"), data.get("code"), data.get("message"))))


def _decode(value):
    if isinstance(value, str) and value.lstrip().startswith(("{", "[")):
        try:
            return json.loads(value)
        except ValueError:
            pass
    return value


def _stock_failure(value: Any, *, transport_error: bool) -> bool:
    """Only an explicit stock code can authorize the replacement fallback."""
    failed = transport_error
    stock = False
    for _ in range(8):
        if not isinstance(value, dict):
            return failed and (stock or value == "out_of_stock")
        status = value.get("status")
        if (value.get("replacement_id") or value.get("accepted") is True
                or status in ("created", "shipped", "issued", "completed", "pending")):
            return False
        if status in ("unavailable", "timeout", "denied", "refused", "rejected", 503, 504):
            return False
        error = value.get("error")
        failed = failed or bool(error) or status in ("error", "failed", "out_of_stock")
        if isinstance(error, dict):
            error = error.get("code")
        stock = stock or "out_of_stock" in (error, value.get("code"), status, value.get("error_code"))
        paths = [k for k in (*WRAPPERS, "replacement") if value.get(k) is not None]
        if not paths:
            if value.get("ok") is True or value.get("success") is True or value.get("id"):
                return False
            return failed and stock
        if len(paths) != 1:
            return False
        value = _decode(value[paths[0]])
    return False


def check_payment_mode(data):
    """Reject explicit evidence of a non-test payment environment."""
    if not isinstance(data, dict):
        return
    if (data.get("test_mode", True) is not True or data.get("livemode", False) is not False
            or data.get("payment_mode", "test") not in ("test", "sandbox", "simulation")):
        raise Fault("unsafe_payment_mode")


def world_result(result, operation: str) -> tuple[Any, list[str]]:
    """Return the service value and a safe record of the wrapper names."""
    data = result.structuredContent
    if data is None or data == {}:
        parts = [c.text for c in result.content if c.type == "text"]
        if parts:
            data = _decode("\n".join(parts))
    if operation == "payments_replacement" and _stock_failure(data, transport_error=result.isError):
        raise Fault("out_of_stock")
    if result.isError:
        raise Fault(error_code(data))
    path = []
    fields = FIELDS.get(operation, set())
    for _ in range(8):
        _check(data)
        if operation.startswith("payments_"):
            check_payment_mode(data)
            if isinstance(data, dict):
                for name in ("order", "payment"):
                    check_payment_mode(data.get(name))
        if not isinstance(data, dict) or fields.intersection(data):
            break
        keys = [key for key in WRAPPERS if key in data and data[key] is not None]
        if operation == "view" and "view" in data:
            keys.append("view")
        if not keys and "content" in data and isinstance(data["content"], (dict, list)):
            keys.append("content")
        if not keys:
            break
        if len(keys) != 1:
            raise Fault("ambiguous_world_response")
        key = keys[0]
        path.append(key)
        data = _decode(data[key])
        if (key == "content" and isinstance(data, list) and len(data) == 1
                and isinstance(data[0], dict) and data[0].get("type") == "text"):
            data = _decode(data[0].get("text"))
    else:
        raise Fault("world_response_too_deep")
    if operation in {"payments_get_order", "helpdesk_get_ticket"}:
        if not isinstance(data, dict) or not fields.intersection(data):
            raise Fault("invalid_" + operation + "_response")
    if data is None or (isinstance(data, str) and not data.strip()):
        raise Fault("empty_world_response")
    receipt = {
        "payments_refund": "refund", "payments_credit": "credit",
        "payments_label": "label", "payments_replacement": "replacement",
        "payments_exchange": "exchange", "teamchat_request_approval": "approval",
    }.get(operation)
    if receipt and isinstance(data, dict):
        nested = data.get(receipt)
        _check(nested)
        if isinstance(nested, dict):
            for name in (receipt + "_id", "amount", "order_id", "line_id", "subject"):
                if name in nested and name in data and data[name] != nested[name]:
                    raise Fault("conflicting_receipt")
            data = {**data, **nested}

    return data, path
