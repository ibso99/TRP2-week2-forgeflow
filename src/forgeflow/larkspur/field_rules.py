"""Compile only explicit instructions. A topic with conflicting evidence stays on hold."""

import re
from collections import defaultdict
from dataclasses import replace

from ..sim.gateway import Fault, safe_text
from .compiler import Candidate, TOPICS, statement, validate_draft
from .discovery import SUSPICIOUS
from .mold import fingerprint
from .questions import QUESTIONS
from .review import CHANGES, CLAIMS, review_actions

PRIORITY = {k: n for n, k in enumerate((
    "identity", "approval", "cutoff", "authority", "claims", "missing_amount",
    "skip", "office_notify", "complaint_time", "spoiled_amount", "report",
    "reply", "allergens", "notifications", "balance", *CHANGES[1:],
))}
PROMPTS = {
    "claims": "If a matched order and the affected item suffice, say so. List extra proof otherwise.",
    "approval": "If identical, use 'Refunds and credits [comparison] €[limit] require approval "
                "in #[channel]'. Otherwise state the distinct rules and exceptions.",
    "cutoff": "We read times from kitchen. Say 'Changes allowed [before / up to and including] "
              "the packing cutoff' if that describes the rule. State any exceptions.",
    "complaint_time": "State the number of hours from delivery and which issues it covers.",
    "reply": "State the required sign-off in one short sentence, without an example.",
    "report": "If the only requirement is counts, name the weekly totals and grouping. "
              "Include any extra fields, formatting or exclusions.",
    "missing_amount": "State the remedy, price basis, any conditions and exceptions in one sentence.",
    "spoiled_amount": "State the remedy, price basis, any conditions and exceptions in one sentence.",
    **dict.fromkeys(CHANGES, "State whether a household may do this before packing cutoff. "
                    "Include all restrictions. If allowed without exceptions, "
                    "reply 'You may [action and object] before the packing cutoff'."),
}


def interview_prompt(topic, question):
    hint = PROMPTS.get(topic)
    if topic == "reply":
        return "How should we sign replies? " + hint
    return f"{question} {hint}" if hint else question


def read_rule(text):
    """Normalize wording without discarding any exceptions, negations or extra clauses."""
    line = " ".join(text.split()).removesuffix(".")
    if not line or SUSPICIOUS.search(line) or safe_text(line) != line:
        return None
    if found := statement(line):
        return found
    line = re.sub(r"^(?:from now on,? |effective immediately,? |please )", "", line, flags=re.I)
    line = re.sub(r"\b(?:refunds or credits|both refunds and credits)\b",
                  "refunds and credits", line, flags=re.I)
    line = re.sub(r"\b(?:must be approved|need approval|require approval) (?:by |from )?"
                  r"(?:accounts )?(?:in |via |on )?(#accounts)$", r"require approval in \1",
                  line, flags=re.I)
    line = re.sub(r"\b(?:of |for )?(€\d+(?:[.,]\d{1,2})?) (?:or more|and above|or above) ",
                  r"at or above \1 ", line, flags=re.I)
    line = re.sub(r"^(?:we accept|we allow) changes (?:strictly )?", "Changes ", line, flags=re.I)
    line = re.sub(r"^(?:sign off|sign all replies|end (?:all )?replies) with ",
                  "Sign replies with ", line, flags=re.I)
    line = re.sub(r"^(?:for )?(missing|spoiled) (?:items?|meals?),? (?:we )?"
                  r"(refund|credit) (?:the )?(?:paid price of the item|price paid for the item|"
                  r"paid item price)( with consent)?$", r"\1 items: \2 the paid item price\3",
                  line, flags=re.I)
    line = re.sub(r"^(?:customers (?:must|should) )?report missing (?:or|and) spoiled (?:meals|items) ",
                  "Report missing and spoiled items ", line, flags=re.I)
    return statement(line)


