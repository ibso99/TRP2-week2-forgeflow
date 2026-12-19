"""Check both saved fictional builds without an API key or a network connection."""

import argparse
import asyncio
import json
import os
import sqlite3
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory

from ..sim.gateway import Fault
from ..sim.journal import Journal
from .audit import RUN, inspect_builds, require
from .workflow_demo import JOB, NOW, Kitchen


class SavedRun:
    """Read the Phase 10 demo without creating a new journal or writing to it."""

    def __init__(self, root):
        self.root = root
        path = (root / "state.sqlite3").resolve()
        require(path.is_file(), "run_build_demo_first")
        self.db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)

    def get(self, run, kind, item):
        row = self.db.execute("SELECT value FROM state WHERE scope=? AND kind=? AND id=?",
                              (run, kind, item)).fetchone()
        return json.loads(row[0]) if row else None

    def model_status(self):
        cached = self.get(RUN, "pantry_reading", "language-sample")
        history = self.db.execute(
            "SELECT value FROM evidence WHERE scope=? AND kind='model_usage' ORDER BY seq", (RUN,)
        )
        calls = [entry for row in history if (entry := json.loads(row[0])).get("stage") == "build"]
        successful = [entry for entry in calls if entry.get("result") == "ok"]
        if cached is None:
            status = "no saved proposal check"
        elif cached["proposals"]:
            status = "proposal saved for review"
        elif successful:
            status = "empty proposal list saved, successful model response recorded"
        else:
            status = "empty proposal list saved, no successful model call recorded"
        return {"reading": status, "build_calls": len(calls), "successful": len(successful)}


def receipt_snapshot(world):
    return (world.effects.copy(), set(world.receipts), len(world.reports))


async def replay(desk, world, kind, payload, now=NOW):
    result = await desk.handle(kind, payload, now)
    before = receipt_snapshot(world)
    repeated = await desk.handle(kind, payload, now)
    require(result == repeated and receipt_snapshot(world) == before, "duplicate_effect")
    return result


async def changed_claim(factory, db, variant, *, credit=False):
    world = Kitchen()
    run = f"changed-{variant}-{credit}"
    desk = factory(world.desk(db, run=run).svc, asyncio.Lock())
    text = "Spoiled soup, credit please" if credit else "Missing soup"
    payload = world.add("one", text, delivered=True, amount=1200)
    result = await replay(desk, world, "ticket.created", payload)
    require(result == "waiting", "approval_bypassed")
    ticket, order = world.tickets["one"]["ticket"], world.orders["box-one"]
    if variant == "merged":
        ticket["merged_into"] = "primary"
    elif variant == "closed":
        ticket["status"] = "closed"
    elif variant == "new_buyer":
        order["customer"] = "different"
    elif variant == "edited":
        world.tickets["one"]["text"] = "Please withdraw the claim"
    elif variant == "reply":
        ticket["replies"].append("Someone else resolved this.")
    elif variant == "repriced":
        order["items"]["soup"] = 900
    else:
        raise Fault("unknown_challenge")
    status, replies = ticket["status"], list(ticket["replies"])
    event = world.decide("approved")
    result = await replay(desk, world, "approval.decided", event)
    require(result == "held" and world.effects["payments_refund"] == 0
            and world.effects["payments_issue_credit"] == 0
            and world.balances["box-one"]["remaining"] == 1200
            and ticket["status"] == status and ticket["replies"] == replies
            and world.posts[-1][0] == "accounts", "stale_claim_acted_on")


async def boundaries(factories, db):
    # Handwritten outcomes for the two fictional policies. No generated example is used.
    for i, row in enumerate((("settling", "settling", "waiting"),
                             ("settling", "waiting", "waiting"))):
        for amount, expected in zip((999, 1000, 1001), row, strict=True):
            world = Kitchen()
            desk = factories[i](world.desk(db, run=f"boundary-{i}-{amount}").svc, asyncio.Lock())
            payload = world.add("test", "Missing soup", delivered=True, amount=amount)
            result = await replay(desk, world, "ticket.created", payload)
            ticket = world.tickets["test"]["ticket"]
            require(result == expected and ticket["status"] == "pending"
                    and ticket["replies"][0].endswith("\nDemo desk"), "approval_boundary")
            counts = (world.effects["payments_refund"], world.effects["teamchat_request_approval"])
            require(counts == ((0, 1) if expected == "waiting" else (1, 0))
                    and world.effects["payments_issue_credit"] == 0, "wrong_payment_action")
            if result == "waiting":
                require(world.approvals["a0"]["amount"] == amount, "wrong_approval_amount")
                result = await replay(desk, world, "approval.decided", world.decide("approved"))
                require(result == "settling", "approval_not_applied")
            require(world.balances["box-test"]["refunded"] == amount
                    and world.effects["payments_refund"] == 1, "wrong_refund")
            result = await replay(desk, world, "refund.settled", world.refunds["r0"])
            require(result == "solved" and ticket["status"] == "solved", "unsettled_refund")


