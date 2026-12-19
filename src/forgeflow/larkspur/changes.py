"""Compile complete, explicit policy amendments. Never accept a partial match."""

import re
from decimal import Decimal

from ..sim.gateway import Fault
from .discovery import SUSPICIOUS
from .pantry_policy import refund_limit

PRICE = r"(?:€\s*|eur\s+)(\d{1,6}(?:[.,]\d{1,2})?)"
LIMIT = (r"(?:(at least|at or above|over|above|greater than|>=|>)\s*)?" + PRICE
         + r"( or more| or above| and above|\+)?")
ACCOUNT = r"(?: (?:in|via|through|on|from) #accounts)?"
TIME = r"(?: before (?:money moves|paying|issuing (?:a |the )?refund))?"
APPROVAL = (
    r"(?:any |all )?(?:card )?refunds? (?:of |for )?" + LIMIT +
    r" (?:now )?(?:needs?|requires?|must have) (?:my |prior |accounts |manual |explicit )?approval"
    + ACCOUNT + TIME,
    r"(?:for )?(?:any |all )?refunds? (?:of |for )?" + LIMIT +
    r",? (?:must be approved|must go (?:to|through) #accounts for approval|"
    r"ask for (?:my )?approval|request approval|get (?:my )?approval)" + ACCOUNT + TIME,
    r"(?:request|get|ask for) (?:my )?approval" + ACCOUNT +
    r" for (?:any |all )?refunds? (?:of |for )?" + LIMIT + TIME,
)


def cents(amount):
    return int(Decimal(amount.replace(",", ".")) * 100)


def approval_change(text, prior):
    """Unchanged channel and comparator can be inherited for a threshold-only edit."""
    line = " ".join(text.casefold().split()).removesuffix(".")
    line = re.sub(r"^(?:change order|policy update|update|refund policy):\s*", "", line)
    line = re.sub(r"^(?:effective immediately|from now on|starting now|with immediate effect),? ", "", line)
    line = line.removeprefix("please ")
    line = re.sub(r"(?:[.;] |, )(?:everything else (?:stays|remains) (?:the same|unchanged)|"
                  r"all other rules (?:stay|remain) unchanged|no other changes)$", "", line)
    if SUSPICIOUS.search(line) or prior["accounts"] != "accounts" or prior["approval_limit"] is None:
        return None
    if rule := refund_limit(line):
        return rule
    for pattern in APPROVAL:
        if m := re.fullmatch(pattern, line):
            before, price, after = m.groups()
            if bool(before) == bool(after):
                return None
            inclusive = bool(after) or before in ("at least", "at or above", ">=")
            return dict(approval_limit=cents(price), approve_at_limit=inclusive, accounts="accounts")
    threshold = r"(?:the )?refund approval (?:threshold|limit)"
    m = re.fullmatch(r"(?:(lower|reduce|raise|increase|change|set) " + threshold +
                     r"|" + threshold + r" (?:is|is now|changes|moves)) (?:from " +
                     PRICE + r" )?(?:to )?" + PRICE + ACCOUNT, line)
    if m:
        direction, old, new = m.groups()
        current = prior["approval_limit"]
        target = cents(new)
        if (old and cents(old) != current
                or direction in ("lower", "reduce") and target >= current
                or direction in ("raise", "increase") and target <= current):
            raise Fault("conflicting_change")
        return {"approval_limit": target}
    return None


def change_summary(text):
    """Retain only the policy vocabulary needed to diagnose an unsupported instruction."""
    words = re.findall(r"[a-z]+", text.lower())
    allowed = set(("refund refunds credit credits approval accounts above limit threshold "
                   "over at least more below greater than from to lower raise inclusive "
                   "exclusive before after deadline days cutoff hours photo required missing "
                   "spoiled meals office change until except unless not and or").split())
    return [w for w in words if w in allowed][:50]
