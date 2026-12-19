"""Turn a narrow, auditable subset of interview statements into policy candidates."""

import re
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal

from ..sim.gateway import Fault, safe_text
from .discovery import SUSPICIOUS, status_of
from .mold import compile_mold, fingerprint
from .rules import Policy

TOPICS = {
    "approval": ("approval_limit", "approve_at_limit", "accounts"),
    "cutoff": ("allow_at_cutoff",),
    "complaint_time": ("complaint_hours",),
    "missing_amount": ("missing",),
    "spoiled_amount": ("spoiled",),
    "notifications": ("ops",),
    "office_notify": ("office",),
    "reply": ("signature",),
}
FIELDS = tuple(name for fields in TOPICS.values() for name in fields)
CHANNEL = r"#?([a-z][a-z0-9_-]{0,48})"
APPROVAL = (
    r"(?:refunds and credits|credits and refunds) "
    r"(above|over|at least|at or above|of at least|greater than|>=|>) "
    r"(?:€|EUR )(\d{1,6}(?:[.,]\d{1,2})?) (?:need|require) approval "
    r"(?:in|via) " + CHANNEL
)


@dataclass(frozen=True)
class Candidate:
    version: str
    draft: str
    scope: str
    order: str
    synthetic: bool
    values: dict
    sources: dict
    blockers: tuple[str, ...]
    outstanding: tuple[str, ...]
    controls: dict | None = None

    def policy(self) -> Policy:
        if self.blockers or set(self.values) != set(FIELDS):
            raise Fault("incomplete_policy")
        return Policy(version="v" + self.version.replace(".", "_"), **self.values)

    def report(self):
        return {
            **({"controls": self.controls} if self.controls is not None else {}),
            "format": "forgeflow.candidate/1", "version": self.version, "scope": self.scope,
            "order_digest": self.order, "mold_sha256": self.draft, "synthetic": self.synthetic,
            "values": self.values, "evidence": self.sources, "blockers": list(self.blockers),
            "outside_compiler": list(self.outstanding),
            "allow_release": bool(self.controls and self.controls.get("verified")
                                  and self.controls.get("enabled") and not self.synthetic and not self.blockers),
        }


def statement(text: str) -> tuple[str, dict] | None:
    """Match the whole statement. Do not discard qualifications or exceptions."""
    line = text.strip().removesuffix(".")
    if not line or SUSPICIOUS.search(line) or safe_text(line) != line:
        return None

    def match(pattern):
        return re.fullmatch(pattern, line, re.IGNORECASE | re.ASCII)

    if m := match(APPROVAL):
        boundary, money, channel = m.groups()
        cents = int(Decimal(money.replace(",", ".")) * 100)
        inclusive = boundary.lower() in {"at least", "at or above", "of at least", ">="}
        return "approval", dict(approval_limit=cents, approve_at_limit=inclusive,
                                accounts=channel.lower())
    if m := match(r"(?:changes are |changes )(?:allowed |accepted )?(only before|up to and including|"
                  r"before) (?:the )?(?:packing )?cutoff"):
        return "cutoff", {"allow_at_cutoff": m[1].lower() == "up to and including"}
    if m := match(r"(?:report )?(?:missing and spoiled items|complaints) "
                  r"(?:must be reported )?within ([1-9]\d{0,3}) hours (?:of|after) delivery"):
        return "complaint_time", {"complaint_hours": int(m[1])}
    if m := match(r"(missing|spoiled) items?[: ]+"
                  r"(refund the paid item price|credit the paid item price with consent|"
                  r"refer for review)"):
        issue = m[1].lower()
        outcome = {"refund": "refund", "credit": "credit", "refer": "review"}
        return issue + "_amount", {issue: outcome[m[2].lower().split()[0]]}
    if m := match(r"(?:send|post) (kitchen|office) (?:changes|updates) (?:in|to) " + CHANNEL):
        if m[1].lower() == "office":
            return "office_notify", {"office": m[2].lower()}
        return "notifications", {"ops": m[2].lower()}
    if m := match(r"(?:sign replies with|reply signature:) ([\w][\w &'-]{0,68})"):
        return "reply", {"signature": m[1]}
    return None


