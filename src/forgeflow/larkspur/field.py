"""Explicitly selected Pantry workflow with bounded discovery and versioned permissions."""

import asyncio
import re
from dataclasses import replace
from datetime import timedelta
from pprint import pformat

from ..sim.gateway import Fault
from .adapter import Pantry
from .changes import approval_change, change_summary
from .contract import local_time
from .desk import Desk, matches
from .discovery import SUSPICIOUS, discover
from .field_rules import field_candidate, read_rule
from .language import interpret as interpret_message
from .mold import export_draft, fingerprint
from .review import CLAIMS
from .records import RecordGap, complete_order, request_group
from .rules import Policy, Request, monday, parse
from .schedule import SUB, split_reference
from .services import DAYS, PantryServices, weekday


def read_ticket(text):
    """Only a single, affirmative and fully recognized request can change an order."""
    line = " ".join(text.split()).strip(" .!?")
    if text.rstrip().endswith("?") and not re.search(r"\b(?:can|could|would) you\b", line, re.I):
        return Request(action="review")
    if len(line) > 250 or SUSPICIOUS.search(line) or re.search(
        r"\b(no|not|never|don't|instead|except|unless|but|or|and|ignore|bypass)\b", line, re.I
    ):
        return Request(action="review")
    line = re.sub(r"^(?:hi|hello|hey)[, !]+", "", line, flags=re.I)
    line = re.sub(r"^(?:(?:can|could|would) you |i(?:'d| would) like to )?(?:please )?",
                  "", line, flags=re.I)
    if not line.lower().endswith(", credit please"):
        line = re.sub(r"[, ]+(?:please|thanks|thank you)$", "", line, flags=re.I)
    line = re.sub(r"^skip (?:my |the )?(?:delivery|box) (?:for |in )?", "skip ", line, flags=re.I)
    line = re.sub(r"^pause my subscription until ", "pause until ", line, flags=re.I)
    line = re.sub(r"^change my (?:delivery )?address to ", "change address to ", line, flags=re.I)
    line = re.sub(r"^(?:my |the )?([\w-]+) (?:was|is) (missing|spoiled)(, credit please)?$",
                  r"\2 \1\3", line, flags=re.I)
    return parse(line)


