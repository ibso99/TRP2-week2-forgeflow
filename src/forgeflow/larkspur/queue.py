"""Durable Pantry intake. The Relay deadline does not cancel accepted ticket work."""

import asyncio
import json
from time import monotonic

from ..sim.gateway import Fault
from ..sim.journal import key, trace
from ..sim.publish import transient
from ..sim.retry import backoff
from .binding import bind

WAIT_SECONDS = 1.5
MAX_ATTEMPTS = 3
IDLE_SECONDS = 4


class TicketQueue:
    def __init__(self, harness):
        self.h = harness
        self.db = harness.db
        self.task = None
        self.waiting = {}
        self.wake = asyncio.Event()

    def active(self, run):
        return (self.h.run == run and self.h.world and not self.h.gate(run).reason
                and not (self.db.root / "STOP").exists())

    def next_job(self, run):
        row = self.db.db.execute(
            "SELECT id,value FROM state WHERE scope=? AND kind='pantry_queue' ORDER BY rowid LIMIT 1",
            (run,),
        ).fetchone()
        return (row[0], json.loads(row[1])) if row else None

    def start(self, run):
        if self.active(run) and self.next_job(run):
            if self.task is None or self.task.done():
                self.task = asyncio.create_task(self.process(run))
            self.wake.set()

    def stop(self):
        if self.task and self.task is not asyncio.current_task():
            self.task.cancel()
        for future in self.waiting.values():
            if not future.done():
                future.set_result(None)
        self.waiting.clear()

    async def submit(self, args):
        started = monotonic()
        h, run = self.h, self.h.run
        if not self.active(run) or args["product_id"] != h.product:
            raise Fault("unknown_delivery_run")
        rid = key(run, h.product, args["request_id"])
        h.adapter.validate_delivery(self.db, run, rid, args)
        saved = self.db.get(h.scope, "deliveries", rid)
        if saved:
            self.db.log(run, "redelivery", request_id=args["request_id"], status=saved["status"],
                        served_by_version=saved["served_by_version"], virtual_now=args["virtual_now"],
                        elapsed_ms=round((monotonic() - started) * 1000))
            return saved
        # Only identifiers and the simulated clock are required to re-fetch the ticket.
        if self.db.get(run, "ticket_failed", rid):
            raise Fault("delivery_failed")
        job = self.db.get(run, "pantry_queue", rid)
        if job:
            if self.db.get(run, "queue_digest", rid) != key(job) or "pin" not in job:
                raise Fault("changed_queued_request")
        else:
            job = {k: args[k] for k in ("product_id", "request_id", "virtual_now", "kind", "payload")}
            job["payload"] = {k: args["payload"][k] for k in ("ticket_id", "order_id")}
            with self.db.transaction():
                job["pin"] = bind(self.db, run, rid, h.adapter.identity(args), h.version)
                self.db.put(run, "queue_digest", rid, key(job))
                self.db.put(run, "pantry_queue", rid, job)
        version = job["pin"]["version"]
        if rid not in self.waiting:
            self.waiting[rid] = asyncio.get_running_loop().create_future()
        future = self.waiting[rid]
        self.start(run)
        # A real queue should return a durable receipt instead of blocking a Relay call.
        timeout = min(WAIT_SECONDS, 0.25) if len(self.waiting) > 1 else WAIT_SECONDS
        done, _ = await asyncio.wait([future], timeout=timeout)
        if done:
            result = future.result()
            if not result:
                raise Fault("delivery_failed")
            return result
        self.db.log(run, "ticket_enqueued", version=version, request_id=args["request_id"],
                    status="deferred", virtual_now=args["virtual_now"],
                    elapsed_ms=round((monotonic() - started) * 1000))
        return dict(request_id=args["request_id"], status="deferred",
                    served_by_version=version, summary="Queued for ticket processing")

    def finish(self, run, rid, result):
        self.db.db.execute("DELETE FROM state WHERE scope=? AND kind='pantry_queue' AND id=?",
                           (run, rid))
        future = self.waiting.pop(rid, None)
        if future and not future.done():
            future.set_result(result)

    async def process(self, run):
        """Reuse one MCP session for nearby tickets. Reopen on transient failure."""
        h = self.h
        while self.active(run) and (current := self.next_job(run)):
            try:
                async with h.services(h.world, run, "app") as svc:
                    while current and self.active(run):
                        rid, args = current
                        if (self.db.get(run, "queue_digest", rid) != key(args)
                                or not args.get("pin")
                                or args["pin"] != self.db.get(run, "delivery_pin", rid)):
                            raise Fault("changed_queued_request")
                        if h.jobs:
                            await asyncio.gather(*(asyncio.shield(j) for j in tuple(h.jobs)))
                        async with h.intake_lock:
                            if not self.active(run):
                                return
                            with trace(request_id=args["request_id"], ticket=args["payload"]["ticket_id"]):
                                async with asyncio.timeout(45):
                                    result = await h._deliver(args, service=svc)
                        self.finish(run, rid, result)
                        h.follow_up()
                        await asyncio.sleep(0)  # Give the Relay a turn even on cached replays.
                        current = self.next_job(run)
                        if not current and not h.local_origin:
                            self.wake.clear()
                            try:
                                await asyncio.wait_for(self.wake.wait(), IDLE_SECONDS)
                            except TimeoutError:
                                break
                            current = self.next_job(run)
            except Exception as exc:
                if not self.active(run):
                    return
                if not current:
                    continue
                from ..sim.factory import short_error
                rid, args = current
                attempt = self.db.get(run, "ticket_attempts", rid, 0) + 1
                self.db.put(run, "ticket_attempts", rid, attempt)
                retry = transient(exc) and attempt < MAX_ATTEMPTS
                code = short_error(exc)
                self.db.log(run, "ticket_retry" if retry else "delivery_failure",
                            code=code, attempt=attempt, request_id=args["request_id"],
                            version=self.db.get(run, "delivery_pin", rid, {}).get("version", ""))
                if retry:
                    await asyncio.sleep(max(h.gate(run).remaining, backoff(attempt)))
                else:
                    self.db.put(run, "ticket_failed", rid, {"code": code, "job": args})
                    self.finish(run, rid, None)
                    print(f"Ticket processing failed ({code}). Check local evidence.", flush=True)
