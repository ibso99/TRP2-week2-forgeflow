"""Compile a reviewable, versioned specification from interview evidence."""

import hashlib
import json
from pathlib import Path

from ..sim.journal import key
from .questions import QUESTIONS


def fingerprint(value):
    canonical = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def compile_mold(*, run, order, version, request, people, pages, exchanges, gaps, synthetic):
    decisions = []
    for role, topics in QUESTIONS.items():
        for topic in topics:
            related = [r for r in exchanges if r["topic"] == topic and r["role"] == role]
            usable = [r for r in related if r["status"] == "answered"]
            values = {r["answer"].casefold() for r in usable}
            if any(r["status"] == "review" for r in related):
                status = "review"
                statement = None
                reason = "An answer needs manual review before it can be interpreted."
            elif len(values) == 1:
                status = "reported"
                statement = usable[0]["answer"]
                reason = f"The {role} contact answered this specific question."
            else:
                status = "review" if values else "unknown"
                statement = None
                reason = "Different answers require reconciliation." if values else "No clear reply."
            decisions.append({
                "topic": topic, "role": role, "status": status, "statement": statement,
                "reason": reason, "sources": [r["id"] for r in related],
            })
    unresolved = [r["topic"] for r in decisions if r["status"] != "reported"]
    mold = {
        "format": "forgeflow.mold/1", "client": "Larkspur Pantry", "run": run,
        "order": order, "version": version, "request": request, "synthetic": synthetic,
        "status": "draft", "allow_release": False,
        "people": sorted(people), "policy_pages": pages,
        "decisions": decisions, "unresolved": unresolved, "gaps": sorted(set(gaps)),
        "defaults": [{
            "default": True, "action": "hold_for_review",
            "reason": "Unverified requirements cannot authorize a change, payment or food substitution.",
        }],
        "services": ["helpdesk", "orders", "subscription", "payments", "teamchat", "kitchen", "policy"],
        "conversation_sha256": fingerprint(exchanges),
    }
    mold["sha256"] = fingerprint(mold)
    return mold


def export_draft(journal, run: str, order: str) -> Path:
    record = journal.get(run, "larkspur_mold", order)
    if not record:
        raise ValueError("No saved discovery draft")
    mold = record["mold"]
    folder = journal.root / "discovery" / key(run, order)[:16] / mold["sha256"][:16]
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    for name, data in (("mold.json", mold), ("conversations.json", record["exchanges"])):
        path = folder / name
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        path.chmod(0o600)
    return folder
