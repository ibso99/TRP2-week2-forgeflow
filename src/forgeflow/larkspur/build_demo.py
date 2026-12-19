"""Run two fictional builds, replay their Git history, and exercise the generated code."""

import argparse
import asyncio
import os
from getpass import getpass
from pathlib import Path
from tempfile import TemporaryDirectory

from ..sim.gateway import Fault
from ..sim.journal import Journal
from ..sim.openrouter import OpenRouter
from .compiler import interpret, validate_draft
from .demo import Example
from .discovery import discover
from .generate import generate, git, render
from .interpretation import suggest
from .questions import QUESTIONS
from .workflow_demo import NOW, Kitchen

RUN = "offline-pantry-builder"
SAMPLE = {
    "cutoff": "Changes are allowed only before the packing cutoff.",
    "complaint_time": "Report missing and spoiled items within 24 hours of delivery.",
    "notifications": "Post kitchen changes in #ops.",
    "office_notify": "Post office changes in #office-orders.",
    "reply": "Sign replies with Demo desk.",
    "missing_amount": "Missing items: refund the paid item price.",
    "spoiled_amount": "Spoiled items: credit the paid item price with consent.",
}
BASE = "Refunds and credits above €10.00 require approval in #accounts."
CHANGE = "Refunds and credits at or above €10.00 require approval in #accounts."


class Interview(Example):
    def __init__(self, journal, approval=BASE):
        super().__init__(journal)
        self.run = RUN
        self.answers = {**SAMPLE, "approval": approval}
        self.page = approval

    async def call(self, tool, **args):
        if tool == "policy_read":
            return {"text": self.page}
        if tool == "ask_person":
            if args["question"].startswith("Which precise refund"):
                return {"answer": self.answers.get("approval", "Not sure.")}
            for role in QUESTIONS.values():
                for name, question in role.items():
                    if args["question"].endswith(question):
                        return {"answer": self.answers.get(name, "Not sure.")}
        return await super().call(tool, **args)


async def snapshot(db, order, version, interview):
    return await discover(interview, order, "Fictional exercise", version, synthetic=True)


async def exercise(db, order, product):
    record = db.get(RUN, "larkspur_mold", order)
    candidate = interpret(record, RUN, order)
    source = render(candidate.policy())
    if not candidate.synthetic or source != git(product.repo, "show", product.commit + ":pantry.py"):
        raise Fault("unexpected_demo_product")
    # Execute only the locally rendered template. Never execute text returned by the model.
    module = {}
    exec(compile(source, "pantry.py", "exec"), module)
    with TemporaryDirectory() as folder:
        ledger = Journal(Path(folder))
        try:
            world = Kitchen()
            services = world.desk(ledger).svc
            desk = module["build"](services, asyncio.Lock())
            payload = world.add("demo", "Missing soup", delivered=True, amount=1000)
            result = await desk.handle("ticket.created", payload, NOW)
            await desk.handle("ticket.created", payload, NOW)
            return result, world.effects["payments_refund"]
        finally:
            ledger.close()


async def rehearse(db):
    print("SYNTHETIC BUILDS | Offline only")
    partial = Example(db)
    await discover(partial, "sample", "Fictional exercise", "0.1.0", synthetic=True)
    try:
        await generate(db, partial.run, "sample")
    except Fault as exc:
        if str(exc) != "incomplete_policy":
            raise
        print("Incomplete discovery blocked before generation.")
    else:
        raise Fault("incomplete_policy_accepted")

    parent = None
    for order, version, text, expected in [
        ("first", "1.0.0", BASE, ("settling", 1)),
        ("second", "1.1.0", CHANGE, ("waiting", 0)),
    ]:
        await snapshot(db, order, version, Interview(db, text))
        product = await generate(db, RUN, order, parent=parent)
        actual = await exercise(db, order, product)
        if actual != expected:
            raise Fault("wrong_generated_behavior")
        parent = product.commit
        print(f"Version {version} | €10.00 → {actual[0]} | refunds {actual[1]} | {parent[:8]}")
    replay = await generate(db, RUN, "first")
    if not replay.reused or git(replay.repo, "rev-parse", "HEAD").strip() != parent:
        raise Fault("replay_changed_history")
    print("Build replay passed | 2 versions | Live release blocked")
    print(f"Local product history: {replay.repo}")


async def model_demo(db):
    order = "language-sample"
    interview = Interview(db, "Only when a refund or credit exceeds €10 does #accounts need to approve it.")
    interview.page = SAMPLE["cutoff"]
    await snapshot(db, order, "0.2.0", interview)
    mold, _ = validate_draft(db.get(RUN, "larkspur_mold", order), RUN, order)
    result = db.get(RUN, "pantry_reading", order)
    if result and result["digest"] == mold["sha256"]:
        print("Reusing saved fictional reading. No OpenRouter request.")
    else:
        secret = os.getenv("OPENROUTER_API_KEY") or getpass("OpenRouter key (hidden): ").strip()
        router = OpenRouter(secret, db, os.getenv("FORGEFLOW_BUDGET_USD", "0.05"))
        try:
            await router.remaining()
            result = await suggest(db, RUN, order, router)
        finally:
            await router.close()
    print("Fictional reading | Review only | No new product")
    for proposal in result["proposals"]:
        print(proposal["source"], proposal["proposed_values"])
    if not result["proposals"]:
        print("No supported proposal. The generated desk is unchanged.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=Path, default=Path(".runtime/phase10-demo"))
    parser.add_argument("--openrouter", action="store_true",
                        help="Optional paid reading of one fictional answer")
    args = parser.parse_args()
    os.umask(0o077)
    db = Journal(args.state)
    try:
        asyncio.run(model_demo(db) if args.openrouter else rehearse(db))
    except Fault as exc:
        raise SystemExit(f"Build rehearsal stopped ({exc}).") from None
    finally:
        db.close()


if __name__ == "__main__":
    main()