async def switch_version(factories, db):
    world = Kitchen()
    lock = asyncio.Lock()
    svc = world.desk(db, run="change").svc
    old, new = (factory(svc, lock) for factory in factories)
    before = world.add("before", "Missing soup", delivered=True, amount=1000)
    after = world.add("after", "Missing soup", delivered=True, amount=1000)
    require(await replay(old, world, "ticket.created", before) == "settling", "old_boundary")
    require(await replay(new, world, "ticket.created", after) == "waiting", "new_boundary")
    require(await replay(new, world, "ticket.created", before) == "settling", "old_replay")
    require(await replay(new, world, "refund.settled", world.refunds["r0"]) == "solved",
            "lost_old_refund")
    require(await replay(new, world, "approval.decided", world.decide("rejected")) == "declined",
            "denial_failed")
    require(world.effects["payments_refund"] == 1 and world.balances["box-after"]["remaining"] == 1000
            and world.effects["teamchat_request_approval"] == 1, "switch_duplicate")


async def kitchen_checks(factory, db):
    world = Kitchen()
    desk = factory(world.desk(db, run="kitchen").svc, asyncio.Lock())
    for name, text, now, outcome in (
        ("allergy", "Swap to cream", NOW, "held"),
        ("skip", "Skip 2026-W51", NOW, "solved"),
        ("late", "Skip 2026-W51", "2026-12-14T09:00:00Z", "held"),
        ("office", "Missing soup", NOW, "held"),
        ("credit", "Spoiled soup, credit please", NOW, "solved"),
        ("no-consent", "Spoiled soup", NOW, "held"),
    ):
        payload = world.add(name, text, delivered=name in ("office", "credit", "no-consent"),
                            office=name == "office", amount=450)
        require(await replay(desk, world, "ticket.created", payload, now) == outcome, "kitchen_" + name)
    await replay(desk, world, "schedule.packing_report", JOB, "2026-12-14T09:00:00Z")
    require(world.effects["subscription_swap"] == 0 and world.effects["subscription_skip"] == 1
            and world.effects["payments_issue_credit"] == 1 and world.effects["payments_refund"] == 0
            and world.balances["box-credit"]["credited"] == 450
            and world.reports == ["2026-W51 confirmed changes • skip=1"]
            and {"office-orders", "accounts", "ops"} <= {c for c, _ in world.posts}, "kitchen_effects")


async def examine(saved):
    commits, factories = inspect_builds(saved)
    variants = ("merged", "closed", "new_buyer", "edited", "reply", "repriced")
    with TemporaryDirectory() as tmp:
        db = Journal(Path(tmp))
        try:
            await boundaries(factories, db)
            for variant in variants:
                for credit in (False, True):
                    await changed_claim(factories[1], db, variant, credit=credit)
            await switch_version(factories, db)
            await kitchen_checks(factories[1], db)
        finally:
            db.close()
    return dict(status="passed", commits=commits, boundaries=6, changed_claims=len(variants) * 2,
                kitchen_tickets=6, change_rehearsal=True, synthetic=True, model=saved.model_status(),
                outside_compiler=36, allow_release=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=Path, default=Path(".runtime/phase10-demo"))
    args = parser.parse_args()
    os.umask(0o077)
    result = {"status": "failed", "allow_release": False}
    try:
        saved = SavedRun(args.state)
        try:
            result = asyncio.run(examine(saved))
        finally:
            saved.db.close()
    except (Fault, sqlite3.Error, OSError, ValueError, TypeError, KeyError, IndexError) as exc:
        result["failure"] = str(exc) if isinstance(exc, Fault) else type(exc).__name__
    folder = args.state.parent / "phase11"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "inspection.json"
    with NamedTemporaryFile("w", dir=folder, encoding="utf-8", delete=False) as tmp:
        json.dump(result, tmp, indent=2)
    os.replace(tmp.name, path)
    if result["status"] != "passed":
        raise SystemExit(f"Inspection failed ({result['failure']}). Live release blocked.")
    print("Independent rehearsal passed | 2 versions | 6 boundaries | 12 changed claims held")
    print("Version switch and kitchen checks passed | Live release blocked")
    print("Phase 10 model history |", result["model"]["reading"])
    print(f"Inspection report saved to {path}")


if __name__ == "__main__":
    main()
