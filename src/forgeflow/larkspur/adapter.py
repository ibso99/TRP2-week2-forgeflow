"""Bind Pantry products to Factory v1 and order all effects through one run lock."""

import asyncio
from dataclasses import replace

from ..sim.gateway import Fault
from ..sim.journal import key
from .compiler import Candidate, interpret, statement
from .contract import local_time, verify_catalog, work_id
from .desk import Desk, identifier
from .discovery import discover
from .generate import save_product, verify_product
from .mold import fingerprint
from .rules import Policy
from .services import PantryServices

EVENTS = {"approval.decided": "approval_id", "refund.settled": "refund_id"}


def amend(previous: Candidate, request: str, order: str, version: str) -> Candidate:
    """A change must be understood in full. Unmentioned fields keep their sources."""
    lines = [line.strip() for line in request.splitlines() if line.strip()]
    if not lines or len(lines) > 8:
        raise Fault("invalid_change")
    values, sources, touched = previous.values.copy(), previous.sources.copy(), set()
    for number, line in enumerate(lines, 1):
        change = statement(line)
        if not change:
            raise Fault("unsupported_change")
        topic, updates = change
        if touched.intersection(updates):
            raise Fault("repeated_change_field")
        touched.update(updates)
        for name, value in updates.items():
            values[name] = value
            sources[name] = [dict(source=f"change-{number}", topic=topic, sha256=fingerprint(line))]
    if values == previous.values:
        raise Fault("unchanged_policy")
    digest = fingerprint([previous.draft, order, version, request])
    return replace(previous, version=version, draft=digest, order=fingerprint(order),
                   values=values, sources=sources)


def event_record(kind, data):
    if kind not in EVENTS or not isinstance(data, dict):
        raise Fault("invalid_pantry_event")
    field = EVENTS[kind]
    ref = identifier(data.get(field))
    amount = data.get("amount")
    if type(amount) is not int or amount <= 0:
        raise Fault("invalid_event_amount")
    if kind == "approval.decided":
        subject = data.get("subject")
        if (not isinstance(subject, str) or not 1 <= len(subject) <= 200
                or data.get("decision") not in ("approved", "rejected")):
            raise Fault("invalid_approval")
        record = dict(approval_id=ref, amount=amount, subject=subject,
                      by=identifier(data.get("by")), decision=data["decision"])
    else:
        if data.get("status") != "settled":
            raise Fault("invalid_settlement")
        record = dict(refund_id=ref, order_id=identifier(data.get("order_id")),
                      amount=amount, status="settled")
    return key(kind, ref, fingerprint(record)), {"kind": kind, "data": record}


async def drain(desk):
    """Persist early events until their reference exists. Approval precedes settlement."""
    db, run = desk.db, desk.run
    pending = db.get(run, "pantry_inbox", "pending", {})
    for stamp, event in sorted(pending.copy().items(), key=lambda pair: pair[1]["kind"]):
        kind, data = event["kind"], event["data"]
        field = EVENTS[kind]
        if not db.get(run, field, data[field]):
            continue
        try:
            result = await desk.event(kind, data)
        except Fault as exc:
            if str(exc) not in ("event_mismatch", "contradictory_event"):
                raise
            result = "quarantined"
        if result == "deferred":
            continue
        del pending[stamp]
        with db.transaction():
            db.put(run, "pantry_inbox", "pending", pending)
            db.put(run, "pantry_event", stamp, result)
            db.log(run, "webhook", event=kind, state=result)


async def accept_event(desk, kind, data):
    stamp, record = event_record(kind, data)
    db, run = desk.db, desk.run
    saved = db.get(run, "pantry_event", stamp)
    if saved:
        return saved
    pending = db.get(run, "pantry_inbox", "pending", {})
    if len(pending) >= 128 and stamp not in pending:
        raise Fault("event_queue_full")
    pending[stamp] = record
    db.put(run, "pantry_inbox", "pending", pending)
    await drain(desk)
    return db.get(run, "pantry_event", stamp, "deferred")


