"""Drive the live test-mode services. Never represent an unsettled refund as complete."""

from contextlib import nullcontext
from datetime import datetime

from pydantic import ValidationError

from ..halden.desk import reply
from ..halden.models import Decision
from ..halden.policy import decide
from .gateway import Fault, Services
from .intake import (
    clock, line_of, order_flag, purchase_signature, read_ticket, return_count, shipping_balance,
)
from .journal import key
from .verification import verify_benefit


class Shift:
    """Serialize writes and callback transitions while allowing concurrent reads."""

    def __init__(self, svc: Services, *, pin=None):
        self.pin = pin
        self.svc = svc
        self.run = svc.run
        self.db = svc.journal

    def version(self, when: datetime) -> str:
        change = self.pin["effective"] if self.pin else self.db.get(self.run, "policy", "effective")
        return "v2" if change and when >= clock(change) else "v1"

    def save(self, case):
        self.db.put(self.run, "ticket", case["id"], case)

    async def write(self, case, name, tag="", **args):
        idem = key(self.run, case["id"], name, tag)
        cached = self.db.get(self.run, "write", idem)
        if cached is not None:
            return cached
        out = await self.svc.call(name, **args, idempotency_key=idem)
        if not isinstance(out, dict) or not out:
            raise Fault("write_unconfirmed")
        for field in ("amount", "order_id", "line_id", "subject", "ticket_id", "free"):
            if field in args and field in out and (
                type(out[field]) is not type(args[field]) or out[field] != args[field]
            ):
                raise Fault("receipt_mismatch")
        if name.startswith("payments_") or name == "teamchat_request_approval":
            kind = name.removeprefix("payments_") if name.startswith("payments_") else "approval"
            success = (out.get("ok") is True or out.get("success") is True
                       or out.get("accepted") is True or out.get("id") or out.get(kind + "_id")
                       or (name == "payments_label" and "free" in out)
                       or out.get(kind) or out.get("status") in (
                           "ok", "accepted", "created", "issued", "success", "completed",
                           "pending", "queued", "credited", "replaced", "exchanged", "shipped",
                       ))
            if not success:
                raise Fault("write_unconfirmed")
        receipt = {k: out[k] for k in ("approval_id", "refund_id", "id", "status") if k in out}
        self.db.put(self.run, "write", idem, receipt)
        self.db.log(self.run, "write", ticket=case["id"], tool=name,
                    cents=args.get("amount"), status=args.get("status"), key_prefix=idem[:12])
        return receipt

    async def close(self, case, status, text):
        await self.write(case, "helpdesk_reply", ticket_id=case["id"], text=text)
        await self.write(case, "helpdesk_set_status", ticket_id=case["id"], status=status)
        case.update(state="done", final=status)
        self.save(case)
        self.db.log(self.run, "final", ticket=case["id"], status=status,
                    reason=case.get("reason"), version=case["version"])
        return case

    async def refer(self, case, code):
        case.update(state="review", reason=code)
        self.save(case)
        await self.write(case, "helpdesk_note", "review", ticket_id=case["id"],
                         text=f"Manual review required ({code}). Check prior actions first.")
        rules = {
            "overlapping_return": "R6", "balance_changed": "R6, R10",
            "credit_exceeds_remaining": "R6", "order_mismatch": "R9",
            "customer_mismatch": "R9", "inconsistent_balance": "R6",
            "shipping_line_unknown": "R5", "approval_id_missing": "R10",
            "exchange_sku_needed": "R2", "dispute_open": "R11", "return_limit": "R11",
            "approval_mismatch": "R10", "beneficiary_mismatch": "R8",
            "ambiguous_kit": "R12", "conflicting_gift": "R8", "conflicting_dispute": "R11",
        }
        cite = rules.get(code) or ", ".join(case.get("decision", {}).get("clauses", []))
        text = "A team member will review your request."
        if cite:
            text += f" ({cite})"
        return await self.close(case, "with_person", text + "\nHalden Trail Support")

    async def ticket(self, payload, now, *, write_lock=None):
        tid = payload["ticket_id"]
        if not isinstance(tid, str) or not tid:
            raise Fault("invalid_ticket_id")
        guard = write_lock if write_lock is not None else nullcontext()
        async with guard:
            case = self.db.get(self.run, "ticket", tid)
            if case:
                return await self.advance(case)
        case = {"id": tid, "version": self.version(clock(now)), "state": "ready"}
        try:
            ticket, meta = await read_ticket(self.svc, payload, now)
            version = self.version(ticket.opened_at)
            decision = decide(ticket, version)
            case.update(meta, version=version, decision=decision.model_dump(mode="json"))
            if (decision.action == "handoff" and decision.clauses in {("R1",), ("R2",)}
                    and ticket.items and ticket.items[0].original_unused is None
                    and ticket.delivered_on <= ticket.opened_at.date()):
                case["question"] = "Is the item unused and in its original condition?"
            if decision.action == "replacement":
                alternate = ticket.model_copy(update={"replacement": "out_of_stock"})
                case["fallback"] = decide(alternate, version).model_dump(mode="json")
        except Fault as exc:
            if str(exc) in {"503", "502", "504", "429", "timeout", "unavailable"}:
                raise
            case.update(state="review", reason=str(exc))
        except (ValueError, KeyError, TypeError, AttributeError, ValidationError):
            case.update(state="review", reason="unverified_facts")
        async with guard:
            current = self.db.get(self.run, "ticket", tid)
            if current:
                return await self.advance(current)
            self.save(case)
            if case["state"] != "review":
                self.log_decision(case)
            return await self.advance(case)

    def log_decision(self, case):
        d = case["decision"]
        self.db.log(self.run, "decision", ticket=case["id"], version=case["version"],
                    action=d["action"], cents=d["amount_cents"], clauses=d["clauses"],
                    approval=d["approval_required"])

    async def revalidate(self, case) -> str | None:
        """A waiting approval cannot authorize a changed purchase."""
        raw = await self.svc.call("payments_get_order", order_id=case["order"])
        try:
            order = raw.get("order", raw)
            if any(order.get(k, case["order"]) != case["order"] for k in ("order_id", "id")):
                return "order_mismatch"
            if order_flag(order, "dispute_open", "open_dispute", "dispute"):
                return "dispute_open"
            line, shipping = line_of(order, {"line_id": case["line"]}, "")
            if purchase_signature(order, line) != case.get("purchase"):
                return "balance_changed"
            if case["decision"]["shipping_cents"]:
                ship_id, remaining = shipping_balance(order, shipping)
                if ship_id != case["shipping_line"] or remaining != case["decision"]["shipping_cents"]:
                    return "balance_changed"
        except (Fault, KeyError, ValueError, TypeError, AttributeError):
            return "balance_changed"
        if await return_count(self.svc, case["customer"]) > 3:
            return "return_limit"
        return None

    async def advance(self, case):
        if case["state"] == "settling":
            if case["pending"] and set(case["pending"]) == set(case["settled"]):
                return await self.close(case, "solved", reply(Decision.model_validate(case["decision"])))
            return case
        if case["state"] in {"done", "approval"}:
            return case
        if case["state"] == "review":
            return await self.refer(case, case["reason"])
        d = Decision.model_validate(case["decision"])
        if case.get("question"):
            return await self.close(case, "waiting_on_customer", reply(d, case["question"]))
        if d.action in {"identify", "offer", "decline", "handoff"}:
            status = {"decline": "solved", "handoff": "with_person"}.get(
                d.action, "waiting_on_customer"
            )
            return await self.close(case, status, reply(d))
        if case["state"] == "denied":
            return await self.close(case, "with_person", reply(d, "A specialist will review this."))
        tid = case["id"]
        line = dict(line_id=case["line"], order_id=case["order"])
        if d.shipping_cents and not case.get("shipping_line"):
            return await self.refer(case, "shipping_line_unknown")
        requesting = d.approval_required and not case.get("approved")
        try:
            verify_benefit(case, d, issuing=not requesting)
        except Fault as exc:
            return await self.refer(case, str(exc))
        if d.action == "exchange" and not case.get("exchange_sku"):
            return await self.refer(case, "exchange_sku_needed")
        self.svc.validate("payments_label", **line, free=d.label_cents == 0,
                          idempotency_key=key(self.run, tid, "payments_label", ""))
        claims = [case["line"]]
        if d.shipping_cents:
            claims.append(case["shipping_line"])
        for lid in claims:
            if self.db.get(self.run, "claim", key(case["order"], lid), tid) != tid:
                return await self.refer(case, "overlapping_return")
        for lid in claims:
            self.db.put(self.run, "claim", key(case["order"], lid), tid)
        reason = f"{tid} {' '.join(d.clauses)}"
        if requesting:
            response = await self.write(
                case, "teamchat_request_approval", amount=d.amount_cents,
                reason=reason, subject=tid, channel="refund-approvals",
            )
            aid = response.get("approval_id") or response.get("id")
            if not isinstance(aid, str) or not aid:
                return await self.refer(case, "approval_id_missing")
            if self.db.get(self.run, "approval", aid, tid) != tid:
                return await self.refer(case, "approval_id_duplicate")
            await self.write(case, "helpdesk_note", "approval", ticket_id=tid,
                             text=f"R10 approval requested for {d.amount_cents} cents. {reason}")
            case.update(approval=aid, state="approval")
            with self.db.transaction():
                self.save(case)
                self.db.put(self.run, "approval", aid, tid)
            return await self.consume_early("approval.decided", aid, case)
        if d.action == "replacement":
            try:
                await self.write(case, "payments_replacement", **line)
            except Fault as exc:
                if str(exc) != "out_of_stock":
                    raise
                case["decision"] = case.pop("fallback")
                self.save(case)
                self.log_decision(case)
                return await self.advance(case)
        elif d.action == "exchange":
            await self.write(case, "payments_exchange", **line, sku=case["exchange_sku"])
        elif d.action == "credit":
            await self.write(case, "payments_credit", **line, amount=d.base_cents + d.bonus_cents,
                             reason=reason, customer=case["customer"])
            if d.shipping_cents:
                await self.write(case, "payments_credit", "shipping", order_id=case["order"],
                                 line_id=case["shipping_line"], amount=d.shipping_cents,
                                 reason=reason, customer=case["customer"])
        elif d.action == "refund":
            parts = [(case["line"], d.base_cents)]
            if d.shipping_cents:
                parts.append((case["shipping_line"], d.shipping_cents))
            pending = {}
            for lid, amount in parts:
                response = await self.write(
                    case, "payments_refund", lid, order_id=case["order"],
                    line_id=lid, amount=amount, reason=reason,
                )
                rid = response.get("refund_id") or response.get("id")
                if (not isinstance(rid, str) or not rid or rid in pending
                        or self.db.get(self.run, "refund", rid, tid) != tid):
                    return await self.refer(case, "refund_id_missing_or_duplicate")
                pending[rid] = amount
            case["pending"] = pending
        await self.write(case, "payments_label", **line, free=d.label_cents == 0)
        if d.action != "refund":
            return await self.close(case, "solved", reply(d))
        case.update(state="settling", settled=[])
        with self.db.transaction():
            self.save(case)
            for rid in case["pending"]:
                self.db.put(self.run, "refund", rid, tid)
        for rid in case["pending"]:
            case = await self.consume_early("refund.settled", rid, case)
        return case

    async def consume_early(self, event, ref, case):
        data = self.db.get(self.run, "early", key(event, ref))
        if data:
            try:
                case = await self.notify(event, data)
            except Fault as exc:
                if str(exc) != "event_mismatch":
                    raise
                self.db.log(self.run, "ignored_event", event=event, reason="mismatch")
        return case

    async def notify(self, event, data):
        if event not in {"approval.decided", "refund.settled"}:
            raise Fault("unknown_event")
        approval = event == "approval.decided"
        family = "approval" if approval else "refund"
        ref = data.get(family + "_id")
        if not isinstance(ref, str) or not ref or type(data.get("amount")) is not int:
            raise Fault("invalid_reference")
        if data["amount"] <= 0:
            raise Fault("invalid_reference")
        if approval:
            if not data.get("subject") or data.get("decision") not in {"approved", "rejected"}:
                raise Fault("event_mismatch")
        elif not data.get("order_id") or data.get("status") != "settled":
            raise Fault("event_mismatch")
        tid = self.db.get(self.run, family, ref)
        if not tid:
            fields = {"approval_id", "decision", "subject", "refund_id", "order_id", "status", "amount"}
            # Keep the first decision when contradictory notifications arrive early.
            early_key = key(event, ref)
            if self.db.get(self.run, "early", early_key) is None:
                self.db.put(self.run, "early", early_key,
                            {k: v for k, v in data.items() if k in fields})
            return {"state": "buffered"}
        case = self.db.get(self.run, "ticket", tid)
        d = Decision.model_validate(case["decision"])
        if approval:
            if (case.get("approval") != ref or data.get("subject") != tid
                    or data["amount"] != d.amount_cents
                    or data.get("decision") not in {"approved", "rejected"}):
                raise Fault("event_mismatch")
            approved = data["decision"] == "approved"
            if "approved" in case and case["approved"] != approved:
                self.db.log(self.run, "ignored_event", event=event, reason="conflict", ticket=tid)
                return case
            if case["state"] == "approval":
                self.db.log(self.run, "approval", ticket=tid, decision=data["decision"],
                            cents=data["amount"])
                if approved:
                    issue = await self.revalidate(case)
                    if issue:
                        return await self.refer(case, issue)
                case.update(approved=approved, authorized_cents=data["amount"] if approved else None,
                            state="ready" if approved else "denied")
                self.save(case)
            return await self.advance(case)
        if (data.get("order_id") != case["order"] or data.get("status") != "settled"
                or case["pending"].get(ref) != data["amount"]):
            raise Fault("event_mismatch")
        if case["state"] == "settling":
            if ref not in case["settled"]:
                case["settled"].append(ref)
                self.save(case)
                self.db.log(self.run, "settlement", ticket=tid, cents=data["amount"])
            return await self.advance(case)
        return case
