"""Exercise discovery against a fictional fixture with no Sim Hours connection."""

import argparse
import asyncio
import os
from getpass import getpass
from pathlib import Path

from ..sim.gateway import Fault
from ..sim.journal import Journal
from ..sim.openrouter import OpenRouter
from .discovery import discover
from .mold import export_draft
from .questions import QUESTIONS

# These invented answers test extraction. Production discovery never imports this module.
SAMPLE = {
    "identity": "Match the customer to the order before editing the delivery.",
    "duplicates": "Merge exact duplicates into the first ticket.",
    "status": "Keep unresolved cases pending.",
    "cutoff": "Read the packing schedule for the delivery day.",
    "allergens": "If the allergen information is incomplete, refer the swap to a person.",
    "report": "File one summary for each week.",
    "approval": "Send large refunds for approval.",
    "balance": "Check the remaining paid amount first.",
    "authority": "Check that the office contact is authorised.",
    "office_notify": "Notify the office team when an office change is made.",
}


class Example:
    role = "factory"
    schemas = dict.fromkeys(("view", "policy_list", "policy_read", "ask_person"))

    def __init__(self, journal, router=None):
        self.journal = journal
        self.router = router
        self.run = "synthetic-discovery-openrouter" if router else "synthetic-discovery-local"
        self.calls = []

    async def call(self, tool, **args):
        self.calls.append(tool)
        if tool == "view":
            return {"people": [{"id": f"demo-{i}", "display_name": name}
                               for i, name in enumerate(("Róisín", "Declan", "Aoife", "Tomás"))]}
        if tool == "policy_list":
            return {"pages": [{"page_id": "demo-policy"}]}
        if tool == "policy_read":
            return {"text": "Fictional exercise. Hold changes when the details are uncertain."}
        if tool != "ask_person":
            raise AssertionError("The fixture cannot perform business actions")
        q = args["question"]
        if q.startswith("Which precise refund"):
            return {"answer": "For this fictional test, send every refund for approval."}
        for topics in QUESTIONS.values():
            for topic, question in topics.items():
                if q.endswith(question):
                    if topic == "claims" and q != question:
                        return {"answer": "Ask for the affected meal and delivery date."}
                    return {"answer": SAMPLE.get(topic, "Not sure.")}
        return {"answer": "Not sure."}


async def demo(folder, use_router):
    journal = Journal(folder)
    router = None
    try:
        if use_router:
            api_key = os.getenv("OPENROUTER_API_KEY") or getpass("OpenRouter key (hidden): ").strip()
            router = OpenRouter(api_key, journal, os.getenv("FORGEFLOW_BUDGET_USD", "0.05"))
            await router.remaining()
        example = Example(journal, router)
        order = "demo-order"
        mold = await discover(example, order, "Fictional meal box exercise", "0.1.0", synthetic=True)
        target = export_draft(journal, example.run, order)
        print("SYNTHETIC DISCOVERY | No Sim Hours connection")
        print(f"Contacts: {len(mold['people'])} | New questions: {example.calls.count('ask_person')}"
              f" | Policy pages: {len(mold['policy_pages'])}")
        print(f"Unresolved topics: {len(mold['unresolved'])} | Release blocked by design")
        print(f"Private draft and conversation: {target}")
        if use_router:
            if "model_ranking_unavailable" in mold["gaps"]:
                print("Model ranking unavailable. Rule-based follow-ups preserved.")
            elif not example.calls:
                print("Reused the saved draft. No new generation.")
            else:
                print("Model ranking completed.")
    finally:
        if router:
            await router.close()
        journal.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=Path, default=Path(".runtime/phase8-demo"))
    parser.add_argument("--openrouter", action="store_true",
                        help="Optionally pay for one model ranking of fictional snippets")
    args = parser.parse_args()
    os.umask(0o077)
    try:
        asyncio.run(demo(args.state, args.openrouter))
    except Fault as exc:
        raise SystemExit(f"Discovery stopped ({exc}).") from None


if __name__ == "__main__":
    main()