class Pantry:
    external = False
    live = True  # Participate in Factory delivery routing, including scheduled jobs.

    def validate(self, build):
        if not build.change and "larkspur" not in build.client.casefold():
            raise Fault("larkspur_only")
        if not build.local and not self.external:
            raise Fault("pantry_external_release_pending")
        local_time(build.now)

    async def initial(self, svc, build):
        await discover(svc, build.order_id, build.request, build.version, synthetic=build.local)
        return interpret(svc.journal.get(svc.run, "larkspur_mold", build.order_id),
                         svc.run, build.order_id)

    def change(self, prior, build):
        return amend(prior, build.request, build.order_id, build.version)

    async def prepare(self, svc, build):
        self.validate(build)
        db, run = svc.journal, svc.run
        if svc.role != "factory":
            raise Fault("factory_token_required")
        verify_catalog(svc)
        parent = None
        if build.change:
            active = db.get(run, "pantry_route", "active")
            if not active:
                raise Fault("no_active_product")
            prior = Candidate(**active["candidate"])
            candidate = self.change(prior, build)
            parent = active["commit"]
        else:
            candidate = await self.initial(svc, build)
        if (candidate.synthetic != build.local or candidate.scope != fingerprint(run)
                or candidate.order != fingerprint(build.order_id)
                or candidate.version != build.version
                or (not build.local and not candidate.report()["allow_release"])):
            raise Fault("external_review_required")
        policy = candidate.policy()
        if (db.root / "STOP").exists():
            raise Fault("stopped")
        product = await asyncio.to_thread(save_product, db.root, candidate, parent, stage=build.change)
        await asyncio.to_thread(verify_product, product, candidate)
        db.put(run, "pantry_stage", build.order_id, {
            "policy_hash": fingerprint(policy.model_dump()), "policy": policy.model_dump(),
            "candidate_hash": fingerprint(vars(candidate)),
            "candidate": vars(candidate), "commit": product.commit, "parent": parent,
        })
        db.log(run, "verification", version=build.version, commit=product.commit,
               outside=len(candidate.outstanding), synthetic=build.local, checks=["schema", "git", "policy"])
        return product.commit

    def activate(self, db, release):
        staged = db.get(release.run, "pantry_stage", release.order)
        active = db.get(release.run, "pantry_route", "active", {})
        if (not staged or staged["commit"] != release.commit
                or staged["candidate"]["version"] != release.version
                or staged["candidate_hash"] != fingerprint(staged["candidate"])
                or staged["candidate"]["scope"] != fingerprint(release.run)
                or staged["candidate"]["order"] != fingerprint(release.order)
                or Candidate(**staged["candidate"]).policy().model_dump() != staged["policy"]
                or staged["parent"] != active.get("commit")
                or staged["policy_hash"] != fingerprint(staged["policy"])):
            raise Fault("invalid_staged_release")
        db.put(release.run, "pantry_route", "active", staged)

    def identity(self, args):
        if args["kind"] in EVENTS:
            return None
        return work_id(args["kind"], args["payload"])

    def validate_delivery(self, db, run, rid, args):
        kind, payload = args["kind"], args["payload"]
        local_time(args["virtual_now"])
        work = self.identity(args)
        if kind == "ticket.created":
            identifier(payload.get("ticket_id"))
            identifier(payload.get("order_id"))
        elif kind in EVENTS:
            event_record(kind, payload)
        digest = fingerprint([kind, payload])
        ids = [rid] + ([key(run, work)] if work else [])
        with db.transaction():
            for item in ids:
                if db.get(run, "pantry_request", item, digest) != digest:
                    raise Fault("conflicting_delivery")
                db.put(run, "pantry_request", item, digest)

    @staticmethod
    def desk(svc, pin=None):
        from .binding import snapshot
        route = (snapshot(svc.journal, svc.run, pin) if pin else
                 svc.journal.get(svc.run, "pantry_route", "active"))
        if not route or not route["candidate"]["synthetic"]:
            raise Fault("no_verified_route")
        policy = Policy.model_validate(route["policy"])
        # The Factory serializes callbacks and deliveries. Desk gets a separate local lock.
        return Desk(PantryServices(svc), policy, asyncio.Lock(), pin=pin)

    async def handle(self, svc, args, lock, *, pin=None):
        async with lock:
            desk = self.desk(svc, pin=pin) if pin else self.desk(svc)
            kind, payload = args["kind"], args["payload"]
            if kind in EVENTS:
                state = await accept_event(desk, kind, payload)
            else:
                state = await desk.handle(kind, payload, args["virtual_now"])
                await drain(desk)
                if kind == "ticket.created":
                    state = desk.db.get(desk.run, "box_case", work_id(kind, payload))["stage"]
        if state == "quarantined":
            return "rejected", "Unmatched event"
        status = "deferred" if state in ("held", "waiting", "office_wait", "settling", "deferred") else "handled"
        return status, state

    async def webhook(self, svc, event, data):
        # Harness.dispatch already owns the run lock for this path.
        await accept_event(self.desk(svc), event, data)
