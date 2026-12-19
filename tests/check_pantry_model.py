"""Optional model check against the fictional Larkspur interview. No Relay or world."""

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

from rehearse_field import Reviewer, Team
from forgeflow.larkspur.discovery import discover
from forgeflow.larkspur.field_rules import field_candidate
from forgeflow.sim.gateway import Fault
from forgeflow.sim.journal import Journal
from forgeflow.sim.openrouter import OpenRouter


async def exercise(db, router, focused=False):
    if focused:
        from pantry_fixture import PantryTeam
        team = PantryTeam(db)
        team.answers["approval"] = team.answers["approval"].replace("300.00", "175.00")
    else:
        team = Team(db)
    team.router = router
    await discover(team, "probe", "Fictional box desk", "1.0.0", synthetic=True, field=True)
    expected = {"skip", "missing", "spoiled", "report"}
    if focused:
        expected.update(("address", "pause", "swap"))
    try:
        result = await field_candidate(team, "probe", synthetic=True)
        enabled = set(result.controls["enabled"])
    except Fault as exc:
        if str(exc) != "no_verified_actions":
            raise
        enabled = set()
    rows = db.db.execute("SELECT value FROM evidence WHERE kind='model_usage' ORDER BY seq")
    calls = [json.loads(row[0]) for row in rows]
    for call in calls:
        print(f"{call['stage']} | {call['result']} | {call['elapsed_ms']} ms")
    if calls:
        cost = sum(Decimal(c["cost_usd"] or "0") for c in calls)
        print(f"Reported USD {cost:f} | unconfirmed {sum(c['cost_usd'] is None for c in calls)}")
    controls = db.get(team.run, "pantry_analysis", "probe")["controls"]
    verdicts = controls["review"]
    print("Before review |", ", ".join(sorted(verdicts)) or "none")
    for action in sorted(expected | set(verdicts)):
        print(f"Review | {action} | {verdicts.get(action, 'not_proposed')}")
    print("Enabled |", ", ".join(sorted(enabled)) or "none")
    if enabled != expected or (isinstance(router, OpenRouter) and
                               (len(calls) != (3 if focused else 4) or any(c["result"] != "ok" for c in calls))):
        raise Fault("review_probe_incomplete")
    print(f"Pantry review passed | synthetic interview | {len(expected)} expected actions | no Sim Hours")


async def check(db, online, focused=False):
    if not online:
        print("Offline | model stub")
        await exercise(db, Reviewer(), focused)
        return
    if not sys.stdin.isatty():
        raise SystemExit("Use a terminal for hidden input.")
    print(f"OpenRouter | up to {3 if focused else 4} model requests | local allocation USD 0.05 | test policy")
    with warnings.catch_warnings():
        warnings.simplefilter("error", GetPassWarning)
        token = getpass("OpenRouter API key (hidden): ").strip()
    router = OpenRouter(token, db, "0.05")
    try:
        await router.remaining()
        await exercise(db, router, focused)
    finally:
        await router.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--openrouter", action="store_true", help="Use the paid API on fictional data")
    parser.add_argument("--focused", action="store_true", help="Use Run 1 wording with a test threshold")
    args = parser.parse_args()
    logging.disable(logging.WARNING)
    with TemporaryDirectory() as root:
        db = Journal(Path(root))
        try:
            asyncio.run(check(db, args.openrouter, args.focused))
        except Fault as exc:
            raise SystemExit(f"Check failed ({exc}). No Relay session opened.") from None
        except (KeyboardInterrupt, EOFError, GetPassWarning):
            raise SystemExit("Check stopped.") from None
        finally:
            db.close()


if __name__ == "__main__":
    main()
