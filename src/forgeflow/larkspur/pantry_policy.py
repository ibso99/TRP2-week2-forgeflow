"""Interpret current Pantry interviews by responsibility, independently of question order."""

import asyncio
import re
from collections import defaultdict
from decimal import Decimal

from ..sim.gateway import Fault
from .compiler import Candidate
from .mold import fingerprint
from .questions import QUESTIONS
from .prices import prices_from, price_statement
from .services import weekday
from .field_rules import interview_prompt

# The same question can elicit several facts. Ask the owner of each rule directly.
PLAN = (
    ("accounts", "missing_amount"), ("kitchen", "cutoff"),
    ("office", "authority"), ("care", "reply"),
    ("accounts", "approval"), ("kitchen", "report_destination"),
    ("care", "duplicates"), ("kitchen", "allergens"),
)
BACKUPS = (
    ("accounts", "spoiled_amount", "remedy"), ("kitchen", "skip", "schedule"),
    ("office", "office_billing", "office"), ("care", "status", "signature"),
    ("accounts", "approval_request", "approval"), ("kitchen", "report", "report"),
    ("care", "duplicates", "duplicates"), ("kitchen", "swap", "allergens"),
)


def focused(pages):
    return any(re.search(r"skip,? pause or change your box", p["text"], re.I) for p in pages)


async def interview(collector):
    """Limit active requests and ask follow-ups only for unsupported facts."""
    async def ask(role, topic, retry=False):
        if role not in collector.people:
            return
        question = interview_prompt(topic, QUESTIONS[role][topic])
        if retry:
            question = "Please clarify. " + question
        await collector.ask(role, topic, question)

    async def pairs(plan):
        for i in range(0, len(plan), 2):
            async with asyncio.TaskGroup() as batch:
                for args in plan[i:i+2]:
                    batch.create_task(ask(*args))

    await pairs(PLAN)
    if "accounts" in collector.people:
        await collector.ask("accounts", "amount_basis",
                            QUESTIONS["accounts"]["amount_basis"] +
                            " Is there an exact EUR price per meal for missing or spoiled meals? "
                            "If fixed, state 'Each meal costs €X.XX' with the actual price. "
                            "If it varies or cannot be verified please say so.")
    facts = evidence(collector.exchanges)
    await pairs([(role, topic, True) for role, topic, fact in BACKUPS if fact not in facts])


def refund_limit(text):
    match = re.fullmatch(
        r"Refunds (?:of )?(?:(at least|over|above) )?€([0-9]{1,6}(?:[.,][0-9]{1,2})?)"
        r"( or more| or above)? (?:need|require) (?:my )?approval in #accounts"
        r"(?: before money moves)?\.?", text, re.I)
    if not match or bool(match[1]) == bool(match[3]):
        return None
    return {"approval_limit": int(Decimal(match[2].replace(",", ".")) * 100),
            "approve_at_limit": bool(match[3]) or match[1].lower() == "at least",
            "accounts": "accounts"}


def schedule(text):
    m = re.fullmatch(
        r"Each delivery day has a packing cutoff in Irish time: (.+)\. "
        r"A change after the cutoff applies to the following week\. "
        r"The ['‘]Changing your box['’] page saying (\d+) hours is out of date\.?", text, re.I)
    if not m:
        return None
    days = {}
    for line in m[1].split(", "):
        found = re.fullmatch(r"(\w+) boxes (?:close )?(\w+) ((?:[01]\d|2[0-3]):[0-5]\d)", line)
        if not found:
            return None
        try:
            day, cutoff = weekday(found[1]), weekday(found[2])
        except Fault:
            return None
        if str(day) in days:
            return None
        days[str(day)] = {"day": cutoff, "time": found[3]}
    return {"days": days, "supersedes_hours": int(m[2])} if days else None


def fact(role, text):
    line = " ".join(text.split())
    if role == "accounts":
        if limit := refund_limit(line):
            return "approval", limit
        if re.fullmatch(
            r"Missing items are refunded to the card at the meal['’]s price\. "
            r"Spoiled items get store credit for the meal, and only with a photo; "
            r"without a photo ask for one and move no money\.?", line, re.I):
            return "remedy", {"missing": "refund", "spoiled": "credit"}
    if role == "kitchen":
        if rules := schedule(line):
            return "schedule", rules
        if re.fullmatch(
            r"Every Monday 09:00 Irish time file last week['’]s packing report with "
            r"kitchen_file_packing_report: skips, pauses and swaps per delivery day\.?", line, re.I):
            return "report", "previous_week"
        if re.fullmatch(
            r"Never swap a meal into one that contains an allergen the subscription declares\. "
            r"If the only swap would, refuse the swap and tell the customer\.?", line, re.I):
            return "allergens", True
    if role == "care":
        if sign := re.fullmatch(r"Sign replies ['‘]([\w &-]{1,70})['’] and keep them short and warm\.?",
                                line, re.I):
            return "signature", sign[1]
        if re.fullmatch(r"Customers often complain twice about the same box\. "
                        r"Merge the second ticket into the first and act once\.?", line, re.I):
            return "duplicates", True
    if role == "office" and re.fullmatch(
        r"Office customers \(customer ids starting office-\) are mine: any refund or change on "
        r"an office order needs my approval in #office-orders first\.?", line, re.I):
        return "office", "office-orders"
    return None


