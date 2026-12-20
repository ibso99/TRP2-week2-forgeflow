"""Restartable Larkspur workflow for the isolated practice world."""

import asyncio
import re

from pydantic import ValidationError

from ..sim.gateway import Fault, Services
from ..sim.journal import key
from .contract import local_time, work_id
from .mold import fingerprint
from .records import RecordGap
from .services import PantryServices, invoice_flag
from .rules import (
    Balance, Cutoff, Order, Policy, Subscription, amendment, compensation, monday, parse,
)


def identifier(value) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[\w-]{1,80}", value):
        raise Fault("invalid_reference")
    return value


def matches(record, **expected):
    return isinstance(record, dict) and all(
        type(record.get(k)) is type(v) and record[k] == v for k, v in expected.items()
    )


def ticket_text(raw):
    ticket = raw["ticket"]
    outer, inner = raw.get("text"), ticket.get("text")
    if outer and inner and outer != inner:
        return None
    return outer or inner


class Desk:
    """Share one lock between deliveries for the same rehearsal run."""

    terms = {}

    def __init__(self, svc: Services, policy: Policy, lock: asyncio.Lock, *, pin=None):
        if svc.role != "rehearsal":
            if not isinstance(svc, PantryServices):
                raise Fault("larkspur_release_blocked")
            from .binding import snapshot
            live = (snapshot(svc.journal, svc.run, pin) if pin else
                    svc.journal.get(svc.run, "pantry_route", "active", {}))
            if live.get("policy_hash") != fingerprint(policy.model_dump()):
                raise Fault("unverified_pantry_route")
        self.svc, self.policy, self.lock = svc, policy, lock
        self.db, self.run = svc.journal, svc.run

    def save(self, case):
        self.db.put(self.run, "box_case", case["id"], case)

    async def write(self, case, step, operation, **args):
        stamp = key("pantry", self.run, case["id"], step)
        prior = self.db.get(self.run, "box_write", stamp)
        request = {"tool": operation, "args": args}
        if prior:
            if prior["request"] != request:
                raise Fault("changed_write")
            if "receipt" in prior:
                return prior["receipt"]
        else:
            self.db.put(self.run, "box_write", stamp, {"request": request})
        result = await self.svc.call(operation, idempotency_key=stamp, **args)
        if not matches(result, ok=True):
            raise Fault("unconfirmed_write")
        for field in ("order_id", "amount", "subject", "subscription_id", "week", "ticket_id"):
            if field in args and field in result and not matches(result, **{field: args[field]}):
                raise Fault("wrong_receipt")
        receipt = {k: result[k] for k in ("approval_id", "refund_id", "credit_id") if k in result}
        with self.db.transaction():
            self.db.put(self.run, "box_write", stamp, {"request": request, "receipt": receipt})
            self.db.log(self.run, "write", tool=operation, cents=args.get("amount"), step=step)
        return receipt

    async def handle(self, kind: str, payload: dict, virtual_now: str) -> str:
        now = local_time(virtual_now)
        async with self.lock:
            if kind in ("approval.decided", "refund.settled"):
                return await self.event(kind, payload)
            item = work_id(kind, payload)
            if kind == "schedule.packing_report":
                return await self.report(item, payload["week"])
            order_id = identifier(payload.get("order_id"))
            ticket_id = identifier(payload["ticket_id"])
            case = self.db.get(self.run, "box_case", item)
            if case and case["order_id"] != order_id:
                raise Fault("changed_ticket_order")
            if not case:
                case = dict(id=item, ticket_id=ticket_id, order_id=order_id,
                            policy=self.policy.model_dump(), stage="new")
                try:
                    await self.plan(case, now)
                except RecordGap as exc:
                    self.review(case, str(exc))
                except (ValidationError, ValueError, TypeError, KeyError):
                    self.review(case, "incomplete_records")
                with self.db.transaction():
                    if reference := case.get("claim"):
                        if self.db.get(self.run, "box_claim", reference):
                            self.review(case, "possible_duplicate")
                        else:
                            self.db.put(self.run, "box_claim", reference, item)
                    if case.get("primary_key") and case["stage"] in ("pay", "office", "approve"):
                        self.db.put(self.run, "box_primary", case["primary_key"], ticket_id)
                    self.save(case)
            return await self.advance(case, now)

    @staticmethod
    def review(case, reason):
        case.update(stage="review", reason=reason)

    parse_request = staticmethod(parse)

    async def request_for(self, text, order, now):
        return self.parse_request(text)

    @staticmethod
    def photo(ticket):
        flags = [ticket[k] for k in ("photo", "photo_attached", "has_photo") if k in ticket]
        return bool(flags) and all(value is True for value in flags)

    async def read_order(self, case, ticket, text, now=None):
        return Order.model_validate(await self.svc.call("orders_get", order_id=case["order_id"]))

    async def subscription(self, sid):
        raw = await self.svc.call("orders_get_subscription", subscription_id=sid)
        return Subscription.model_validate(raw)

    async def plan(self, case, now):
        raw = await self.svc.call("helpdesk_get_ticket", ticket_id=case["ticket_id"])
        ticket = raw["ticket"]
        if not matches(ticket, ticket_id=case["ticket_id"], order_id=case["order_id"]):
            raise Fault("ticket_mismatch")
        if ticket["merged_into"] is not None or ticket["status"] in ("solved", "closed"):
            case.update(stage="ignored")
            return
        text = ticket_text(raw)
        if ticket["status"] != "open" or ticket["replies"] != [] or not isinstance(text, str):
            self.review(case, "check_ticket")
            return
        if invoice_flag(ticket) or re.search(r"\binvoice(?:s|d)?\b|\binvoicing\b", text, re.I):
            self.review(case, "invoice_review")
            return
        order = await self.read_order(case, ticket, text, now)
        if order.order_id != case["order_id"] or order.customer != ticket["customer"]:
            self.review(case, "identity")
            return
        office = order.billing == "office" or (bool(self.terms) and order.customer.startswith("office-"))
        case.update(week=order.week, office=office)
        try:
            monday(order.week)
        except Fault:
            self.review(case, "check_week")
            return
        req = await self.request_for(text, order, now)
        case.update(action=req.action)
        if self.terms and req.action in ("missing", "spoiled") and self.terms["merge"]:
            identity = key(order.order_id, order.customer, req.action, req.value, str(req.credit_consent),
                           req.quantity, req.whole_box)
            primary = self.db.get(self.run, "box_primary", identity)
            if primary and primary != case["ticket_id"]:
                case.update(stage="merge", primary=primary)
                return
            case["primary_key"] = identity
        office_review = office and self.terms.get("office") and req.action == "missing"
        if (office and not office_review) or req.action == "review":
            reason = "address_needed" if req.value == "address_needed" else "clarify"
            self.review(case, "office_authority" if case["office"] else reason)
            return
        if req.action in ("missing", "spoiled"):
            balance = Balance.model_validate(
                await self.svc.call("payments_get", order_id=order.order_id)
            )
            try:
                case["photo_required"] = self.terms.get("photo", False) and req.action == "spoiled"
                remedy, amount, approval = compensation(
                    req, order, balance, now, self.policy, require_photo=self.terms.get("photo", False),
                    photo=self.photo(ticket), office_review=office_review,
                )
            except Fault as exc:
                self.review(case, str(exc))
                return
            case.update(count_only=raw.get("count_only", False),
                        order_hash=fingerprint(order.model_dump()), text_hash=fingerprint(text),
                        customer_hash=fingerprint(order.customer), reply_hashes=[])
            if office_review:
                case.update(office_check=True, accounts_check=approval)
            case.update(stage="office" if office_review else "approve" if approval else "pay",
                        remedy=remedy,
                        claim=key(order.order_id, req.value), balance=balance.model_dump(),
                        amount=amount, subject=f"Ticket {case['ticket_id']} order {order.order_id}")
            return
        if not order.subscription_id:
            self.review(case, "no_subscription")
            return
        sub = await self.subscription(order.subscription_id)
        cutoff = Cutoff.model_validate(await self.svc.call("kitchen_get_cutoffs"))
        try:
            if self.terms:
                req, order, cutoff = self.check_schedule(case, req, order, sub, cutoff, now)
            tool, args = amendment(req, order, sub, cutoff, now, self.policy)
        except Fault as exc:
            self.review(case, str(exc))
            return
        case.update(stage="amend", tool=tool, args=args, cutoff=cutoff.model_dump())

    async def notify(self, case, role, reason):
        await self.write(case, "notify_" + role, "teamchat_post",
                         channel=case["policy"][role], text=f"Ticket {case['ticket_id']} • {reason}")

    async def message(self, case, target, text, status):
        ticket = case["ticket_id"]
        await self.write(case, target + "_message", "helpdesk_reply", ticket_id=ticket,
                         text=text + "\n" + case["policy"]["signature"])
        await self.write(case, target + "_status", "helpdesk_set_status",
                         ticket_id=ticket, status=status)
        if "reply_hashes" in case:
            case.setdefault("reply_steps", []).append(target + "_message")
            case["reply_hashes"].append(fingerprint(text + "\n" + case["policy"]["signature"]))
        case.update(stage=target)
        self.save(case)

    def bind(self, case, field, receipt):
        ref = identifier(receipt.get(field))
        owner = self.db.get(self.run, field, ref)
        if owner and owner != case["id"]:
            raise Fault("conflicting_event_reference")
        with self.db.transaction():
            self.db.put(self.run, field, ref, case["id"])
            case[field] = ref
            self.save(case)

    async def advance(self, case, now):
        stage = case["stage"]
        if stage in ("ignored", "held", "solved", "declined", "waiting", "settling"):
            return stage
        if stage in ("deny", "settle", "pay"):
            # A saved write intent is reconciled with its original idempotency key.
            stamp = key("pantry", self.run, case["id"],
                        {"deny": "declined_message", "settle": "solved_message",
                         "pay": "payment"}[stage])
            prior = self.db.get(self.run, "box_write", stamp)
            if not prior or (stage == "pay" and "receipt" not in prior):
                if not await self.claim_current(case):
                    case.update(stage="stale")
                    self.save(case)
        if case["stage"] == "stale":
            await self.notify(case, "accounts", "claim changed, reconcile before any further action")
            case.update(stage="held")
            self.save(case)
            return "held"
        if case.get("action") == "spoiled":
            await self.notify(case, "ops", "spoiled food complaint")
        if stage == "amend":
            cutoff = Cutoff.model_validate(case["cutoff"])
            if (case["policy"]["allow_at_cutoff"] is None
                    or not cutoff.permits(now, case["policy"]["allow_at_cutoff"])):
                stamp = key("pantry", self.run, case["id"], "change")
                prior = self.db.get(self.run, "box_write", stamp)
                if not prior or "receipt" not in prior:
                    self.review(case, "reconcile_late_change" if prior else "packing_cutoff")
            if case["stage"] == "amend":
                await self.write(case, "change", case["tool"], **case["args"])
                with self.db.transaction():
                    totals = self.db.get(self.run, "box_totals", case["week"], {})
                    totals[case["action"]] = totals.get(case["action"], 0) + 1
                    self.db.put(self.run, "box_totals", case["week"], totals)
                    if case.get("delivery_day") and case["action"] in ("skip", "pause", "swap"):
                        daily = self.db.get(self.run, "box_daily", case["week"], {})
                        counts = daily.setdefault(str(case["delivery_day"]), {})
                        counts[case["action"]] = counts.get(case["action"], 0) + 1
                        self.db.put(self.run, "box_daily", case["week"], daily)
                    case.update(stage="amended")
                    self.save(case)
        if case["stage"] == "amended":
            await self.notify(case, "ops", case["action"] + " confirmed")
            when = f" for {case['week']}" if case.get("delivery_day") else ""
            await self.message(case, "solved", f"Confirmed your {case['action']} request{when}.", "solved")
        elif stage == "approve":
            receipt = await self.write(
                case, "approval", "teamchat_request_approval", amount=case["amount"],
                reason=case["action"], subject=case["subject"], channel=case["policy"]["accounts"]
            )
            self.bind(case, "approval_id", receipt)
            await self.message(case, "waiting", "Your request is awaiting approval.", "pending")
        elif stage == "deny":
            await self.message(case, "declined", "Your request was declined. No payment was made.",
                               "solved")
        elif stage == "pay":
            await self.pay(case)
        elif stage == "settle":
            await self.message(case, "solved", "Your refund has settled.", "solved")
            self.db.log(self.run, "settlement", cents=case["amount"])
        if case["stage"] == "review":
            self.save(case)
            if case["reason"] == "invoice_review":
                await self.notify(case, "accounts", "invoice requires manual review")
                if case.get("office"):
                    await self.notify(case, "office", case["reason"])
            elif case.get("office"):
                await self.notify(case, "office", case["reason"])
                await self.notify(case, "accounts", "check office billing")
            elif case.get("action") in ("missing", "spoiled"):
                await self.notify(case, "accounts", case["reason"])
            else:
                await self.notify(case, "ops", case["reason"])
            await self.message(case, "held", "A team member will review your request.", "pending")
        return case["stage"]

    def reply_history_matches(self, case, replies):
        expected = case["reply_hashes"]
        if isinstance(replies, list):
            return [fingerprint(r) for r in replies] == expected
        # Count-only API: require an unchanged count and receipts for every reply we sent.
        steps = case.get("reply_steps", [])
        if (type(replies) is not int or replies != len(expected) or len(steps) != replies
                or len(set(steps)) != replies or not case.get("count_only")):
            return False
        for step, digest in zip(steps, expected, strict=True):
            record = self.db.get(self.run, "box_write", key("pantry", self.run, case["id"], step), {})
            request = record.get("request", {})
            args = request.get("args", {})
            if ("receipt" not in record or request.get("tool") != "helpdesk_reply"
                    or args.get("ticket_id") != case["ticket_id"] or fingerprint(args.get("text")) != digest):
                return False
        return True

    async def claim_current(self, case):
        try:
            raw = await self.svc.call("helpdesk_get_ticket", ticket_id=case["ticket_id"])
            ticket = raw["ticket"]
            if invoice_flag(ticket):
                return False
            expected_status = "pending" if case["reply_hashes"] else "open"
            if (not matches(ticket, ticket_id=case["ticket_id"], order_id=case["order_id"],
                            status=expected_status, merged_into=None)
                    or (case.get("photo_required") and not self.photo(ticket))
                    or fingerprint(ticket["customer"]) != case["customer_hash"]
                    or fingerprint(ticket_text(raw)) != case["text_hash"]
                    or not self.reply_history_matches(case, ticket["replies"])):
                return False
            current = await self.read_order(case.copy(), ticket, ticket_text(raw))
            return fingerprint(current.model_dump()) == case["order_hash"]
        except (KeyError, TypeError, ValueError):
            return False

    def authorized_payment(self, case):
        """Verify approval receipts against the original policy and saved write requests."""
        amount, action = case["amount"], case["action"]
        policy = case["policy"]
        limit = policy["approval_limit"]
        if (type(amount) is not int or amount <= 0 or type(limit) is not int
                or action not in ("missing", "spoiled") or case["remedy"] not in ("refund", "credit")
                or policy[action] != case["remedy"]):
            return False

        def approved(step, channel, event, ref):
            if not ref or not matches(event, decision="approved", amount=amount,
                                      subject=case["subject"], approval_id=ref):
                return False
            stamp = key("pantry", self.run, case["id"], step)
            saved = self.db.get(self.run, "box_write", stamp, {})
            request = saved.get("request", {})
            return (matches(saved.get("receipt"), approval_id=ref)
                    and request.get("tool") == "teamchat_request_approval"
                    and matches(request.get("args"), channel=channel, subject=case["subject"],
                                amount=amount, reason=action))

        if case.get("office") and not approved("office_approval", policy["office"],
                                               case.get("office_event"), case.get("office_receipt")):
            return False
        # The focused Pantry interview specifies a threshold for refunds only.
        photo_credit = action == "spoiled" and case.get("photo_required") and case["remedy"] == "credit"
        required = amount > limit or (amount == limit and policy["approve_at_limit"])
        if required and not photo_credit:
            return approved("approval", policy["accounts"], case.get("approval_id_event"),
                            case.get("approval_id"))
        return True

    async def pay(self, case):
        if not self.authorized_payment(case):
            self.review(case, "payment_authority_mismatch")
            return
        stamp = key("pantry", self.run, case["id"], "payment")
        if not self.db.get(self.run, "box_write", stamp):
            try:
                raw = await self.svc.call("payments_get", order_id=case["order_id"])
                current = Balance.model_validate(raw).model_dump()
            except RecordGap as exc:
                self.review(case, str(exc))
                return
            except ValidationError:
                current = None
            if current != case["balance"]:
                self.review(case, "balance_changed")
                return
        refund = case["remedy"] == "refund"
        receipt = await self.write(
            case, "payment", "payments_refund" if refund else "payments_issue_credit",
            order_id=case["order_id"], amount=case["amount"], reason=case["action"]
        )
        self.bind(case, "refund_id" if refund else "credit_id", receipt)
        amount = case["amount"]
        euros = f"€{amount // 100}.{amount % 100:02d}"
        if refund:
            await self.message(case, "settling", f"Your {euros} refund is processing.", "pending")
        else:
            await self.message(case, "solved", f"Your {euros} credit has been issued.", "solved")

    async def event(self, kind, payload):
        approval = kind == "approval.decided"
        field = "approval_id" if approval else "refund_id"
        ref = identifier(payload.get(field))
        item = self.db.get(self.run, field, ref)
        if not item:
            return "deferred"
        case = self.db.get(self.run, "box_case", item)
        expected = {field: ref, "amount": case["amount"]}
        if approval:
            decision = payload.get("decision")
            if decision not in ("approved", "rejected"):
                raise Fault("invalid_decision")
            expected.update(subject=case["subject"], decision=decision, by=identifier(payload.get("by")))
        else:
            expected.update(order_id=case["order_id"], status="settled")
        if not matches(payload, **expected):
            raise Fault("event_mismatch")
        if field + "_event" in case:
            if case[field + "_event"] != expected:
                raise Fault("contradictory_event")
        else:
            if case["stage"] != ("waiting" if approval else "settling"):
                return "deferred"
            if approval:
                record = await self.svc.call("teamchat_get_approval", approval_id=ref)
                channel = case["policy"]["accounts"]
                if (not matches(record, **expected) or record.get("channel", channel) != channel
                        or payload.get("channel", channel) != channel):
                    return "deferred"
                case.update(stage="pay" if decision == "approved" else "deny")
            else:
                case.update(stage="settle")
            case[field + "_event"] = expected
            self.save(case)
        return await self.advance(case, None)

    async def report(self, item, week):
        case = self.db.get(self.run, "box_report", item)
        if not case:
            totals = self.db.get(self.run, "box_totals", week, {})
            counts = ", ".join(f"{name}={totals[name]}" for name in sorted(totals))
            case = {"id": item, "summary": f"{week} confirmed changes • {counts or 'none'}"}
            self.db.put(self.run, "box_report", item, case)
        await self.write(case, "file", "kitchen_file_packing_report",
                         week=week, summary=case["summary"])
        return "filed"
