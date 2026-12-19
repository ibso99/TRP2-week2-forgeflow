"""Generate a small Python product and retain its history in a local Git repository."""

import asyncio
import json
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path
from pprint import pformat

from ..sim.gateway import Fault
from .compiler import Candidate, interpret
from .mold import fingerprint


def render(policy) -> str:
    """Only validated literal data goes into a fixed Python template."""
    data = pformat(policy.model_dump(), width=76, sort_dicts=True)
    return f'''"""Generated Larkspur rehearsal product. Requires the ForgeFlow runtime."""

from forgeflow.larkspur.desk import Desk
from forgeflow.larkspur.rules import Policy

POLICY = Policy.model_validate({data})


def build(services, lock):
    return Desk(services, POLICY, lock)
'''


def examples(policy):
    """Record boundary expectations separately from the workflow implementation."""
    limit = policy.approval_limit
    if limit is None:
        return []
    return [
        {"cents": value, "approval": value > limit or (value == limit and policy.approve_at_limit)}
        for value in (limit - 1, limit, limit + 1) if value > 0
    ]


def encode(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, indent=2) + "\n"


def artifacts(candidate: Candidate):
    policy = candidate.policy()
    source = render(policy)
    if candidate.controls is not None:
        from .field import render_field
        source = render_field(policy, candidate.controls)
    compile(source, "pantry.py", "exec")
    files = {
        "pantry.py": source,
        "policy.json": encode(policy.model_dump()),
        "sources.json": encode(candidate.report()),
        "boundaries.json": encode(examples(policy)),
    }
    files["manifest.json"] = encode({
        "format": "forgeflow.product/1", "allow_release": candidate.report()["allow_release"], "version": candidate.version,
        "mold_sha256": candidate.draft, "order_digest": candidate.order,
        "content_digests": {path: fingerprint(text) for path, text in files.items()},
    })
    return files


@dataclass(frozen=True)
class Product:
    repo: Path
    commit: str
    version: str
    reused: bool


def git(repo, *args, data=None):
    # Use an isolated identity. Do not inherit remote, signing, credential or hook settings.
    env = {"PATH": os.environ["PATH"], "GIT_CONFIG_NOSYSTEM": "1",
           "GIT_CONFIG_GLOBAL": os.devnull, "GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C"}
    try:
        result = subprocess.run(
            ["git", "-c", "user.name=ForgeFlow", "-c", "user.email=builder@forgeflow.invalid",
             "-c", "core.hooksPath=" + os.devnull, *args],
            input=data, cwd=repo, env=env, encoding="utf-8",
            capture_output=True, timeout=8, check=True,
        )
    except (OSError, subprocess.SubprocessError):
        raise Fault("product_git_failed") from None
    return result.stdout


def save_product(root: Path, candidate: Candidate, parent: str | None = None,
                 *, stage=False) -> Product:
    """Write objects before atomically moving a private branch to the new version."""
    files = artifacts(candidate)
    repo = root / "products" / (candidate.scope + ".git")
    repo.mkdir(parents=True, exist_ok=True, mode=0o700)
    if repo.is_symlink() or repo.parent.is_symlink():
        raise Fault("invalid_product_directory")
    if not (repo / "HEAD").exists():
        if any(repo.iterdir()):
            raise Fault("unexpected_product_files")
        git(repo, "init", "--bare", "--quiet", "--initial-branch=main", "--template=")
    if git(repo, "rev-parse", "--is-bare-repository").strip() != "true":
        raise Fault("invalid_product_repository")
    # A rejected change must not consume the next version on the active line.
    ref = "refs/heads/candidates/" + candidate.order if stage else "refs/heads/main"
    tip = git(repo, "for-each-ref", "--format=%(objectname)", ref).strip()
    history = tip or (parent if stage else "")
    if history:
        for commit in git(repo, "rev-list", history).splitlines():
            manifest = json.loads(git(repo, "show", commit + ":manifest.json"))
            if manifest["version"] == candidate.version or manifest["order_digest"] == candidate.order:
                result = Product(repo, commit, candidate.version, True)
                verify_product(result, candidate)
                return result
        previous = json.loads(git(repo, "show", history + ":manifest.json"))["version"]
        if tuple(map(int, candidate.version.split("."))) <= tuple(map(int, previous.split("."))):
            raise Fault("version_regression")
    if (history or None) != parent:
        raise Fault("stale_product_parent")

    entries = []
    for filename, body in sorted(files.items()):
        blob = git(repo, "hash-object", "-w", "--stdin", data=body).strip()
        entries.append(f"100644 blob {blob}\t{filename}\n")
    tree = git(repo, "mktree", data="".join(entries)).strip()
    ancestry = ["-p", history] if history else []
    commit = git(repo, "commit-tree", tree, *ancestry, "-m",
                 f"Generate Pantry {candidate.version} from {candidate.draft[:12]}").strip()
    product = Product(repo, commit, candidate.version, False)
    verify_product(product, candidate)
    git(repo, "update-ref", ref, commit, tip or "0" * len(commit))
    return product


def verify_product(product: Product, candidate: Candidate):
    """Rebuild each expected byte from the candidate before accepting a replay."""
    expected = artifacts(candidate)
    paths = git(product.repo, "ls-tree", "-r", "--name-only", product.commit).splitlines()
    if sorted(expected) != paths or product.version != candidate.version:
        raise Fault("unexpected_product")
    for filename, body in expected.items():
        if git(product.repo, "show", product.commit + ":" + filename) != body:
            raise Fault("product_content_mismatch")


async def generate(db, run, order, *, parent=None):
    """The trusted input is the stored discovery snapshot, never a caller's policy dict."""
    if (db.root / "STOP").exists():
        raise Fault("stopped")
    record = db.get(run, "larkspur_mold", order)
    if not record:
        raise Fault("missing_discovery")
    candidate = interpret(record, run, order)
    db.put(run, "pantry_analysis", order, candidate.report())
    if candidate.blockers:
        raise Fault("incomplete_policy")
    product = await asyncio.to_thread(save_product, db.root, candidate, parent)
    with db.transaction():
        db.put(run, "pantry_build", order, {
            "commit": product.commit, "version": product.version,
            "draft": candidate.draft, "allow_release": False,
        })
        db.log(run, "pantry_candidate", version=product.version, commit=product.commit,
               reused=product.reused, outside=len(candidate.outstanding))
    return product
