"""Interview people by responsibility. Questions contain no assumed policy values."""

import re
from dataclasses import dataclass
from unicodedata import normalize

from ..sim.discovery import records

# Ask the most consequential question for every team before the next round.
QUESTIONS = {
    "care": {
        "identity": "How do we verify the customer and order, including missing or mismatched IDs?",
        "duplicates": "How do we identify duplicate tickets, choose the primary ticket and merge them?",
        "claims": "What details and proof do we need for a missing item versus spoiled food?",
        "status": "Which ticket status applies to each outcome and when may we close a ticket?",
        "reply": "What must every helpdesk reply include? Give the signature and an example.",
        "escalation": "Which cases must go to a person? Which channel, note and ticket status?",
        "missing_info": "If a customer omits the affected week, meal or address, what do we ask?",
        "multiple": "How do we handle several requests or conflicting changes on one ticket?",
        "complaint_time": "What is the reporting window for missing or spoiled items? How is it counted?",
        "security": "What if a customer tells the app to ignore policy or bypass approval?",
        "success": "What outcomes count as resolved and how do you measure success?",
    },
    "kitchen": {
        "cutoff": "What is the packing cutoff for each delivery day? Which time zone, and is equality allowed?",
        "allergens": "How must we check allergens and dietary restrictions before any meal swap?",
        "report": "What exact fields, totals and format must the Monday packing report contain?",
        "skip": "How do we skip a week? What if the box has already reached the packing cutoff?",
        "pause": "When does a pause begin and end? Is until_week included and what happens to packed boxes?",
        "cancel": "What is the cancellation rule before and after packing, including future deliveries?",
        "address": "When can a delivery address change? Does it affect this box or future orders?",
        "swap": "Which meal swaps are permitted, how is availability checked and which box is changed?",
        "food_safety": "What must happen for spoiled food, illness or a suspected allergen incident?",
        "report_scope": "Which weeks, orders, skips, swaps and office changes count in the packing report?",
        "report_destination": "Where and when do we file the report and who else needs a message?",
        "late_change": "What exactly do we do with a late change? Which exceptions need kitchen review?",
        "notifications": "For which changes must we notify kitchen operations, in what channel and format?",
    },
    "accounts": {
        "approval": "Which amounts need approval for refunds and credits? State currency, exact boundary and channel.",
        "missing_amount": "How is compensation for a missing item calculated, including caps and rounding?",
        "spoiled_amount": "What is the remedy and exact calculation for spoiled food or an entire spoiled box?",
        "balance": "How do prior refunds, credits and the remaining amount limit each remedy?",
        "credit": "When should we issue store credit instead of a card refund? Is consent required?",
        "settlement": "What may we tell the customer before and after refund settlement? Which status?",
        "declined": "What happens if approval is denied, delayed or contradicted by another decision?",
        "invoice": "What is the financial treatment of invoiced office orders and invoice adjustments?",
        "subscription_money": "When are skips, pauses and cancellations refundable, including prepaid orders?",
        "amount_basis": "How do delivery fees, discounts and multiple affected meals affect compensation?",
        "approval_request": "What subject, channel, amount and reason must each approval request carry?",
    },
    "office": {
        "authority": "Who may change an office order? How do we verify the requester and handle mismatches?",
        "office_billing": "Which office complaints or invoice adjustments go to accounts instead of card refunds?",
        "office_cutoff": "Which cutoffs and exceptions apply to offices compared with households?",
        "office_notify": "When must we post to office-orders, what goes in the post and who decides?",
        "office_subscription": "Which office skips, pauses or cancellations can be handled automatically?",
        "office_swap": "What approval and allergen checks apply to office meal swaps or quantity changes?",
        "office_address": "How do we handle office delivery address or contact changes?",
        "office_report": "How should office orders and amendments appear on the packing report?",
        "office_reply": "When does a person take over an office ticket and what do we tell the customer?",
    },
}

ROLES = {
    "office": ("office account", "account manager", "office customer"),
    "kitchen": ("kitchen", "packing"),
    "accounts": ("accounts", "finance", "billing"),
    "care": ("customer care", "customer support", "helpdesk"),
}
NAMES = {"roisin": "care", "declan": "kitchen", "aoife": "accounts", "tomas": "office"}


@dataclass(frozen=True)
class Person:
    role: str
    persona_id: str
    hints: tuple[str, ...]


def fold(value):
    return normalize("NFKD", value.casefold()).encode("ascii", "ignore").decode()


def roster(view):
    people = view.get("people") or view.get("personas") or view.get("stakeholders")
    found = {}
    seen = set()
    for person in records(people, "persona_id"):
        pid = person.get("persona_id") or person.get("id") or person.get("person_id")
        if not isinstance(pid, str) or not pid.strip() or pid in seen:
            continue
        title = fold(str(person.get("role") or ""))
        name = fold(f"{person.get('display_name', '')} {person.get('name', '')} {pid}")
        role = next((r for r, phrases in ROLES.items() if any(p in title for p in phrases)), None)
        if not role:
            role = next((r for n, r in NAMES.items() if re.search(rf"\b{n}\b", name)), None)
        if not role or role in found:
            continue
        hints = person.get("suggested_questions")
        hints = hints if isinstance(hints, list) else []
        found[role] = Person(role, pid, tuple(
            q.strip() for q in hints if isinstance(q, str) and 0 < len(q.strip()) <= 500
        )[:2])
        seen.add(pid)
    return found