def validate_draft(record, run: str, order: str):
    """Rebuild decisions from their conversation and check both fingerprints."""
    try:
        mold, rows = record["mold"], record["exchanges"]
        if (not run or not order or mold["run"] != run or mold["order"] != order
                or type(mold["synthetic"]) is not bool or mold["allow_release"] is not False
                or not re.fullmatch(r"(?:0|[1-9][0-9]{0,5})(?:\.(?:0|[1-9][0-9]{0,5})){2}",
                                    mold["version"])):
            raise Fault("invalid_draft_identity")
        ids = [row["id"] for row in rows]
        pages = [page["source"] for page in mold["policy_pages"]]
        if (len(ids) > 60 or len(set(ids)) != len(ids) or len(pages) > 12
                or len(set(pages)) != len(pages)
                or any(not re.fullmatch(r"Q[0-9]{2}", ref) for ref in ids)
                or any(not re.fullmatch(r"[0-9a-f]{12}", ref) for ref in pages)):
            raise Fault("invalid_source_id")
        rebuilt = compile_mold(run=run, order=order, version=mold["version"],
                               request=mold["request"], people=mold["people"],
                               pages=mold["policy_pages"], exchanges=rows,
                               gaps=mold["gaps"], synthetic=mold["synthetic"])
        if rebuilt != mold or fingerprint(rebuilt) != fingerprint(mold):
            raise Fault("draft_integrity")
        return mold, rows
    except (TypeError, KeyError, AttributeError, ValueError):
        raise Fault("malformed_draft") from None


def interpret(record, run: str, order: str) -> Candidate:
    mold, rows = validate_draft(record, run, order)
    by_id = {r["id"]: r for r in rows}
    observations = defaultdict(list)
    problems = set()
    outside = []

    def add(topic, fields, source, text):
        for field, value in fields.items():
            observations[field].append((value, dict(source=source, topic=topic,
                                                     sha256=fingerprint(text))))

    for decision in mold["decisions"]:
        topic = decision["topic"]
        if topic not in TOPICS:
            outside.append(topic)
            continue
        if decision["status"] == "review":
            problems.add("review:" + topic)
            continue
        for ref in decision["sources"]:
            row = by_id[ref]
            if row["status"] != "answered":
                continue
            text = row["answer"]
            found = statement(text)
            if not found or found[0] != topic or status_of(text, topic) != "answered":
                problems.add("interpret:" + topic)
                continue
            add(topic, found[1], ref, text)

    for page in mold["policy_pages"]:
        text = page["text"]
        if not text.strip() or len(text) >= 4000 or SUSPICIOUS.search(text):
            problems.add("page_review")
            continue
        for index, line in enumerate(text.splitlines(), 1):
            if not line.strip():
                continue
            source = f"P{page['source']}:{index}"
            if found := statement(line):
                add(*found, source, line)
            else:
                problems.add("interpret:" + source)

    # A gap may hide a conflicting policy page or missing team.
    if set(mold["gaps"]) - {"model_ranking_unavailable"}:
        problems.add("discovery_gap")
    values, evidence = {}, {}
    for name in FIELDS:
        entries = observations[name]
        if not entries:
            problems.add("missing:" + name)
            continue
        evidence[name] = [ref for _, ref in entries]
        if len({fingerprint(v) for v, _ in entries}) != 1:
            problems.add("conflict:" + name)
            continue
        values[name] = entries[0][0]
    return Candidate(mold["version"], mold["sha256"], fingerprint(run), fingerprint(order),
                     mold["synthetic"], values, evidence, tuple(sorted(problems)), tuple(outside))
