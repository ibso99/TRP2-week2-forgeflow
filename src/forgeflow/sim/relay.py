"""Run outbound Factory v1 Relay. Never registers an endpoint or starts a run."""

import argparse
import asyncio
import fcntl
import json
import logging
import os
import re
import subprocess
import time
from datetime import UTC, datetime
from getpass import getpass
from pathlib import Path
from urllib.parse import urlsplit

from .factory import Harness, reply_barrier, short_error
from .gateway import RELAY_URL, Fault, connection, unpack
from .intent import probe
from .journal import Journal, key
from .openrouter import OpenRouter
from .recovery import Checkpoints, restore
from .retry import Traffic, backoff


async def rpc(session, tool, **args):
    return unpack(await session.call_tool(tool, args))


def remaining(item):
    tool = item.get("tool") or item.get("tool_name") or item.get("name")
    seconds = {"describe": 5, "order_status": 5, "submit_order": 10}.get(tool, 60)
    now = time.time() * 1000
    if item.get("deadline_wall_ms") is not None:
        return (float(item["deadline_wall_ms"]) - now) / 1000
    until = item.get("deadline_ms")
    if until is not None and float(until) >= 1e12:
        return (float(until) - now) / 1000
    if until is None:
        until = item.get("timeout_ms")
    millis = seconds * 1000 if until is None else float(until)
    sent = item.get("sent_wall_ms")
    return ((now if sent is None else float(sent)) + millis - now) / 1000


class Worker:
    def __init__(self, harness: Harness, identity: str):
        self.harness = harness
        self.scope = key("relay", identity, harness.mode)
        self.pending = {}
        self.tasks = set()
        self.traffic = Traffic()
        self.failures = 0

    async def respond(self, session, item):
        mid = item["message_id"]
        db = self.harness.db
        cache_id = key(item.get("run_id") or "", mid)
        if cache_id in self.pending:
            return
        self.pending[cache_id] = True
        tool = item.get("tool", "")
        order = tool == "submit_order" and self.harness.mode == "larkspur"
        started = time.monotonic()
        barrier = asyncio.Event() if order else None
        token = reply_barrier.set(barrier)
        ack_ms = None
        attempt_status = "unconfirmed"
        try:
            async with asyncio.timeout(max(0.1, min(8, remaining(item))) if order else 30):
                ack = await rpc(session, "endpoint_inbox_ack", message_id=mid)
            ack_ms = round((time.monotonic() - started) * 1000)
            answer = db.get(self.scope, "reply", cache_id)
            if (answer and ack.get("acked") and remaining(item) > 0
                    and item.get("tool") == "submit_order" and answer.get("output", {}).get("accepted")):
                if restore(self.harness, item.get("run_id")) and self.harness.queue:
                    self.harness.queue.start(item["run_id"])
            if not ack.get("acked") and not answer:
                return
            if not answer:
                try:
                    seconds = remaining(item) - 0.15
                    if seconds <= 0:
                        raise Fault("deadline_elapsed")
                    async with asyncio.timeout(seconds):
                        output = await self.harness.dispatch(item)
                    if len(json.dumps(output).encode()) > 65536:
                        raise Fault("reply_too_large")
                    answer = {"output": output}
                    db.put(self.scope, "reply", cache_id, answer)
                except Exception as exc:
                    answer = {"error": {"code": short_error(exc)}}
                    print("Request error:", short_error(exc), "Fields:", sorted(item), flush=True)
            # Hold off World traffic while the fast order receipt is in flight.
            async with asyncio.timeout(max(0.1, min(10, remaining(item))) if order else 30):
                response = await rpc(session, "endpoint_reply", message_id=mid, **answer)
            status = response.get("status", "unknown")
            category = item.get("kind", "call")
            db.log(self.scope, "relay", message_id=mid, category=category,
                   fields=sorted(item), reply=status, error=answer.get("error", {}).get("code"))
            attempt_status = status if status in ("accepted", "expired") else "unknown"
            result = answer.get("output", {})
            if tool == "submit_order" and "accepted" in result:
                decision = "accepted" if result["accepted"] else "declined"
                print(f"submit_order {decision} by ForgeFlow | Relay reply {status}", flush=True)
            else:
                print(f"{category} {tool} → {status}", flush=True)
        finally:
            if barrier:
                barrier.set()
            reply_barrier.reset(token)
            self.pending.pop(cache_id, None)
            if order and isinstance(item.get("run_id"), str):
                db.log(item["run_id"], "order_ack", ack_ms=ack_ms,
                       elapsed_ms=round((time.monotonic() - started) * 1000),
                       result=attempt_status)

    async def poll(self, session, *, once=False):
        async def handle(item):
            try:
                await self.respond(session, item)
            except Exception as exc:
                self.traffic.observe(exc)
                print("Relay reply failed:", short_error(exc), flush=True)

        pantry = self.harness.mode == "larkspur"
        while True:
            if (self.harness.db.root / "STOP").exists():
                return
            await self.traffic.ready()
            async with asyncio.timeout(15 if pantry else 35):
                item = (await rpc(session, "endpoint_inbox_next", wait_s=6 if pantry else 20)).get("item")
            self.failures = 0
            if item:
                if once:
                    await self.respond(session, item)
                    return
                task = asyncio.create_task(handle(item))
                self.tasks.add(task)
                task.add_done_callback(self.tasks.discard)
            elif once:
                return
            await asyncio.sleep(0.11)

    async def listen(self, token: str, *, resume_run=None):
        while True:
            if (self.harness.db.root / "STOP").exists():
                return
            try:
                async with connection(RELAY_URL, token, traffic=self.traffic) as session:
                    async with asyncio.timeout(30):
                        names = {t.name for t in (await session.list_tools()).tools}
                    expected = {"endpoint_inbox_next", "endpoint_inbox_ack", "endpoint_reply"}
                    if not expected <= names:
                        raise SystemExit("The connected server lacks the expected Relay tools.")
                    print("Connected to Sim Hours. Listening in", self.harness.mode, "mode.", flush=True)
                    if resume_run:
                        run, resume_run = resume_run, None
                        try:
                            if not restore(self.harness, run):
                                raise Fault("no_resumable_order")
                            self.harness.follow_up()
                            if self.harness.queue:
                                self.harness.queue.start(run)
                        except Fault as exc:
                            raise SystemExit(f"Cannot resume ({short_error(exc)}).") from None
                    await self.poll(session)
                    return
            except Exception as exc:
                self.traffic.observe(exc)
                if self.traffic.reason:
                    raise Fault("relay_access_ended") from None
                delay = max(self.traffic.remaining, backoff(self.failures))
                self.failures += 1
                cause = exc
                while isinstance(cause, BaseExceptionGroup):
                    cause = cause.exceptions[0]
                status = getattr(getattr(cause, "response", None), "status_code", None)
                label = short_error(exc) + (f" HTTP {status}" if type(status) is int else "")
                print(f"Relay disconnected ({label}). "
                      f"Retrying in {delay:.1f}s.", flush=True)
                await asyncio.sleep(delay)


