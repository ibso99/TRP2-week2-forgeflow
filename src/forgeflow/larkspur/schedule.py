"""Bind an explicit customer subscription and select the intended ISO delivery week."""

import re
from datetime import timedelta

from ..sim.gateway import Fault
from .rules import monday

SUB = re.compile(r"(?<![\w-])LPS-[0-9]{1,32}(?![\w-])", re.I)
WEEK = re.compile(r"\b\d{4}-W\d{2}\b", re.I)


class RecordGap(ValueError):
    """A reason code for a handoff, without customer information."""


def split_reference(text):
    ids = list(SUB.finditer(text))
    if len(ids) != 1:
        raise RecordGap("subscription_ambiguous" if ids else "subscription_unlinked")
    match = ids[0]
    left, right = text[:match.start()], text[match.end():]
    # Remove only the identifier and its adjacent label, never an instruction.
    if re.search(r"\bpause (?:my )?subscription\s*$", left, re.I):
        left = re.sub(r"subscription\s*$", "subscription ", left, flags=re.I)
    else:
        left = re.sub(r"(?:\b(?:for|on)\s+)?(?:my\s+)?(?:subscription(?: id)?\s*[:#]?\s*)?$",
                      "", left, flags=re.I)
    left = left.rstrip(" .,:;(-")
    right = right.lstrip(" .,:;)-")
    line = " ".join((left + " " + right).split())
    line = re.sub(r"\bskip for (?=(?:week )?\d{4}-W\d{2}\b)", "skip ", line, flags=re.I)
    return match[0].upper(), line


def schedule_week(text, now, day, delivered):
    line = text.lower().replace("’", "'")
    weeks = WEEK.findall(line)
    relative = re.findall(r"\b(next|this) week\b", line)
    if len(weeks) + len(relative) > 1:
        raise RecordGap("conflicting_week")
    today = now.date()
    if weeks and not re.search(r"\buntil\b", line):
        week = weeks[0].upper()
    elif relative:
        week = (today + timedelta(weeks=int(relative[0] == "next"))).strftime("%G-W%V")
    elif delivered and delivered.date().isoweekday() == day and delivered.date() >= today:
        week = delivered.strftime("%G-W%V")
    elif re.search(r"\b(?:pause|take a break)\b.*\b(?:for|until)\b|\bnext box\b", line):
        # A pause starts on the next scheduled delivery. Its end is a separate week.
        week = (today + timedelta(days=(day - today.isoweekday()) % 7)).strftime("%G-W%V")
    else:
        raise RecordGap("schedule_unverified")
    try:
        target = monday(week) + timedelta(days=day - 1)
    except (Fault, ValueError):
        raise RecordGap("schedule_unverified") from None
    if target < today:
        raise RecordGap("past_week")
    return week
