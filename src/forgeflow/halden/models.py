"""Trusted facts for one return, plus the local decision and event formats."""

from datetime import date
from typing import Annotated, Literal, Self

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    model_validator,
)

from ..models import Identifier

Count = Annotated[int, Field(strict=True, ge=0, le=10**12)]
Cents = Count
Positive = Annotated[int, Field(strict=True, gt=0)]
Version = Literal["v1", "v2"]
Action = Literal[
    "identify", "handoff", "decline", "offer", "exchange", "replacement", "refund", "credit"
]


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


class Kit(Record):
    part_list_cents: Positive
    total_list_cents: Positive

    @model_validator(mode="after")
    def valid_share(self) -> Self:
        if self.part_list_cents > self.total_list_cents:
            raise ValueError("Kit part exceeds the whole kit")
        return self


class Item(Record):
    line_id: Identifier
    paid_cents: Cents
    prior_cents: Cents = 0
    original_unused: StrictBool | None = None
    final_sale: StrictBool = False
    missing_parts: StrictBool = False
    fault: Literal["none", "defect", "damaged", "wrong_item"] = "none"
    kit: Kit | None = None

    @model_validator(mode="after")
    def valid_prior(self) -> Self:
        if self.prior_cents > self.paid_cents:
            raise ValueError("Prior reimbursement exceeds paid amount")
        return self


class Ticket(Record):
    ticket_id: Identifier
    opened_at: AwareDatetime
    order_id: Identifier | None = None
    matched_email: StrictBool = False
    delivered_on: date | None = None
    items: tuple[Item, ...] = ()
    shipping_cents: Cents = 0
    shipping_refunded: StrictBool = False
    gift_recipient: StrictBool = False
    choice: Literal["refund", "credit", "exchange", "undecided"] = "refund"
    replacement: Literal["available", "declined", "out_of_stock"] = "available"
    safety: StrictBool = False
    legal: StrictBool = False
    dispute: StrictBool = False
    returns_90d: Count = 0
    message: str = ""

    @model_validator(mode="after")
    def distinct_lines(self) -> Self:
        if len({line.line_id for line in self.items}) != len(self.items):
            raise ValueError("Combine repeated order lines first")
        return self


class Decision(Record):
    ticket_id: Identifier
    version: Version
    action: Action
    clauses: tuple[str, ...]
    reason: str
    amount_cents: Cents = 0
    base_cents: Cents = 0
    shipping_cents: Cents = 0
    label_cents: Cents = 0
    bonus_cents: Cents = 0
    approval_required: bool = False
    destination: Literal["original_payment", "store_credit"] | None = None


class Open(Record):
    kind: Literal["ticket.created", "ticket.updated"] = "ticket.created"
    request_id: Identifier
    virtual_now: AwareDatetime
    ticket: Ticket


class Change(Record):
    kind: Literal["change"] = "change"
    request_id: Identifier
    virtual_now: AwareDatetime


class Approval(Record):
    kind: Literal["approval.decided"] = "approval.decided"
    request_id: Identifier
    virtual_now: AwareDatetime
    event_id: Identifier
    approval_id: Identifier
    approved: StrictBool


class Outcome(Record):
    status: Literal["handled", "deferred", "rejected"]
    ticket_status: Literal[
        "waiting_on_customer", "with_person", "pending_approval", "solved"
    ] | None = None
    version: Version
    decision: Decision | None = None
    approval_id: str | None = None
    reply: str = ""
    note: str = ""