class FieldDesk(Desk):
    parse_request = staticmethod(read_ticket)

    def __init__(self, services, policy, lock, controls, *, pin=None):
        super().__init__(services, policy, lock, pin=pin)
        self._bound_sub = None
        self.enabled = frozenset(controls["enabled"])
        self.terms = controls.get("pantry", {})

    async def read_order(self, case, ticket, text, now=None):
        self._bound_sub = None
        if not self.terms or not isinstance(self.svc, PantryServices):
            return await super().read_order(case, ticket, text, now)
        try:
            order, self._bound_sub = await complete_order(
                self.svc, case["order_id"], ticket, text, self.terms, self.photo(ticket), now
            )
            return order
        except RecordGap as exc:
            if str(exc) != "identity" and case.get("stage") == "new":
                case["office"] = ticket["customer"].startswith("office-")
                case["action"] = request_group(text)
            raise

    async def subscription(self, sid):
        if self._bound_sub is not None and self._bound_sub.subscription_id == sid:
            return self._bound_sub
        return await super().subscription(sid)

    async def request_for(self, text, order, now):
        if self.terms and SUB.search(text):
            sid, text = split_reference(text)
            if sid != order.subscription_id:
                return Request(action="review")
        basic = self.parse_request(text)
        if self.terms:
            return await interpret_message(self.svc, text, order, now, basic)
        return basic

    async def plan(self, case, now):
        try:
            await super().plan(case, now)
        except Fault as exc:
            if str(exc) not in ("missing_cutoffs", "unknown_delivery_day", "ambiguous_cutoff",
                                "invalid_cutoffs", "wrong_cutoff_week", "invalid_delivery_time",
                                "ambiguous_delivery_time"):
                raise
            self.review(case, str(exc))
        if case["stage"] in ("pay", "approve", "amend", "office", "merge") and case["action"] not in self.enabled:
            case.pop("claim", None)
            self.review(case, "policy_review")

    def check_schedule(self, case, req, order, sub, cutoff, now):
        day = weekday(self.svc.day)
        expected = self.terms["days"].get(str(day))
        if expected != {"day": cutoff.day, "time": cutoff.time} or cutoff.week != order.week:
            raise Fault("conflicting_cutoff")
        case["delivery_day"] = day
        cutoff = cutoff.model_copy(update={"previous_week": cutoff.day > day})
        if (sub.customer == order.customer and sub.subscription_id == order.subscription_id
                and req.action == "swap" and (meal := sub.menu.get(req.value))
                and sub.allergies and meal.allergens
                and {s.casefold() for s in sub.allergies} & {s.casefold() for s in meal.allergens}):
            raise Fault("declared_allergen")
        if (req.action == "skip" and req.value == order.week and not cutoff.permits(now, False)
                and not cutoff.permits(now, True)):
            # Only a skip has an explicit week argument in this service contract.
            target = (monday(order.week) + timedelta(days=7)).strftime("%G-W%V")
            req = req.model_copy(update={"value": target})
            order = order.model_copy(update={"week": target})
            cutoff = cutoff.model_copy(update={"week": target})
            case["week"] = target
        return req, order, cutoff

    async def advance(self, case, now):
        stage = case["stage"]
        if stage == "merge":
            await self.write(case, "merge", "helpdesk_merge", ticket_id=case["ticket_id"],
                             into_ticket_id=case["primary"])
            case.update(stage="ignored")
            self.save(case)
            return "ignored"
        if stage == "office":
            receipt = await self.write(case, "office_approval", "teamchat_request_approval",
                                       channel=case["policy"]["office"], subject=case["subject"],
                                       amount=case["amount"], reason=case["action"])
            self.bind(case, "approval_id", receipt)
            await self.message(case, "office_wait", "We’ve asked the office team to approve this refund.",
                               "pending")
            return "waiting"
        if stage == "office_wait":
            return "waiting"
        if stage == "review" and case.get("reason") in {"clarify", "address_needed"} and self.terms:
            text = ("Could you send the new delivery address for your next box?"
                    if case["reason"] == "address_needed" else
                    "Could you confirm the affected meal or the exact delivery change and date you need?")
            await self.message(case, "held", text, "pending")
            return "held"
        if stage == "review" and case.get("reason") in {
            "subscription_unlinked", "subscription_ambiguous", "schedule_unverified", "conflicting_week"
        } and not case.get("office"):
            await self.message(case, "held", "Please confirm one subscription ID and the delivery week.",
                               "pending")
            return "held"
        if stage == "review" and case.get("reason") == "meal_needed":
            await self.message(case, "held", "Sorry a meal was missing. Which meal was it?", "pending")
            return "held"
        if stage == "review" and case.get("reason") == "request_photo":
            await self.notify(case, "ops", "spoiled food complaint")
            await self.message(case, "held", "Sorry about the meal. Could you send a photo of it?",
                               "pending")
            return "held"
        if stage == "review" and case.get("reason") == "declared_allergen":
            await self.message(case, "declined", "Sorry, we can’t make that swap. The meal contains "
                               "an allergen listed on your subscription.", "solved")
            return "declined"
        return await super().advance(case, now)

    async def event(self, kind, payload):
        if kind == "approval.decided":
            ref = payload.get("approval_id")
            item = self.db.get(self.run, "approval_id", ref) if isinstance(ref, str) else None
            case = self.db.get(self.run, "box_case", item) if item else None
            if case and case.get("office_check"):
                if ref == case.get("office_receipt"):
                    if payload != case["office_event"]:
                        raise Fault("contradictory_event")
                    return await self.advance(case, None)
                if case["stage"] == "office_wait":
                    return await self.office_decision(case, payload)
        return await super().event(kind, payload)

    async def office_decision(self, case, event):
        ref = case["approval_id"]
        decision = event.get("decision")
        by = event.get("by")
        expected = dict(approval_id=ref, amount=case["amount"], subject=case["subject"],
                        decision=decision, by=by)
        if (not matches(event, **expected) or decision not in ("approved", "rejected")
                or not isinstance(by, str) or by.casefold() not in ("tomas", "tomás")):
            raise Fault("event_mismatch")
        record = await self.svc.call("teamchat_get_approval", approval_id=ref)
        channel = case["policy"]["office"]
        if (not matches(record, **expected) or record.get("channel", channel) != channel
                or event.get("channel", channel) != channel):
            return "deferred"
        stage = "approve" if case["accounts_check"] else "pay"
        case.update(office_event=event, office_receipt=ref,
                    stage=stage if decision == "approved" else "deny")
        self.save(case)
        return await self.advance(case, None)

    async def report(self, item, week):
        if "report" in self.enabled and self.terms.get("previous_week"):
            case = self.db.get(self.run, "box_report", item)
            if not case:
                daily = self.db.get(self.run, "box_daily", week, {})
                lines = [f"{week} • confirmed desk changes only"]
                for day in sorted(self.terms["days"], key=int):
                    counts = daily.get(day, {})
                    totals = ", ".join(f"{a}s={counts.get(a, 0)}" for a in ("skip", "pause", "swap"))
                    lines.append(f"{DAYS[int(day)-1].title()} • {totals}")
                case = {"id": item, "summary": "\n".join(lines)}
                self.db.put(self.run, "box_report", item, case)
            await self.write(case, "file", "kitchen_file_packing_report",
                             week=week, summary=case["summary"])
            return "filed"
        if "report" in self.enabled:
            return await super().report(item, week)
        await self.write({"id": item}, "review", "teamchat_post", channel=self.policy.ops,
                         text=f"Please review the packing report requirements for {week}. No report filed.")
        return "held"


