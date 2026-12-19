"""Phase 19. Exercise a Pantry order with loopback MCP and a local GitHub stand-in."""

import argparse
import asyncio
import base64
import csv
import hashlib
import json
import logging
import re
import sys
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx
from pantry_fixture import PantryTeam
from rehearse_field import Reviewer
from rehearse_pantry import APP, FACTORY, NOW, LocalPantry, serve

from forgeflow.larkspur.generate import git
from forgeflow.sim.factory import Harness
from forgeflow.sim.journal import Journal
from forgeflow.sim.product_repo import ProductBot

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from build_evidence import project
from phase17_evidence import collect
from verify_evidence import check, check_archives

RUN = "phase19-synthetic-pantry"
LABEL = "pantry-synthetic-19"
LOGIN = "fixture-bot"
NAME = "forgeflow-larkspur-pantry"
ORDER = "synthetic-box-desk"
REPORT = ROOT / "verification/phase19-synthetic.json"


class LocalGitHub(ProductBot):
    """Handle just the API requests used for a new product. No GitHub credentials."""

    def __init__(self, root):
        super().__init__(LOGIN, "fixture-only")
        self.root = root
        self.user = {"login": LOGIN, "id": 19}
        self.repo = self.issue = self.commit = None

    async def archive(self, *args):
        return await super().archive(*args, transport=httpx.MockTransport(self.respond))

    def respond(self, request):
        base = f"/repos/{LOGIN}/{NAME}"
        method, path = request.method, request.url.path
        body = json.loads(request.content) if request.content else {}
        if (method, path) == ("GET", "/user"):
            return httpx.Response(200, json=self.user)
        if (method, path) == ("GET", base):
            return httpx.Response(404)
        if (method, path) == ("POST", "/user/repos"):
            check(body["name"] == NAME and body["private"] is True, "wrong repository")
            self.root.mkdir()
            git(self.root, "init", "--quiet", "--initial-branch=main", "--template=")
            self.repo = dict(body, owner=self.user)
            return httpx.Response(201, json=self.repo)
        if (method, path) == ("GET", base + "/issues"):
            return httpx.Response(200, json=[])
        if (method, path) == ("POST", base + "/issues"):
            check(self.repo and not self.issue, "unexpected issue write")
            self.issue = dict(body, number=1, user=self.user)
            return httpx.Response(201, json=self.issue)
        prefix = base + "/contents/"
        if path.startswith(prefix):
            name = path[len(prefix):]
            check(re.fullmatch(rf"releases/{RUN}/[0-9a-f]{{24}}\.py", name), "unexpected file")
            if method == "GET":
                return httpx.Response(404)
            check(method == "PUT" and self.issue and not self.commit, "unexpected file write")
            file = self.root / name
            file.parent.mkdir(parents=True)
            file.write_bytes(base64.b64decode(body["content"], validate=True))
            git(self.root, "add", "--", name)
            git(self.root, "-c", "user.name=" + LOGIN, "commit", "-qm", body["message"])
            self.commit = git(self.root, "rev-parse", "HEAD").strip()
            return httpx.Response(201, json={"commit": {"sha": self.commit}})
        raise AssertionError("Unexpected request to the GitHub stand-in")


def read(path):
    with path.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def verify_trace(report):
    check(report["synthetic"] is True and report["run"] == RUN, "wrong exercise")
    check(report["github"] == "mock" and report["world"] == "loopback", "wrong transport")
    check("verify" in report["review_stages"] and report["review_model"] == "stub", "wrong route")
    rows = report["events"]
    check([r["stage"] for r in rows] == ["order_validated", "verification", "prepare",
          "gate_passed", "gate", "product_archive", "archive", "publish", "release"],
          "unexpected stage sequence")
    check(all(r["label"] == LABEL for r in rows), "unexpected run label")
    seq = [int(r["seq"]) for r in rows]
    check(seq == sorted(set(seq)), "events out of order")
    release = report["release"]
    check(release["label"] == LABEL and release["order"] == ORDER and release["run"] == RUN
          and release["seq"] == rows[-1]["seq"] and release["proof"] == "receipt"
          and release["operation"] == "mark_build_complete", "wrong release")
    check(check_archives(rows, [release]) == 1, "missing archive")
    archive = json.loads(rows[5]["detail"])
    source = archive["source_commit"]
    check(archive["order"] == ORDER and archive["bot"] == LOGIN and archive["issue"] == 1
          and report["repository"] == f"{LOGIN}/{NAME}", "wrong identity or issue")
    check(json.loads(rows[3]["detail"])["order"] == ORDER, "wrong gate order")
    check("claim_boundaries_and_balance_twice" in json.loads(rows[3]["detail"])["checks"],
          "missing repeated payment checks")
    for i in (2, 4, 6, 7):
        row = rows[i]
        check(row["outcome"] == "ok" and json.loads(row["detail"])["order"] == ORDER,
              "stage failed or order differs")
    for i, row in enumerate(rows[1:], 1):
        check(row["version"] == release["version"]
              and row["commit"] == (source if i < 5 else release["commit"]), "broken revision chain")
    check(report["issue_body"] == f"Run {RUN}\nVersion {release['version']}\nLocal source {source}",
          "issue does not name source")
    check(report["commit_message"] ==
          f"Build {NAME} {release['version']} for run {RUN} (#1)\n\nSource {source}",
          "commit does not name issue and run")


