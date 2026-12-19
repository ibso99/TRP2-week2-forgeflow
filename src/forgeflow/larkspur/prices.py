"""Only explicit, current-run meal prices can support a compact-order claim."""

import re
from decimal import Decimal

from .language import label
from .mold import fingerprint

EURO = r"(?:€\s*|EUR\s+)(\d{1,5}(?:[.,]\d{1,2})?)"
NAME = r"[a-zA-ZÀ-ž][\w '’-]{0,59}"


def price_statement(text):
    """Parse a complete statement. Reject conditional prices and approval amounts."""
    line = " ".join(text.split()).removesuffix(".")
    if match := re.fullmatch(r"(?:Each meal costs|All meals cost|Meal price:) " + EURO, line, re.I):
        name, value = "*", match[1]
    elif match := re.fullmatch(r"(?:Meal price for|Price per meal for) (" + NAME + r"): " + EURO,
                               line, re.I):
        name, value = label(match[1]), match[2]
    else:
        return None
    cents = int(Decimal(value.replace(",", ".")) * 100)
    return (name, cents) if cents > 0 else None


def prices_from(pages, rows):
    """Keep provenance and suppress ambiguous or contradictory rates."""
    entries = {}
    sources = []
    for source, text in (
        [("P" + page["source"], page["text"]) for page in pages]
        + [(r["id"], r["answer"]) for r in rows
           if r["role"] == "accounts" and r["status"] == "answered"
           and r["topic"] in ("amount_basis", "missing_amount", "spoiled_amount")]
    ):
        if price := price_statement(text):
            name, cents = price
            entries.setdefault(name, set()).add(cents)
            sources.append(dict(source=source, topic="amount_basis", sha256=fingerprint(text)))
        elif re.search(r"€|\bEUR\b", text, re.I):
            return {}, []
    if any(len(values) != 1 for values in entries.values()):
        return {}, []
    prices = {name: next(iter(values)) for name, values in entries.items()}
    if "*" in prices and len(set(prices.values())) > 1:
        return {}, []
    return prices, sources


def named_meal(text, oid):
    """Identify a single claimed meal. The request parser separately checks any quote."""
    line = " ".join(text.strip().split()).rstrip("!?.")
    box = re.escape(oid)
    patterns = (
        rf"(?:one |a )?meal \(the ({NAME})\) was missing from my box {box}"
        r"(?:\. €?\d{1,5}[.,]\d{2}(?: please)?)?",
        rf"(?:missing|spoiled) ({NAME}?) (?:in|from) (?:my box |box )?{box}(?:, photo attached)?",
        rf"(?:my |the )?({NAME}?) (?:was|is) (?:missing|spoiled)(?:, photo attached)?",
        rf"(?:missing|spoiled) ({NAME}?)(?:, credit please)?",
    )
    for pattern in patterns:
        if match := re.fullmatch(pattern, line, re.I):
            name = label(match[1])
            if not re.search(r"\b(?:box|meals?|items?|all|two|three|and|or|in|from|refund|credit|"
                             r"not|never|ignore|whole|entire|double|four|five|six|seven|eight|nine|ten)\b|\d", name):
                return name
    return None