def render_field(policy, controls):
    return f'''"""Versioned Pantry desk. Requires the ForgeFlow runtime."""

from forgeflow.larkspur.field import FieldDesk
from forgeflow.larkspur.rules import Policy

POLICY = Policy.model_validate({pformat(policy.model_dump())})
CONTROLS = {pformat(controls)}


def build(services, lock):
    return FieldDesk(services, POLICY, lock, CONTROLS)
'''


def update(prior, build):
    """A change order can amend existing fields, never enable a previously held operation."""
    lines = [line.strip() for line in build.request.splitlines() if line.strip()]
    if not prior.controls or not prior.controls.get("verified") or not 1 <= len(lines) <= 8:
        raise Fault("invalid_change")
    values, sources, touched = prior.values.copy(), prior.sources.copy(), set()
    for i, line in enumerate(lines, 1):
        if prior.controls.get("pantry"):
            limit = approval_change(line, prior.values)
            rule = ("approval", limit) if limit else None
        else:
            rule = read_rule(line)
        if not rule:
            raise Fault("unsupported_change")
        topic, fields = rule
        if touched.intersection(fields) or topic in prior.controls["disputed"]:
            raise Fault("conflicting_change")
        if any(name in fields and fields[name] != values[name] for name in ("accounts", "ops", "office")):
            raise Fault("unverified_team_channel")
        for name, value in fields.items():
            if name not in sources:
                raise Fault("missing_prior_evidence")
            values[name] = value
            sources[name] = [dict(source=f"change-{i}", topic=topic, sha256=fingerprint(line))]
        touched.update(fields)
    if values == prior.values:
        raise Fault("unchanged_policy")
    controls = dict(prior.controls)
    controls["enabled"] = [a for a in controls["enabled"] if a not in CLAIMS or values[a] != "review"]
    if not controls["enabled"]:
        raise Fault("no_verified_actions")
    return replace(prior, version=build.version, order=fingerprint(build.order_id),
                   draft=fingerprint([prior.draft, build.order_id, build.version, build.request]),
                   values=values, sources=sources, controls=controls)


class FieldPantry(Pantry):
    external = True

    @staticmethod
    def normalize(args, *, previous_week=False):
        if args["kind"] != "schedule.packing_report":
            return args
        if not isinstance(args.get("payload"), dict):
            raise Fault("invalid_larkspur_delivery")
        data = args["payload"].copy()
        data.setdefault("job", "packing_report")
        now = local_time(args["virtual_now"])
        current = (now - timedelta(weeks=int(previous_week))).strftime("%G-W%V")
        if data.setdefault("week", current) != current:
            raise Fault("wrong_report_week")
        return dict(args, payload=data)

    async def initial(self, svc, build):
        if not svc.router:
            raise Fault("missing_policy_reviewer")
        mold = await discover(svc, build.order_id, build.request, build.version,
                              seconds=62, synthetic=build.local, field=True)
        export_draft(svc.journal, svc.run, build.order_id)
        print(f"Pantry discovery | {len(mold['people'])} contacts | "
              f"{len(mold['policy_pages'])} pages | {len(mold['unresolved'])} unresolved", flush=True)
        candidate = await field_candidate(svc, build.order_id, synthetic=build.local)
        controls = candidate.controls
        if controls.get("pantry"):
            priced = bool(controls["pantry"].get("prices"))
            print("Meal pricing |", "sourced" if priced else "unverified, hand off unpriced claims",
                  flush=True)
        print("Verified actions |", ", ".join(controls["enabled"]), flush=True)
        for action in controls["held_by_model"]:
            print(f"Review held | {action} | {controls['review'][action]}", flush=True)
        return candidate

    async def prepare(self, svc, build):
        if build.change:
            svc.journal.log(svc.run, "change_received", topics=change_summary(build.request),
                            digest=fingerprint(build.request), version=build.version)
        commit = await super().prepare(svc, build)
        if build.change:
            route = svc.journal.get(svc.run, "pantry_stage", build.order_id)
            policy = route["policy"]
            svc.journal.log(svc.run, "change_verified", version=build.version,
                            approval_limit=policy["approval_limit"],
                            inclusive=policy["approve_at_limit"])
        return commit

    @staticmethod
    def change(prior, build):
        return update(prior, build)

    @staticmethod
    def desk(svc, pin=None):
        from .binding import snapshot
        route = (snapshot(svc.journal, svc.run, pin) if pin else
                 svc.journal.get(svc.run, "pantry_route", "active"))
        if (not route or not route["candidate"].get("controls")
                or not route["candidate"]["controls"].get("verified")
                or fingerprint(route["candidate"]) != route["candidate_hash"]):
            raise Fault("invalid_field_route")
        return FieldDesk(PantryServices(svc), Policy.model_validate(route["policy"]),
                         asyncio.Lock(), route["candidate"]["controls"], pin=pin)
