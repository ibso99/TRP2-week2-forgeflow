"""Probe policy review and scheduling using synthetic examples, without the Relay."""
import argparse
import asyncio
import json
import logging
import sys
import warnings
from decimal import Decimal
from getpass import GetPassWarning, getpass
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from check_pantry_model import exercise
from forgeflow.larkspur.build_demo import RUN
from forgeflow.larkspur.contract import local_time
from forgeflow.larkspur.field import read_ticket
from forgeflow.larkspur.language import interpret
from forgeflow.sim.gateway import Fault
from forgeflow.sim.journal import Journal
from forgeflow.sim.openrouter import OpenRouter

CASES = (
    ("I would like to pass on next week's box.", "skip", "2026-W51"),
    ("Take a break for two weeks.", "pause", "2026-W53"),
)


def events(db, kind, after):
    return [json.loads(row[0]) for row in db.db.execute(
        "SELECT value FROM evidence WHERE scope=? AND kind=? AND seq>? ORDER BY seq",
        (RUN, kind, after),
    )]


async def check(db, router, *, intents_only=False):
    if not intents_only:
        await exercise(db, router, focused=True)
    svc = SimpleNamespace(run=RUN, source=SimpleNamespace(router=router), journal=db)
    now = local_time("2026-12-13T16:00Z")
    order = SimpleNamespace(week="2026-W51", order_id="fictional")
    passed = True
    usage = []
    for text, expected, week in CASES:
        start = db.db.execute("SELECT coalesce(max(seq),0) FROM evidence").fetchone()[0]
        req = await interpret(svc, text, order, now, read_ticket(text))
        diagnostics = events(db, "schedule_intent", start)
        calls = [c for c in events(db, "model_usage", start) if c["stage"] == "intent"]
        usage.extend(calls)
        detail = diagnostics[0] if len(diagnostics) == 1 else {}
        reason = detail.get("reason", "no_intent_decision")
        if len(calls) != 1:
            provider = "no_usage_record" if not calls else "unexpected_call_count"
        else:
            provider = calls[0]["result"]
        valid = (reason == "confirmed" and provider == "ok" and req.action == expected
                 and req.value == week and detail.get("model_action") == expected)
        passed &= valid
        print(f"Intent | expected {expected} | got {req.action} | "
              f"model {detail.get('model_action') or '-'} | {reason} | {provider} | "
              f"{detail.get('elapsed_ms', 0)} ms | week {'ok' if req.value == week else 'held'}")
    total = sum((Decimal(u["cost_usd"] or "0") for u in usage), Decimal("0"))
    unknown = sum(u["cost_usd"] is None for u in usage)
    print(f"Intent usage records {len(usage)} | reported USD {total:f} | unconfirmed {unknown}")
    if not passed or unknown:
        raise Fault("intent_probe_incomplete")
    label = "intent-only" if intents_only else "full model"
    print(f"Phase 15.1 {label} check passed. No Sim Hours connection.")


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--openrouter", action="store_true", required=True)
    parser.add_argument("--intents-only", action="store_true", help="Skip the three policy requests")
    args = parser.parse_args()
    if not sys.stdin.isatty():
        raise SystemExit("Use an interactive terminal for hidden key entry.")
    count = 2 if args.intents_only else 5
    print(f"Up to {count} OpenRouter model requests | local USD 0.05 allocation | synthetic data only")
    with warnings.catch_warnings():
        warnings.simplefilter("error", GetPassWarning)
        token = getpass("OpenRouter API key (hidden): ").strip()
    with TemporaryDirectory() as tmp:
        db = Journal(Path(tmp))
        try:
            router = OpenRouter(token, db, "0.05")
            try:
                await router.remaining()
                await check(db, router, intents_only=args.intents_only)
            finally:
                await router.close()
        finally:
            db.close()


if __name__ == "__main__":
    logging.disable(logging.WARNING)
    try:
        asyncio.run(main())
    except Fault as exc:
        raise SystemExit(f"Check failed ({exc}). Keep the Relay off.") from None
    except (GetPassWarning, KeyboardInterrupt, EOFError):
        raise SystemExit("Check stopped.") from None
