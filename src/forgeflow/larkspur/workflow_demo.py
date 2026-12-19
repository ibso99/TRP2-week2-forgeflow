"""A fictional, in-memory world. No credentials, network, or production policy."""

import asyncio
from collections import Counter
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from ..sim.gateway import Services
from ..sim.journal import Journal
from .contract import FIELDS, verify_catalog
from .desk import Desk
from .rules import Policy

NOW = "2026-12-14T08:00:00+00:00"
WEEK = "2026-W51"
JOB = {"job": "packing_report", "week": WEEK}
EXAMPLE = Policy(
    version="fiction-1", approval_limit=1000, approve_at_limit=False,
    allow_at_cutoff=False, complaint_hours=24, missing="refund", spoiled="credit",
    accounts="accounts", ops="ops", office="office-orders", signature="Demo desk",
)


class Kitchen:
    """Simulate service responses, committed effects and lost acknowledgements."""

    def __init__(self):
        self.tickets, self.orders, self.subs, self.balances = {}, {}, {}, {}
        self.approvals, self.refunds, self.receipts = {}, {}, {}
        self.effects, self.reports, self.posts = Counter(), [], []
        self.lose = set()
        self.cutoff = dict(week=WEEK, day=1, time="09:00", timezone="Europe/Dublin")

    def desk(self, db, policy=EXAMPLE, run="local"):
        svc = Services(self, db, run, "rehearsal")
        for tool, fields in FIELDS.items():
            names = fields.split()
            svc.schemas[tool] = {
                "type": "object", "required": names, "additionalProperties": False,
                "properties": {k: {"type": "integer" if k == "amount" else "string"} for k in names},
            }
        verify_catalog(svc)
        return Desk(svc, policy, asyncio.Lock())

    def add(self, ticket, text, *, delivered=False, office=False, amount=1200):
        order, sub = "box-" + ticket, "sub-" + ticket
        payload = dict(ticket_id=ticket, order_id=order)
        self.tickets[ticket] = {
            "text": text, "ticket": dict(**payload, text="", customer="buyer", merged_into=None,
                                         status="open", replies=[]),
        }
        self.orders[order] = dict(
            order_id=order, customer="buyer", week=WEEK, billing="office" if office else "household",
            subscription_id=sub, delivered_at="2026-12-14T07:00:00Z" if delivered else None,
            items={"soup": amount}
        )
        self.subs[sub] = dict(
            subscription_id=sub, customer="buyer", status="active", allergies=["MILK"],
            restrictions=[], menu={
                "rice": dict(available=True, allergens=[], restrictions=[]),
                "cream": dict(available=True, allergens=["milk"], restrictions=[]),
            },
        )
        self.balances[order] = dict(order_id=order, paid=amount, remaining=amount,
                                    refunded=0, credited=0)
        return payload

    async def call_tool(self, tool, args):
        reads = {
            "helpdesk_get_ticket": (self.tickets, "ticket_id"),
            "orders_get": (self.orders, "order_id"),
            "orders_get_subscription": (self.subs, "subscription_id"),
            "payments_get": (self.balances, "order_id"),
            "teamchat_get_approval": (self.approvals, "approval_id"),
        }
        if tool in reads:
            table, field = reads[tool]
            result = table[args[field]]
        elif tool == "kitchen_get_cutoffs":
            result = self.cutoff
        else:
            stamp = args["idempotency_key"]
            if stamp not in self.receipts:
                self.receipts[stamp] = (tool, deepcopy(args), self.commit(tool, args))
                self.effects[tool] += 1
            name, original, result = self.receipts[stamp]
            if (name, original) != (tool, args):
                raise ValueError("conflicting write")
            if tool in self.lose:
                raise TimeoutError
        return SimpleNamespace(structuredContent={"data": deepcopy(result)}, isError=False)

    def commit(self, tool, args):
        receipt = {"ok": True}
        if tool == "teamchat_request_approval":
            ref = f"a{len(self.approvals)}"
            receipt.update(approval_id=ref)
            self.approvals[ref] = dict(approval_id=ref, subject=args["subject"],
                                       amount=args["amount"], decision="pending")
        elif tool in ("payments_refund", "payments_issue_credit"):
            order, amount = args["order_id"], args["amount"]
            bal = self.balances[order]
            if not 0 < amount <= bal["remaining"]:
                raise ValueError("exceeds_remaining")
            bal["remaining"] -= amount
            refund = tool == "payments_refund"
            bal["refunded" if refund else "credited"] += amount
            if refund:
                ref = f"r{len(self.refunds)}"
                self.refunds[ref] = dict(refund_id=ref, order_id=order, amount=amount, status="settled")
                receipt.update(refund_id=ref)
            else:
                receipt.update(credit_id="credit-" + order)
        elif tool == "helpdesk_merge":
            self.tickets[args["ticket_id"]]["ticket"]["merged_into"] = args["into_ticket_id"]
        elif tool == "helpdesk_reply":
            self.tickets[args["ticket_id"]]["ticket"]["replies"].append(args["text"])
        elif tool == "helpdesk_set_status":
            self.tickets[args["ticket_id"]]["ticket"]["status"] = args["status"]
        elif tool == "teamchat_post":
            self.posts.append((args["channel"], args["text"]))
        elif tool == "kitchen_file_packing_report":
            self.reports.append(args["summary"])
        elif tool.startswith("subscription_"):
            sub = self.subs[args["subscription_id"]]
            if tool == "subscription_cancel":
                sub["status"] = "cancelled"
            else:
                field = {"subscription_skip": "week", "subscription_swap": "meal",
                         "subscription_pause": "until_week"}[tool]
                sub[field] = args[field]
        elif tool == "orders_update_address":
            self.orders[args["order_id"]]["address"] = args["address"]
        else:
            raise ValueError("unsupported tool")
        return receipt

    def decide(self, decision, ref="a0"):
        self.approvals[ref].update(by="tester", decision=decision)
        return self.approvals[ref].copy()


async def rehearse(db):
    world = Kitchen()
    desk = world.desk(db)
    print("SYNTHETIC WORKFLOWS | No live policy or external calls")
    for ticket, text, expected, delivered, office in [
        ("1", "Skip 2026-W51", "solved", False, False),
        ("2", "Swap to cream", "held", False, False),
        ("3", "Missing soup", "held", True, True),
        ("4", "Spoiled soup, credit please", "solved", True, False),
        ("5", "Missing soup", "waiting", True, False),
    ]:
        payload = world.add(ticket, text, delivered=delivered, office=office,
                            amount=600 if ticket == "4" else 1200)
        result = await desk.handle("ticket.created", payload, NOW)
        if result != expected:
            raise RuntimeError(f"Unexpected result for {ticket}")
        print(f"{ticket} • {text}{' (office)' if office else ''} → {result}")
    approval = world.decide("approved")
    for _ in range(2):
        await desk.handle("approval.decided", approval, NOW)
    for _ in range(2):
        result = await desk.handle("refund.settled", world.refunds["r0"], NOW)
        await desk.handle("schedule.packing_report", JOB, "2026-12-14T09:00:00Z")
    if result != "solved" or len(world.refunds) != 1 or len(world.reports) != 1:
        raise RuntimeError("Check duplicate handling")
    print("Replay passed | 1 refund, 1 credit, 1 packing report")
    print(world.reports[0])


if __name__ == "__main__":
    with TemporaryDirectory() as folder:
        journal = Journal(Path(folder))
        try:
            asyncio.run(rehearse(journal))
        finally:
            journal.close()