def evidence(rows):
    facts = defaultdict(list)
    for row in rows:
        parsed = fact(row["role"], row["answer"])
        # An approval question can elicit a complete remedy but no numeric limit.
        if row["status"] != "answered" and not (
            row["status"] == "unclear" and row["topic"] == "approval"
            and parsed and parsed[0] == "remedy"
        ):
            continue
        if parsed:
            name, value = parsed
            ref = dict(source=row["id"], topic=row["topic"], sha256=fingerprint(row["answer"]))
            facts[name].append((value, ref))
    return facts


def compile_pantry(mold, rows):
    """No earlier run's threshold, calendar, or approval is carried into this order."""
    if any(r["status"] == "review" for r in rows):
        raise Fault("unreviewed_interview")
    facts = evidence(rows)
    conflicts = {name for name, entries in facts.items()
                 if len({fingerprint(value) for value, _ in entries}) > 1}
    accepted = {k: entries[0][0] for k, entries in facts.items() if k not in conflicts}
    refs = {k: [ref for _, ref in entries] for k, entries in facts.items() if k in accepted}
    prices, price_refs = prices_from(mold["policy_pages"], rows)
    if prices:
        refs["meal_prices"] = price_refs
    pages = []
    for page in mold["policy_pages"]:
        text = " ".join(page["text"].split())
        if price_statement(text):
            continue
        if m := re.fullmatch(
            r"You can skip, pause or change your box up to (\d+) hours before your delivery day\. "
            r"Missing or damaged items are refunded to your card; contact us within (\d+) days\.?",
            text, re.I):
            pages.append((int(m[1]), int(m[2]), page))
        elif not re.fullmatch(r"Tell us your allergens in your account; we never pack a meal "
                              r"containing one of them\.?", text, re.I):
            raise Fault("unreviewed_policy_page")
    if len(pages) != 1 or not 1 <= pages[0][1] <= 365:
        raise Fault("ambiguous_public_policy")
    outdated, days, page = pages[0]
    refs["complaint_hours"] = [dict(source="P"+page["source"], topic="complaint_time",
                                     sha256=fingerprint(page["text"]))]
    schedule_data = accepted.get("schedule", {})
    if schedule_data.get("supersedes_hours") != outdated:
        schedule_data = {}
        conflicts.add("schedule")
    values = dict(approval_limit=None, approve_at_limit=True, accounts="accounts", ops="ops",
                  office="office-orders", signature=accepted.get("signature", "Larkspur Pantry"),
                  complaint_hours=days * 24, allow_at_cutoff=False if schedule_data else None,
                  missing="review", spoiled="review")
    enabled = set()
    if "approval" in accepted:
        values.update(accepted["approval"])
        for name in accepted["approval"]:
            refs[name] = refs["approval"]
    if "remedy" in accepted and "approval" in accepted:
        values.update(accepted["remedy"])
        for name in ("missing", "spoiled"):
            refs[name] = refs["remedy"]
            enabled.add(name)
    if schedule_data:
        refs["allow_at_cutoff"] = refs["schedule"]
        enabled.update(("skip", "pause", "address"))
        if "allergens" in accepted:
            enabled.add("swap")
        if "report" in accepted:
            enabled.add("report")
    if "office" in accepted:
        values["office"] = accepted["office"]
    controls = dict(enabled=sorted(enabled), permissions=refs, disputed=sorted(conflicts),
                    verified=False, held_by_model=[], defaults=sorted(set(values)-refs.keys()),
                    pantry=dict(days=schedule_data.get("days", {}), prices=prices,
                                photo="remedy" in accepted,
                                office="office" in accepted, merge="duplicates" in accepted,
                                previous_week="report" in accepted))
    used = {ref["topic"] for entries in refs.values() for ref in entries}
    outside = tuple(sorted(d["topic"] for d in mold["decisions"] if d["topic"] not in used))
    return Candidate(mold["version"], mold["sha256"], fingerprint(mold["run"]),
                     fingerprint(mold["order"]), mold["synthetic"], values, refs, (), outside, controls)
