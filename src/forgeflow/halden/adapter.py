"""Adapter for trusted, synthetic deliveries on a dedicated local product."""

from typing import Any

from ..models import Delivery
from .desk import Desk
from .models import Approval, Open

LOCAL_PRODUCT = "halden-local"


def deliver_local(
    desk: Desk, request: str, kind: str, virtual_now: str, payload: dict[str, Any]
) -> Delivery:
    try:
        if kind in {"ticket.created", "ticket.updated"}:
            event = Open(kind=kind, request_id=request, virtual_now=virtual_now, ticket=payload)
        elif kind == "approval.decided":
            reserved = {"kind", "request_id", "virtual_now"}
            if reserved.intersection(payload):
                raise ValueError("Envelope field in payload")
            event = Approval(request_id=request, virtual_now=virtual_now, **payload)
        else:
            raise ValueError("Unsupported local event")
    except ValueError:
        return Delivery(request_id=request, status="rejected", served_by_version="unavailable",
                        summary="Unsupported event or invalid structured facts.")
    outcome = desk.handle(event)
    return Delivery(
        request_id=request, status=outcome.status, served_by_version=f"halden-{outcome.version}",
        summary=outcome.model_dump_json(exclude_none=True),
    )