# The workflow implements these narrow household operations. Exceptions need review.
ACTION_PATTERNS = {
    "skip": r"skip (?:the |a )?(?:named |requested |next )?(?:box|week)",
    "pause": r"pause (?:the subscription )?until the (?:requested|named) week",
    "cancel": r"cancel (?:the |a )?subscription",
    "swap": r"swap (?:to )?(?:an )?available (?:allergen[ -]safe|diet[ -]safe) meal",
    "address": r"(?:change|update) (?:the )?(?:delivery )?address (?:on|for) (?:this|the) order",
}


def permits(topic, text):
    pattern = ACTION_PATTERNS.get(topic)
    if not pattern:
        return False
    return bool(re.fullmatch(
        r"(?:(?:you|we|customers|households) (?:can|may) |please )?" + pattern +
        r" (?:only )?before (?:the )?(?:packing )?cutoff\.?", text.strip(), re.I))


def proof_supported(text):
    return bool(re.fullmatch(
        r"(?:a )?(?:matched|verified) order and (?:the )?(?:affected |named )?(?:meal|item) "
        r"(?:are enough|suffice|are sufficient)(?: for (?:both|missing and spoiled items))?\.?",
        text, re.I))


def report_supported(text):
    return bool(re.fullmatch(
        r"(?:file |report |include )?(?:weekly )?(?:totals?|counts?) (?:of|for) confirmed "
        r"(?:changes|subscription changes) by (?:type|action)(?: (?:per|for each) week)?\.?",
        text.strip(), re.I))


def compile_field(record, run, order, *, synthetic=False):
    mold, rows = validate_draft(record, run, order)
    if mold["synthetic"] != synthetic:
        raise Fault("wrong_evidence_origin")
    if (set(mold["people"]) != set(QUESTIONS) or not mold["policy_pages"]
            or set(mold["gaps"]) - {"ask_person_unavailable", "model_ranking_unavailable",
                                    "discovery_deadline"}):
        raise Fault("incomplete_field_discovery")
    from .pantry_policy import compile_pantry, focused
    if focused(mold["policy_pages"]):
        return compile_pantry(mold, rows)
    entries = defaultdict(list)
    disputed = set()
    decisions = {d["topic"]: d for d in mold["decisions"]}
    permissions = {}
    seen_roles = set()
    for row in rows:
        topic, role, text = row["topic"], row["role"], row["answer"]
        if row["status"] == "answered" and topic in QUESTIONS.get(role, {}):
            seen_roles.add(role)
        if topic not in decisions or row["status"] in ("unclear", "unconfirmed"):
            continue
        if (topic not in QUESTIONS.get(role, {}) or row["status"] != "answered"
                or decisions[topic]["status"] == "review"):
            disputed.add(topic)
            continue
        ref = dict(source=row["id"], topic=topic, sha256=fingerprint(text))
        if topic in TOPICS:
            found = read_rule(text)
            if found and found[0] == topic:
                entries[topic].append((found[1], ref))
            else:
                disputed.add(topic)
        elif (permits(topic, text) or (topic == "report" and report_supported(text))
              or (topic == "claims" and proof_supported(text))):
            permissions[topic] = ref
    if seen_roles != set(QUESTIONS):
        raise Fault("incomplete_team_answers")

    for page in mold["policy_pages"]:
        if not page["text"].strip() or SUSPICIOUS.search(page["text"]):
            raise Fault("untrusted_policy_page")
        for i, line in enumerate(page["text"].splitlines(), 1):
            line = line.strip().removeprefix("- ").strip()
            if not line:
                continue
            if any(permits(action, line) for action in CHANGES):
                continue
            if rule := read_rule(line):
                topic, values = rule
                ref = dict(source=f"P{page['source']}:{i}", topic=topic, sha256=fingerprint(line))
                entries[topic].append((values, ref))
            else:
                # A public exception can override an otherwise simple interview rule.
                for action in CHANGES:
                    if re.search(rf"\b{action}\w*\b", line, re.I) and not permits(action, line):
                        disputed.add(action)
                if re.search(r"refund|credit|compensat|approv|missing|spoil|claim|complaint", line, re.I):
                    disputed.update(("missing_amount", "spoiled_amount"))
                if re.search(r"cut.?off|packing deadline|all changes", line, re.I):
                    disputed.add("cutoff")
                if re.search(r"packing report", line, re.I):
                    disputed.add("report")

    # Public team channels and sender identity, never invented financial values.
    values = dict(approval_limit=None, approve_at_limit=True, allow_at_cutoff=None,
                  complaint_hours=None, missing="review", spoiled="review", accounts="accounts",
                  ops="ops", office="office-orders", signature="Larkspur Pantry")
    sources = {}
    for topic, items in entries.items():
        if topic in disputed or len({fingerprint(v) for v, _ in items}) != 1:
            disputed.add(topic)
            continue
        fields = items[0][0]
        for name in ("accounts", "office", "ops"):
            if name in fields and fields[name] != values[name]:
                raise Fault("unverified_team_channel")
        values.update(fields)
        for name in fields:
            sources[name] = [ref for _, ref in items]
    permissions = {k: v for k, v in permissions.items() if k not in disputed}
    enabled = set()
    if values["allow_at_cutoff"] is not None:
        enabled.update(set(permissions) & set(CHANGES))
    if "report" in permissions:
        enabled.add("report")
    if ("claims" in permissions and values["approval_limit"] is not None
            and values["complaint_hours"] is not None):
        for action in CLAIMS:
            if values[action] != "review":
                enabled.add(action)
    interpreted = {item["topic"] for refs in sources.values() for item in refs} | set(permissions)
    controls = dict(enabled=sorted(enabled), permissions=permissions, disputed=sorted(disputed),
                    verified=False,
                    held_by_model=[], defaults=sorted(set(values) - sources.keys()))
    return Candidate(mold["version"], mold["sha256"], fingerprint(run), fingerprint(order),
                     synthetic, values, sources, (), tuple(sorted(decisions.keys() - interpreted)), controls)


