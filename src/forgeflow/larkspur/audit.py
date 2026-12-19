"""Independent acceptance criteria for the two fictional Pantry builds only."""

import ast
import json
import re
from pathlib import Path

from ..sim.gateway import Fault
from .generate import git
from .mold import fingerprint

# Handwritten expectations. Do not import the compiler, generator templates or example values.
VERSIONS = {
    "first": ("1.0.0", False, "Refunds and credits above €10.00 require approval in #accounts."),
    "second": ("1.1.0", True, "Refunds and credits at or above €10.00 require approval in #accounts."),
}
ANSWERS = {
    "cutoff": ("kitchen", "Changes are allowed only before the packing cutoff.", ("allow_at_cutoff",)),
    "complaint_time": ("care", "Report missing and spoiled items within 24 hours of delivery.",
                       ("complaint_hours",)),
    "notifications": ("kitchen", "Post kitchen changes in #ops.", ("ops",)),
    "office_notify": ("office", "Post office changes in #office-orders.", ("office",)),
    "reply": ("care", "Sign replies with Demo desk.", ("signature",)),
    "missing_amount": ("accounts", "Missing items: refund the paid item price.", ("missing",)),
    "spoiled_amount": ("accounts", "Spoiled items: credit the paid item price with consent.",
                       ("spoiled",)),
}
RUN = "offline-pantry-builder"


def require(condition, code):
    if not condition:
        raise Fault(code)


def expected(order):
    version, inclusive, _ = VERSIONS[order]
    return dict(version="v" + version.replace(".", "_"), approval_limit=1000,
                approve_at_limit=inclusive, allow_at_cutoff=False, complaint_hours=24,
                missing="refund", spoiled="credit", accounts="accounts", ops="ops",
                office="office-orders", signature="Demo desk")


def check_sources(order, record, report):
    version, _, approval = VERSIONS[order]
    mold, rows = record["mold"], record["exchanges"]
    raw = {k: v for k, v in mold.items() if k != "sha256"}
    require(fingerprint(raw) == mold["sha256"] == report["mold_sha256"]
            and fingerprint(rows) == mold["conversation_sha256"], "altered_interview")
    require(mold["order"] == order and mold["run"] == RUN and mold["version"] == version
            and mold["synthetic"] is True and mold["allow_release"] is False
            and report["order_digest"] == fingerprint(order) and report["scope"] == fingerprint(RUN)
            and report["version"] == version and report["synthetic"] is True
            and report["allow_release"] is False and not report["blockers"]
            and not mold["gaps"], "invalid_review_scope")
    require(len(mold["policy_pages"]) == 1 and mold["policy_pages"][0]["text"] == approval,
            "policy_page_changed")
    topics = dict(ANSWERS, approval=("accounts", approval,
                                  ("accounts", "approval_limit", "approve_at_limit")))
    require(len({r["id"] for r in rows}) == len(rows)
            and {r["topic"] for r in rows if r["status"] == "answered"} == set(topics),
            "unexpected_interview")
    evidence = {}
    for topic, (role, answer, fields) in topics.items():
        selected = [r for r in rows if r["topic"] == topic and r["status"] == "answered"]
        require(len(selected) == 1 and selected[0]["role"] == role
                and selected[0]["answer"] == answer, "unverified_claim")
        refs = [selected[0]["id"]]
        if topic == "approval":
            refs.append("P" + mold["policy_pages"][0]["source"] + ":1")
        for field in fields:
            evidence[field] = [dict(source=ref, topic=topic, sha256=fingerprint(answer))
                               for ref in refs]
    require(report["evidence"] == evidence, "source_disagreement")
    excluded = {d["topic"] for d in mold["decisions"]} - set(topics)
    require(len(excluded) == 36 and set(report["outside_compiler"]) == excluded
            and set(mold["unresolved"]) == excluded, "missing_review_topics")


def load_factory(source: str, policy: dict):
    """Allow only the exact imports, literal policy and two-argument desk constructor."""
    spec = f'''"""Generated Larkspur rehearsal product. Requires the ForgeFlow runtime."""
from forgeflow.larkspur.desk import Desk
from forgeflow.larkspur.rules import Policy
POLICY = Policy.model_validate({dict(sorted(policy.items()))!r})
def build(services, lock):
    return Desk(services, POLICY, lock)
'''
    try:
        tree = ast.parse(source)
    except SyntaxError:
        raise Fault("invalid_module") from None
    require(ast.dump(tree) == ast.dump(ast.parse(spec)), "unexpected_module")
    # Only the independently specified, structurally identical template is executed.
    namespace = {}
    exec(compile(spec, "checked_pantry.py", "exec"), namespace)
    return namespace["build"]


def check_files(order, record, files):
    version, inclusive, _ = VERSIONS[order]
    manifest = json.loads(files["manifest.json"])
    report = json.loads(files["sources.json"])
    check_sources(order, record, report)
    require(manifest["version"] == version and manifest["allow_release"] is False
            and manifest["order_digest"] == fingerprint(order)
            and manifest["mold_sha256"] == report["mold_sha256"], "wrong_manifest")
    digests = {name: fingerprint(body) for name, body in files.items() if name != "manifest.json"}
    require(digests == manifest["content_digests"], "content_disagreement")
    policy = expected(order)
    values = {k: v for k, v in policy.items() if k != "version"}
    require(fingerprint(json.loads(files["policy.json"])) == fingerprint(policy)
            and fingerprint(report["values"]) == fingerprint(values), "wrong_policy")
    cases = [dict(cents=999, approval=False), dict(cents=1000, approval=inclusive),
             dict(cents=1001, approval=True)]
    require(fingerprint(json.loads(files["boundaries.json"])) == fingerprint(cases),
            "wrong_boundaries")
    return load_factory(files["pantry.py"], policy)


def read_files(repo: Path, commit: str):
    require(re.fullmatch(r"[0-9a-f]{40}(?:[0-9a-f]{24})?", commit), "invalid_commit")
    names = git(repo, "ls-tree", "-r", "--name-only", commit).splitlines()
    require(names == ["boundaries.json", "manifest.json", "pantry.py", "policy.json", "sources.json"],
            "unexpected_files")
    return {name: git(repo, "show", commit + ":" + name) for name in names}


def inspect_builds(db):
    repo = db.root / "products" / (fingerprint(RUN) + ".git")
    require(repo.is_dir() and not repo.is_symlink() and not repo.parent.is_symlink(),
            "missing_local_product")
    commits, factories = [], []
    for order in VERSIONS:
        record = db.get(RUN, "larkspur_mold", order)
        build = db.get(RUN, "pantry_build", order)
        require(record and build and build["allow_release"] is False
                and build["draft"] == record["mold"]["sha256"]
                and build["version"] == VERSIONS[order][0], "missing_build")
        commits.append(build["commit"])
        factories.append(check_files(order, record, read_files(repo, build["commit"])))
    require(git(repo, "rev-list", "--reverse", "refs/heads/main").splitlines() == commits,
            "unexpected_product_history")
    return commits, factories