def revision():
    value = os.getenv("FORGEFLOW_COMMIT")
    if not value:
        try:
            value = subprocess.check_output(
                ["git", "rev-parse", "HEAD"], text=True, stderr=subprocess.DEVNULL
            ).strip()
        except (OSError, subprocess.CalledProcessError):
            value = ""
    if not re.fullmatch("[0-9a-f]{7,64}", value):
        raise SystemExit("Run from your Git checkout or set FORGEFLOW_COMMIT.")
    return value


async def run_openrouter(args, journal, harness=None, relay_key=None):
    api_key = os.getenv("OPENROUTER_API_KEY") or getpass("OpenRouter API key (hidden): ").strip()
    router = OpenRouter(api_key, journal, args.budget_usd)
    try:
        left = await router.remaining()
        remaining_text = "no per-key cap" if left is None else f"${left:f} left on this key"
        print(f"OpenRouter authenticated | {remaining_text} | {router.models['intent']}")
        if args.probe:
            scope = "probe-" + datetime.now(UTC).date().isoformat()
            tokens, cost = await router.probe(scope)
            print(f"Synthetic skip request passed | {tokens} tokens | USD {cost:f}")
        if harness is not None:
            if router.limit <= 0:
                raise Fault("model_budget_exhausted")
            harness.router = router
            if args.recover:
                harness.checkpoints = Checkpoints(journal, relay_key)
            await Worker(harness, key(relay_key)).listen(relay_key, resume_run=args.resume_run)
    finally:
        await router.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=[
        "check", "practice", "halden", "larkspur", "model-check", "openrouter-check", "export",
    ])
    parser.add_argument("--openrouter", action="store_true", help="Use OpenRouter for Halden intent or Pantry evidence review")
    parser.add_argument("--probe", action="store_true", help="Send one billable synthetic model test")
    parser.add_argument("--budget-usd", default=os.getenv("FORGEFLOW_BUDGET_USD", "0.05"),
                        help="Local USD allocation per run or daily probe group (default 0.05)")
    parser.add_argument("--groq", action="store_true", help="Use Groq for Halden intent")
    parser.add_argument("--run-id", help="Select the run for export (default latest release)")
    parser.add_argument("--recover", action="store_true",
                        help="Enable encrypted Pantry restart records for two hours")
    parser.add_argument("--resume-run", help="Recover a confirmed open run with --recover")
    parser.add_argument("--state", type=Path, default=Path(".runtime/relay"))
    args = parser.parse_args()
    os.umask(0o077)
    if args.recover and args.mode != "larkspur":
        parser.error("--recover is for Larkspur only")
    if args.resume_run and (not args.recover or not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", args.resume_run)):
        parser.error("--resume-run needs --recover and one valid run ID")
    if args.mode == "larkspur" and not args.openrouter:
        parser.error("larkspur requires --openrouter for evidence review")
    if args.openrouter and (args.mode not in ("halden", "larkspur") or args.groq):
        parser.error("--openrouter requires halden or larkspur and cannot be combined with --groq")
    if args.probe and args.mode != "openrouter-check":
        parser.error("--probe requires openrouter-check")
    if args.groq and args.mode != "halden":
        parser.error("--groq is for halden mode only")
    if args.run_id and args.mode != "export":
        parser.error("--run-id is for export only")
    if args.mode == "model-check" or (args.mode == "halden" and not args.openrouter and
            (args.groq or os.getenv("FORGEFLOW_USE_GROQ") == "1")):
        api_key = os.getenv("GROQ_API_KEY") or getpass("Groq API key (hidden): ").strip()
        try:
            asyncio.run(probe(api_key))
        except Fault as exc:
            raise SystemExit(f"Groq probe failed ({short_error(exc)}). No Relay session opened.") from None
        if args.mode == "model-check":
            return
        os.environ["GROQ_API_KEY"] = api_key
        os.environ["FORGEFLOW_USE_GROQ"] = "1"
    else:
        os.environ["FORGEFLOW_USE_GROQ"] = "0"
    listener = None
    journal = Journal(args.state)
    try:
        if args.mode == "openrouter-check":
            asyncio.run(run_openrouter(args, journal))
            return
        if args.mode == "export":
            from .report import export_run

            print(f"Review the local run evidence in {export_run(journal, args.run_id)}")
            return
        if (args.state / "STOP").exists():
            raise SystemExit("Stopped by STOP file. Remove it only when ready to resume.")
        # Hold the descriptor until the listener exits, including reconnects.
        listener = (args.state / "listener.lock").open("a")
        try:
            fcntl.flock(listener, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit("A Relay is already running in this state directory.") from None
        repo = os.getenv("FORGEFLOW_REPO_URL", "")
        parsed = urlsplit(repo)
        if repo and (parsed.scheme != "https" or not parsed.hostname or parsed.username is not None
                     or parsed.query or parsed.fragment):
            raise SystemExit("Use a clean HTTPS repository URL without credentials.")
        commit = revision() if args.mode != "check" else ""
        token = os.getenv("SIMHOURS_RELAY_KEY") or getpass("Sim Hours Relay key (hidden): ").strip()
        if not re.fullmatch(r"swrelay\.v1\.\S+", token):
            raise SystemExit("Expected the Relay key from your endpoint registration.")
        logging.getLogger("httpx").setLevel(logging.WARNING)
        logging.getLogger("mcp").setLevel(logging.CRITICAL)
        harness = Harness(journal, args.mode, commit, repo, field=args.mode == "larkspur")
        if args.mode in {"halden", "larkspur"}:
            from .product_repo import ProductBot
            harness.bot = ProductBot.configured()
        try:
            if args.openrouter:
                asyncio.run(run_openrouter(args, journal, harness, token))
            else:
                asyncio.run(Worker(harness, key(token)).listen(token))
        except KeyboardInterrupt:
            print("Relay stopped.")
    except Fault as exc:
        raise SystemExit(f"Check failed ({short_error(exc)}).") from None
    finally:
        journal.close()
        if listener:
            listener.close()