async def field_candidate(svc, order, *, synthetic=False):
    record = svc.journal.get(svc.run, "larkspur_mold", order)
    candidate = compile_field(record, svc.run, order, synthetic=synthetic)
    enabled = set(candidate.controls["enabled"])
    decisions = record["mold"]["decisions"]
    if candidate.controls.get("pantry"):
        # Group by the fact reported, even when it answered a different question.
        topics = {"approval": "approval", "schedule": "cutoff", "allergens": "allergens",
                  "remedy": "claims", "report": "report", "office": "authority",
                  "duplicates": "duplicates", "complaint_hours": "complaint_time",
                  "meal_prices": "amount_basis"}
        texts = {r["id"]: r["answer"] for r in record["exchanges"]}
        texts.update({"P"+p["source"]: p["text"] for p in record["mold"]["policy_pages"]})
        decisions = [dict(topic=topic, status="reported",
                          statement=texts[candidate.sources[fact][0]["source"]])
                     for fact, topic in topics.items() if fact in candidate.sources]
    verdicts = await review_actions(svc, decisions, candidate)
    held = {name for name, result in verdicts.items() if result != "covered"}
    controls = dict(candidate.controls, enabled=sorted(enabled - held), held_by_model=sorted(held),
                    review=verdicts, verified=bool(enabled - held))
    reviewed = replace(candidate, controls=controls)
    svc.journal.put(svc.run, "pantry_analysis", order, reviewed.report())
    svc.journal.log(svc.run, "requirements", enabled=controls["enabled"], review=verdicts,
                    disputed=controls["disputed"], held_by_model=controls["held_by_model"],
                    unsupported=list(reviewed.outstanding))
    if not controls["enabled"]:
        raise Fault("no_verified_actions")
    return reviewed