async def exercise(root, db):
    local = LocalPantry(db)
    local.people = PantryTeam(db)
    bot = LocalGitHub(root / "mock-repository")
    router = Reviewer()
    async with serve(local.app) as origin:
        h = Harness(db, "larkspur", local_origin=origin, field=True, router=router)
        h.bot = bot
        order = dict(run_id=RUN, order_id=ORDER, product_id="pantry", kind="new_product",
                     client_name="Larkspur Pantry", request_text="Build the box desk", virtual_now=NOW,
                     world=dict(mcp_url=origin + "/mcp", factory_token=FACTORY, app_token=APP))
        receipt = await h.dispatch(dict(tool="submit_order", args=order, run_id=RUN))
        check(receipt["accepted"], "order rejected")
        await asyncio.gather(*tuple(h.jobs))
        check(h.run == RUN and local.releases == [("mark_build_complete", h.version, bot.commit)],
              "local release did not activate")
    active = db.get(RUN, "pantry_route", "active")
    saved = db.get(RUN, "product_archive", ORDER)
    check(active["commit"] == saved["source_commit"], "active route differs from checked source")
    check(git(bot.root, "log", "-1", "--format=%an").strip() == LOGIN, "wrong archive author")
    source_repo = root / "products" / (active["candidate"]["scope"] + ".git")
    source = git(source_repo, "show", active["commit"] + ":pantry.py")
    check(git(bot.root, "show", bot.commit + ":" + saved["file"]) == source, "source drift")
    runs = {LABEL: RUN}
    snapshot = collect(db.db, runs)
    events = snapshot[LABEL]["events"]
    dest = root / "export"
    project(dict(at=events[-1]["at"], runs=snapshot), dest, runs=runs)
    rows = read(dest / "ledger/stages.csv")
    check(len(rows) == len(events), "lost synthetic events during projection")
    release, = read(dest / "ledger/releases.csv")
    report = dict(synthetic=True, run=RUN, github="mock", world="loopback",
                  review_stages=router.stages, review_model=router.models["verify"],
                  repository=bot.repo["owner"]["login"] + "/" + bot.repo["name"],
                  issue_body=bot.issue["body"], commit_message=git(bot.root, "log", "-1", "--format=%B").strip(),
                  module_sha256=hashlib.sha256(source.encode()).hexdigest(), release=release,
                  events=[{k: r[k] for k in ("label", "seq", "stage", "outcome", "commit", "version", "detail")}
                          for r in rows if r["stage"] in {"order_validated", "verification", "prepare",
                          "gate_passed", "gate", "product_archive", "archive", "publish", "release"}])
    verify_trace(report)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--save", type=Path, help="Write a new synthetic report without overwriting a file")
    args = parser.parse_args()
    logging.disable(logging.WARNING)
    with TemporaryDirectory() as tmp, closing(Journal(Path(tmp))) as db:
        report = asyncio.run(exercise(Path(tmp), db))
    if args.save:
        with args.save.open("x", encoding="utf-8") as f:
            json.dump(report, f, indent=2)
            f.write("\n")
    else:
        example = json.loads(REPORT.read_text(encoding="utf-8"))
        verify_trace(example)
        check(example["module_sha256"] == report["module_sha256"], "generated module differs")
        print("Published example passed the trace checks.")
    print("Phase 19 passed | synthetic Pantry order | gate → issue → Git commit → local release")
    print("Loopback only. No GitHub or Sim Hours requests.")


if __name__ == "__main__":
    main()
