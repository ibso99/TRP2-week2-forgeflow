"""Factory contract implementation for the outbound Relay process."""

import asyncio
import json
import os
import re
from contextlib import asynccontextmanager
from contextvars import ContextVar
from dataclasses import replace
from time import monotonic

from .. import __version__
from .gateway import Fault, Services, connection
from .handshake import setup_error
from .journal import Journal, key, trace
from .products import PRODUCTS, Build
from .publish import Release, publish, transient
from .recovery import BUILD_SECONDS, restore
from .retry import Traffic, backoff
from .stages import measured
from .world_access import validate_world_url, world_access, world_shape


# Only the Relay sets this barrier. HTTP and direct clients keep their existing flow.
reply_barrier: ContextVar[asyncio.Event | None] = ContextVar("reply_barrier", default=None)


class CatalogOffline(Fault):
    """Transient failure before the session returned its tool list."""


class Harness:
    def __init__(self, journal: Journal, mode: str, commit="", repo="",
                 local_origin=None, *, router=None, field=False):
        if mode not in PRODUCTS:
            raise ValueError("Unknown mode")
        if mode == "larkspur" and local_origin and not re.fullmatch(
                r"http://127\.0\.0\.1:[0-9]{1,5}", local_origin):
            raise ValueError("Pantry rehearsal requires a loopback server")
        self.db, self.mode, self.commit, self.repo = journal, mode, commit, repo
        self.adapter = PRODUCTS[mode]()
        if field:
            if mode != "larkspur":
                raise ValueError("Field mode requires Larkspur")
            from ..larkspur.field import FieldPantry
            self.adapter = FieldPantry()
        self.router = router
        self.bot = None
        self.pending_release = None
        self.local_origin = local_origin  # Injected by loopback tests only.
        self.scope = "factory-" + mode + ("-field" if field else "")
        self.jobs = set()
        self.checkpoints = None
        self.traffic = {}
        self.followup = None
        self.queue = None
        if field:
            from ..larkspur.queue import TicketQueue
            self.queue = TicketQueue(self)
        # New tickets and releases stay ordered. Callbacks need only the write lock.
        self.intake_lock = asyncio.Lock()
        self.lock = asyncio.Lock()
        self.run = self.product = self.world = None
        self.version = "1.0.0"

    def gate(self, run):
        if run not in self.traffic:
            gate = Traffic(lambda reason: self.retire(run, reason))
            gate.reason = self.db.get(run, "lifecycle", "stop")
            self.traffic[run] = gate
        return self.traffic[run]

    def retire(self, run, reason):
        self.db.put(run, "lifecycle", "stop", reason)
        self.db.log(run, "run_stopped", code=reason)
        if self.checkpoints:
            self.checkpoints.forget(run)
        if run == self.run:
            self.world = None
            if self.queue:
                self.queue.stop()
            if self.followup and self.followup is not asyncio.current_task():
                self.followup.cancel()
        if self.pending_release and self.pending_release[0].run == run:
            self.pending_release = None
        print(f"World calls stopped | {reason}", flush=True)

    @asynccontextmanager
    async def services(self, world, run, role):
        observed = self.mode == "larkspur" or (self.mode == "practice" and role == "factory")
        phase = "initialize"
        start = monotonic()
        gate = self.gate(run)
        gate.check()
        try:
            async with connection(world["mcp_url"], world[role + "_token"], traffic=gate) as session:
                phase = "tools_list"
                svc = await Services(session, self.db, run, role, traffic=gate).discover()
                phase = None  # Never classify a business call as a handshake failure.
                svc.router = self.router
                yield svc
        except Exception as exc:
            gate.observe(exc)
            if not observed or phase is None:
                raise
            failure = setup_error(exc)
            self.db.log(run, "world_setup", role=role, stage=phase, code=failure.label,
                        exception=short_error(exc),
                        rpc_code=failure.number, retryable=failure.retryable,
                        elapsed_ms=round((monotonic() - start) * 1000))
            print(f"World setup | {phase} | {failure.label} | code {failure.number}", flush=True)
            gate.check()
            if failure.retryable:
                if phase == "tools_list":
                    raise CatalogOffline("unavailable") from None
                raise Fault("unavailable") from None
            raise

    def status(self, run, oid, state, note, version=None):
        data = {"state": state, "stage": state, "note": note}
        if version:
            data["release"] = version
        self.db.put(self.scope, "orders", key(run, oid), data)
        self.db.put(self.scope, "last_order_run", oid, run)

    async def submit(self, args: dict, *, relay_run=None):
        oid, run = args["order_id"], args["run_id"]
        if args["kind"] not in {"new_product", "change"}:
            return {"accepted": False, "message": "Unsupported order kind"}
        change = args["kind"] == "change"
        world = args.get("world") or (self.world if change and run == self.run else None) or {}
        if self.mode == "check":
            try:
                validate_world_url(world.get("mcp_url") if isinstance(world, dict) else None)
            except Fault:
                pass  # The synthetic contract checker supplies a dummy URL.
            else:
                return {"accepted": False, "message": "Real runs require practice or halden mode"}
        else:
            shape = world_shape(args.get("world"), run, relay_run)
            self.db.log(run, "world_shape", **shape)
            print("World shape", json.dumps(shape), flush=True)
            try:
                world, route = world_access(world, run, local_origin=self.local_origin,
                                            relay_run=relay_run)
            except Fault as exc:
                code = short_error(exc)
                self.db.log(run, "order_rejected", code=code)
                print(f"submit_order rejected ({code}). No world calls made.", flush=True)
                return {"accepted": False, "message": code}
            if self.gate(run).reason:
                return {"accepted": False, "message": "Run no longer active"}
            self.db.log(run, "order_validated", route=route)
        receipt_id = key(run, oid)
        if self.mode == "larkspur":
            if not self.local_origin:
                if not self.adapter.external or not self.router:
                    return {"accepted": False, "message": "Pantry requires explicit field mode"}
                if relay_run != run:
                    return {"accepted": False, "message": "Missing matching Relay run"}
            pid = args.get("product_id") or (self.product if change else None) or oid
            intent = key(pid, args["kind"], args.get("client_name", ""), args.get("request_text", ""))
            if self.db.get(self.scope, "order_intent", receipt_id, intent) != intent:
                return {"accepted": False, "message": "Conflicting order replay"}
        existing = self.db.get(self.scope, "receipt", receipt_id)
        if existing:
            if (self.mode != "check" and not self.world
                    and self.db.get(self.scope, "orders", receipt_id, {}).get("state") == "live"
                    and self.db.get(self.scope, "run", run) == existing["product_id"]):
                self.run, self.product, self.world = run, existing["product_id"], world
                self.version = self.db.get(run, "version", "current", "1.0.0")
            return existing
        pid = args.get("product_id") or (self.product if change else None) or oid
        if self.mode != "check":
            if self.jobs:
                return {"accepted": False, "message": "Build in progress"}
            if change and (self.run != run or self.product != pid):
                return {"accepted": False, "message": "Unknown run or product"}
        version = "1.1.0" if change else "1.0.0"
        if self.mode == "larkspur" and change:
            version = f"1.{int(self.version.split('.')[1]) + 1}.0"
        build = Build(args.get("client_name") or "", args.get("request_text") or "",
                      args.get("virtual_now", ""), version, change, oid, bool(self.local_origin))
        if self.mode != "check":
            try:
                self.adapter.validate(build)
            except Fault as exc:
                return {"accepted": False, "message": short_error(exc)}
        receipt = {"accepted": True, "product_id": pid, "message": "Order accepted"}
        with self.db.transaction():
            if self.mode == "larkspur":
                self.db.put(self.scope, "order_intent", receipt_id, intent)
                if self.checkpoints:
                    self.checkpoints.save(run, pid, world, build, self.commit)
            self.db.put(self.scope, "receipt", receipt_id, receipt)
            if self.mode != "check":
                self.status(run, oid, "queued", "Starting discovery")
        if self.mode == "check":
            self.status(run, oid, "live", "Synthetic check. No world calls.", version)
            self.run, self.product, self.version = run, pid, version
        else:
            self.pending_release = None
            self.schedule(oid, run, pid, world, build)
        return receipt

    def schedule(self, oid, run, pid, world, build, seconds=BUILD_SECONDS):
        task = asyncio.create_task(self.prepare(oid, run, pid, world, build, seconds=seconds))
        self.jobs.add(task)
        task.add_done_callback(self.jobs.discard)

    async def prepare(self, oid, run, pid, world, build, *, seconds=BUILD_SECONDS):
        release = Release(run, oid, pid, build.version, self.commit, build.change, self.repo)

        def connect():
            return self.services(world, run, "factory")

        try:
            self.status(run, oid, "discovering", "Checking world services")
            deadline = asyncio.get_running_loop().time() + seconds
            pantry = self.mode == "larkspur" and self.adapter.external
            recovery = pantry or self.mode == "practice"
            if barrier := reply_barrier.get():
                await barrier.wait()
            for attempt in range(4 if recovery else 1):
                prepared = None
                try:
                    async with asyncio.timeout_at(deadline), connect() as svc:
                        if pantry:
                            svc.pantry_build = True
                        with measured(self.db, run, pid, "prepare", self.commit,
                                      order=oid, version=build.version, attempt=attempt + 1) as record:
                            prepared = await self.adapter.prepare(svc, build)
                            record["commit"] = prepared if isinstance(prepared, str) else self.commit
                except Exception as exc:
                    if not recovery or not transient(exc):
                        raise
                    if prepared is not None:
                        # A failure closing the discovery session cannot erase a staged build.
                        self.db.log(run, "discovery_warning", code="cleanup_after_staging")
                        break
                    # Extra retries are safe only before the first business call.
                    startup_only = isinstance(exc, CatalogOffline)
                    if self.mode == "practice" and not startup_only:
                        raise
                    if (attempt >= (3 if startup_only else 1)
                            or deadline - asyncio.get_running_loop().time() < 12 + 2**(attempt+1)):
                        raise
                    self.db.log(run, "discovery_warning", code="reconnect_before_release")
                    print(f"Reconnecting Factory | retry {attempt+1} | preserving progress", flush=True)
                    await asyncio.sleep(backoff(attempt + 1))
                    continue
                break
            if self.mode == "larkspur":
                if not isinstance(prepared, str) or not re.fullmatch(r"[0-9a-f]{40,64}", prepared):
                    raise Fault("missing_product_revision")
                release = replace(release, commit=prepared, repo="")
            self.gate(run).check()
            release = await self.check_candidate(release, build, deadline)
            self.gate(run).check()
            self.status(run, oid, "deploying", "Reporting verified release")
            async with self.intake_lock, self.lock:
                try:
                    with measured(self.db, run, pid, "publish", release.commit,
                                  order=oid, version=build.version):
                        await publish(release, connect, self.db)
                except Fault as exc:
                    if str(exc) != "release_unconfirmed":
                        raise
                    self.db.log(run, "release_unconfirmed", order=oid, version=build.version)
                    self.status(run, oid, "deploying", "Release acknowledgement missing")
                    if not build.change:
                        # Only matching Relay traffic can prove that acceptance started.
                        self.pending_release = (release, world, build.now)
                    else:
                        # Traffic also flows before a change. It cannot confirm its version.
                        self.status(run, oid, "failed", "Change unconfirmed. Previous route retained.")
                    print("Release unconfirmed. Check the run record.", flush=True)
                    return
                self.gate(run).check()
                self.activate(release, world, build.now, "receipt")
        except Exception as exc:
            code = short_error(exc)
            self.db.log(run, "build_failed", order=oid, code=code)
            self.status(run, oid, "failed", code)
            print(f"Build failed ({code}). Check local evidence.", flush=True)

    async def check_candidate(self, release, build, deadline):
        if self.mode != "halden" and not (self.mode == "larkspur" and self.adapter.external):
            return release
        from .payment_checks import check_payments
        from .product_repo import release_source
        from .release_gate import examine

        run, oid = release.run, release.order
        with measured(self.db, run, release.product, "gate", release.commit,
                      order=oid, version=build.version):
            checks = examine(self.mode, self.db, run, build)
            async with asyncio.timeout_at(deadline):
                checks.extend(await check_payments(self.mode, self.db, run, build))
            self.db.log(run, "gate_passed", order=oid, checks=checks,
                        version=build.version, commit=release.commit)
        if self.bot is None:
            return release
        with measured(self.db, run, release.product, "archive", release.commit,
                      order=oid, version=build.version) as receipt:
            source = release_source(self.mode, self.db, run, build)
            async with asyncio.timeout_at(deadline):
                remote = await self.bot.archive(self.mode, run, oid, build.version, release.commit, source)
            receipt.update(remote)
            self.db.put(run, "product_archive", oid, remote)
            self.db.log(run, "product_archive", order=oid, version=build.version,
                        bot=self.bot.login, **remote)
            return replace(release, commit=remote["commit"], repo=remote["repository"])

    def activate(self, release, world, now, proof):
        run, pid, version = release.run, release.product, release.version
        with self.db.transaction():
            if release.change:
                self.db.put(run, "policy", "effective", now)
            self.db.put(self.scope, "run", run, pid)
            if self.mode == "larkspur":
                remote = self.db.get(run, "product_archive", release.order)
                if remote and remote["commit"] != release.commit:
                    raise Fault("archive_revision_mismatch")
                local = replace(release, commit=remote["source_commit"]) if remote else release
                self.adapter.activate(self.db, local)
            self.db.put(run, "version", "current", version)
            self.db.put(run, "release_commit", version, release.commit)
            self.db.log(run, "release", product=pid, order=release.order, version=version,
                        commit=release.commit, virtual_now=now, mode=self.mode,
                        operation=release.operation, proof=proof)
            self.status(run, release.order, "live", "Relay handler active", version)
        self.run, self.product, self.world, self.version = run, pid, world, version
        self.pending_release = None
        print(f"Release {version} confirmed by {proof}.", flush=True)

    def confirm_from_delivery(self, item, args):
        if self.pending_release is None:
            return
        release, world, now = self.pending_release
        if (item.get("run_id") != release.run or args.get("run_id", release.run) != release.run
                or args.get("product_id") != release.product or not args.get("request_id")
                or not args.get("kind") or not isinstance(args.get("payload"), dict)):
            raise Fault("unknown_delivery_run")
        self.activate(release, world, now, "matching_delivery")

    def validate_delivery_run(self, message: dict) -> None:
        # The synthetic checker can use a separate transport ID and has no live world.
        if self.mode == "check" or not self.run:
            return
        if message.get("run_id", self.run) != self.run:
            raise Fault("unknown_delivery_run")

    async def deliver(self, args):
        payload = args.get("payload") or {}
        ticket = payload.get("ticket_id") if args.get("kind") == "ticket.created" else None
        with trace(request_id=args["request_id"], ticket=ticket):
            try:
                return await self._deliver(args)
            except Exception as exc:
                if self.run:
                    rid = key(self.run, args["product_id"], args["request_id"])
                    pin = self.db.get(self.run, "delivery_pin", rid, {})
                    self.db.log(self.run, "delivery_failure", code=short_error(exc),
                                version=pin.get("version", ""))
                raise

    async def resume_close(self, args):
        """Finish an interrupted help desk write without issuing another refund."""
        if self.mode == "larkspur" or not self.adapter.live or args["kind"] != "ticket.created":
            return
        async with self.lock:
            await self.adapter.resume(self.db, self.run, args["payload"]["ticket_id"],
                                      lambda: self.services(self.world, self.run, "app"))

    def delivery_pin(self, run, rid, args, *, queued):
        """Bind the first accepted attempt before opening a service connection."""
        if not self.world or args["product_id"] != self.product:
            return None
        self.validate_delivery_run(args)
        work = self.adapter.identity(args)
        if self.mode == "larkspur":
            from ..larkspur.binding import bind
            if not queued:
                self.adapter.validate_delivery(self.db, run, rid, args)
            elif (self.db.get(run, "queue_digest", rid) != key(args)
                  or not args.get("pin") or args["pin"] != self.db.get(run, "delivery_pin", rid)):
                raise Fault("changed_queued_request")
            with self.db.transaction():
                return bind(self.db, run, rid, work, self.version)
        with self.db.transaction():
            pin = self.db.get(run, "delivery_pin", rid)
            if work:
                pin = pin or self.db.get(run, "work_pin", work)
            if not pin:
                prior = self.db.get(run, "first_delivery", work, {}) if work else {}
                version = prior.get("served_by_version", self.version)
                pin = dict(version=version, commit=self.db.get(run, "release_commit", version, self.commit),
                           effective=self.db.get(run, "policy", "effective"))
            self.db.put(run, "delivery_pin", rid, pin)
            if work:
                self.db.put(run, "work_pin", work, pin)
        return pin

    async def _deliver(self, args, *, service=None):
        if not self.run or self.mode not in {"halden", "larkspur"}:
            return await self._execute(args, service=service)
        run = self.run
        rid = key(run, args["product_id"], args["request_id"])
        pin = self.delivery_pin(run, rid, args, queued=service is not None)
        version = pin["version"] if pin else self.version
        commit = pin["commit"] if pin else self.commit
        with measured(self.db, run, self.product, "serve", commit,
                      request_id=args["request_id"]) as record:
            record.update(version=version)
            result = await self._execute(args, service=service, pin=pin)
            version = result.get("served_by_version")
            record.update(version=version, status=result.get("status"),
                          commit=self.db.get(run, "release_commit", version, commit))
            return result

    async def _execute(self, args, *, service=None, pin=None):
        request, pid = args["request_id"], args["product_id"]
        self.validate_delivery_run(args)
        scope = self.scope if self.mode == "check" else (self.run or self.scope)
        rid = key(scope, pid, request)
        if self.mode != "check" and (not self.world or pid != self.product):
            return {"request_id": request, "status": "rejected", "summary": "Unknown product"}
        cached = self.db.get(self.scope, "deliveries", rid)
        if cached:
            await self.resume_close(args)
            return cached
        start = monotonic()
        version = pin["version"] if pin else self.version
        options = {"pin": pin} if pin else {}
        work = self.adapter.identity(args) if self.adapter.live else None
        if work:
            previous = self.db.get(self.run, "first_delivery", work)
            if previous:
                await self.resume_close(args)
                result = dict(previous, request_id=request)
                self.db.put(self.scope, "deliveries", rid, result)
                self.db.log(self.run, "redelivery", work=work, **result, virtual_now=args["virtual_now"],
                            elapsed_ms=round(1000 * (monotonic() - start)))
                return result
        if not self.adapter.live:
            state, summary = "handled", "Diagnostic receipt only"
        elif service is not None:
            state, summary = await self.adapter.handle(service, args, self.lock, **options)
        else:
            async with self.services(self.world, self.run, "app") as svc:
                state, summary = await self.adapter.handle(svc, args, self.lock, **options)
        result = {"request_id": request, "status": state,
                  "served_by_version": version, "summary": summary.strip()[:2000]}
        with self.db.transaction():
            self.db.put(self.scope, "deliveries", rid, result)
            if work:
                self.db.put(self.run, "first_delivery", work, result)
            self.db.log(self.run or self.scope, "delivery", **result, product=pid,
                        virtual_now=args["virtual_now"],
                        elapsed_ms=round(1000 * (monotonic() - start)))
        return result

    def follow_up(self):
        if (self.mode != "larkspur" or not self.adapter.external or not self.world
                or (self.followup and not self.followup.done())):
            return
        from ..larkspur.followup import due, follow_up
        if next(due(self.db, self.run), None) is not None:
            self.followup = asyncio.create_task(follow_up(self, self.run))

    async def dispatch(self, item):
        try:
            return await self._dispatch(item)
        finally:
            if item.get("run_id") == self.run and self.run:
                self.follow_up()

    async def _dispatch(self, item):
        kind = item.get("kind", "call")
        if kind == "health":
            return self.describe()
        if kind == "probe":
            return {"ok": True, "status": "ok", "version": self.version}
        body = (item.get("payload") or item.get("body") or item.get("call")
                or item.get("params") or {})
        if isinstance(body, str):
            body = json.loads(body)
        if kind == "webhook":
            if self.mode == "check":
                return {"received": True}
            envelope = (item.get("webhook") or body or item.get("args")
                        or item.get("event") or item)
            if isinstance(envelope, str):
                envelope = json.loads(envelope)
            run = item.get("run_id", self.run)
            if envelope.get("run_id", run) != run:
                raise Fault("unknown_webhook_run")
            if "body" in envelope:
                envelope = envelope["body"]
                if isinstance(envelope, str):
                    envelope = json.loads(envelope)
            if envelope.get("run_id", run) != run:
                raise Fault("unknown_webhook_run")
            if (envelope.get("type") in {"run.closed", "run.ended"}
                    and isinstance(item.get("run_id"), str) and run):
                self.gate(run).stop("run_closed")
                return {"received": True}
            if self.checkpoints:
                restore(self, item.get("run_id"))
            if (not self.world or not self.adapter.live or run != self.run
                    or (self.mode == "larkspur" and self.adapter.external and not item.get("run_id"))):
                raise Fault("unknown_webhook_run")
            async with self.lock, self.services(self.world, self.run, "app") as svc:
                await self.adapter.webhook(svc, envelope["type"], envelope["data"])
            return {"received": True}
        if kind != "call":
            raise Fault("unknown_kind")
        name = (item.get("tool") or item.get("tool_name") or item.get("name")
                or body.get("tool") or body.get("tool_name") or body.get("name"))
        args = next((source[k] for source in (item, body) for k in ("arguments", "args", "input")
                     if k in source), body)
        if isinstance(args, str):
            args = json.loads(args)
        if name == "describe":
            return self.describe()
        if (self.checkpoints and name in {"submit_order", "order_status", "deliver"}
                and item.get("run_id") and args.get("run_id", item["run_id"]) == item["run_id"]):
            if restore(self, item["run_id"]) and self.queue:
                self.queue.start(item["run_id"])
        if name == "order_status":
            oid = args["order_id"]
            run = self.db.get(self.scope, "last_order_run", oid)
            if self.mode != "check":
                run = args.get("run_id") or item.get("run_id") or run
            return self.db.get(self.scope, "orders", key(run, oid), {"state": "failed"})
        if name == "submit_order":
            return await self.submit(args, relay_run=item.get("run_id"))
        if name == "deliver":
            # A new delivery can arrive immediately after the change receipt.
            queued = self.queue and args.get("kind") == "ticket.created" and self.world
            if self.mode != "check" and self.jobs and not queued:
                await asyncio.gather(*(asyncio.shield(job) for job in tuple(self.jobs)))
            ticket = self.adapter.live and args.get("kind") == "ticket.created"
            if self.queue and ticket and not self.pending_release:
                if not self.run or item.get("run_id") != self.run:
                    raise Fault("unknown_delivery_run")
                self.validate_delivery_run(args)
                self.gate(self.run).check()
                return await self.queue.submit(args)
            guard = self.intake_lock if ticket or self.mode == "larkspur" else self.lock
            async with guard:
                if self.mode == "larkspur" and self.adapter.external:
                    if item.get("run_id") != (self.pending_release[0].run if self.pending_release else self.run):
                        raise Fault("unknown_delivery_run")
                    route = self.db.get(item["run_id"], "pantry_route", "active", {})
                    if self.pending_release:
                        release = self.pending_release[0]
                        route = self.db.get(release.run, "pantry_stage", release.order, route)
                    controls = route.get("candidate", {}).get("controls") or {}
                    previous = controls.get("pantry", {}).get("previous_week", False)
                    args = self.adapter.normalize(args, previous_week=previous)
                if self.mode == "larkspur":
                    self.gate(item.get("run_id") or self.run or self.scope).check()
                self.confirm_from_delivery(item, args)
                self.validate_delivery_run(item)
                return await self.deliver(args)
        raise Fault("unknown_tool")

    def describe(self):
        models = ["groq/openai/gpt-oss-120b"] if os.getenv("FORGEFLOW_USE_GROQ") == "1" else []
        if self.router:
            models = sorted(set(self.router.models.values()))
        result = {"name": "ForgeFlow", "version": __version__, "contract_version": "1",
                  "harnesses": ["forgeflow-relay"], "models": models}
        if self.repo:
            result["repo_url"] = self.repo
        return result


def short_error(exc):
    if isinstance(exc, BaseExceptionGroup):
        return short_error(exc.exceptions[0])
    if isinstance(exc, Fault) and re.fullmatch("[a-zA-Z0-9_]{1,100}", str(exc)):
        return str(exc)
    return type(exc).__name__
