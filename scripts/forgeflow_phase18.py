"""Check ForgeFlow locally. --apply runs a synthetic archive rehearsal on GitHub only."""

import argparse
import asyncio
import base64
import getpass
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import warnings
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

import httpx

from forgeflow.larkspur.build_demo import Interview, RUN, exercise, snapshot
from forgeflow.larkspur.generate import generate, git
from forgeflow.sim.gateway import Fault
from forgeflow.sim.journal import Journal
from forgeflow.sim.product_repo import API, MARK, NAMES, ProductBot, release_source
from forgeflow.sim.products import Build
from forgeflow.sim.release_gate import examine

LOGIN = "forgeflow-ibsa-bot"
TREE = "d150c777c73143a5ef48a634f7f4fdf3f6a585e8"
VERSION = "1.0.0"


def require(ok, code):
    if not ok:
        raise Fault(code)


def revision():
    def read(*args):
        return subprocess.check_output(["git", *args], text=True).strip()

    require(read("rev-parse", "HEAD^{tree}") == TREE, "unexpected_harness_tree")
    require(not read("status", "--porcelain", "--untracked-files=no"), "tracked_files_modified")
    import forgeflow.sim.product_repo as module

    require(Path(module.__file__).resolve() == Path("src/forgeflow/sim/product_repo.py").resolve(),
            "install_this_checkout_with_pip_editable")
    return read("rev-parse", "HEAD")


async def examples():
    with tempfile.TemporaryDirectory() as tmp, closing(Journal(Path(tmp))) as db:
        build = Build("Halden", "", "", VERSION, False, "synthetic-halden")
        examine("halden", db, RUN, build)
        halden = release_source("halden", db, RUN, build)
        compile(halden, "halden.py", "exec")
        await snapshot(db, "first", VERSION, Interview(db))
        product = await generate(db, RUN, "first")
        require(await exercise(db, "first", product) == ("settling", 1), "pantry_example_failed")
        pantry = git(product.repo, "show", product.commit + ":pantry.py")
        return {"halden": halden, "larkspur": pantry}


async def verify(bot, mode, source, run, rev):
    order = "synthetic-" + mode
    args = (mode, run, order, VERSION, rev, source)
    receipt = await bot.archive(*args)
    require(receipt == await bot.archive(*args), "replay_changed_receipt")
    number = receipt["issue"]
    sha = receipt["commit"]
    repo = LOGIN + "/forgeflow-" + NAMES[mode]
    path = "/repos/" + repo
    headers = {"Authorization": "Bearer " + bot.token, "Accept": "application/vnd.github+json"}
    async with httpx.AsyncClient(base_url=API, headers=headers, timeout=20,
                                 trust_env=False, follow_redirects=False) as client:
        async def read(suffix):
            result = await client.get(path + suffix)
            result.raise_for_status()
            return result.json()

        info = await read("")
        require(info["private"] is True and info["owner"]["login"].lower() == LOGIN
                and info["description"] == MARK, "repository_mismatch")
        issue = await read(f"/issues/{number}")
        commit = await read("/commits/" + sha)
        blob = await read("/contents/" + receipt["file"] + "?ref=" + sha)
        require(issue["user"]["id"] == info["owner"]["id"] and run in issue["title"],
                "issue_attribution_mismatch")
        require((commit.get("author") or {}).get("id") == info["owner"]["id"]
                and commit["sha"] == sha and f"(#{number})" in commit["commit"]["message"]
                and run in commit["commit"]["message"], "commit_attribution_mismatch")
        require(base64.b64decode(blob["content"]) == source.encode(), "source_mismatch")
    return dict(product=mode, repository=repo, private=True, issue=number, commit=sha,
                version=VERSION, file=receipt["file"], replay_matched=True,
                source_sha256=hashlib.sha256(source.encode()).hexdigest())


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true",
                        help="Create or reuse two private bot repos, one issue and one file per repo")
    args = parser.parse_args()
    rev = revision()
    sources = await examples()
    print("Offline checks passed for Halden and Pantry. No Sim Hours traffic.")
    if not args.apply:
        print("No GitHub requests. Run with --apply for the private GitHub rehearsal.")
        return
    require(sys.stdin.isatty(), "interactive_terminal_required")
    print("GitHub rehearsal for", LOGIN)
    print("Creates or reuses private forgeflow-halden-trail and forgeflow-larkspur-pantry.")
    print("Each gets one synthetic issue and one versioned Python file. Ctrl+C cancels.")
    warnings.simplefilter("error", getpass.GetPassWarning)
    token = getpass.getpass("Paste the bot's fine-grained token (hidden): ").strip()
    require(token.startswith("github_pat_") and token.isascii()
            and not any(c.isspace() for c in token), "expected_fine_grained_token")
    bot = ProductBot(LOGIN, token)
    run = "phase18-synthetic-" + rev[:12]
    records = []
    for mode, source in sources.items():
        row = await verify(bot, mode, source, run, rev)
        records.append(row)
        print("Verified", row["repository"], "issue", row["issue"], "commit", row["commit"])
    data = dict(test="GitHub archive rehearsal", synthetic=True, sim_hours=False,
                harness_commit=rev, run=run, bot=LOGIN, products=records,
                verified_utc=datetime.now(timezone.utc).isoformat())
    dest = Path(".runtime/phase18")
    dest.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=dest, suffix=".json", delete=False) as f:
        json.dump(data, f, indent=2)
        f.write("\n")
    result = dest / "github-rehearsal.json"
    os.replace(f.name, result)
    print("Receipt saved to", result)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, EOFError):
        sys.exit("Stopped. Rerun the same command to verify any partial writes.")
    except httpx.HTTPStatusError as err:
        sys.exit(f"GitHub read failed (HTTP {err.response.status_code}).")
    except Fault as err:
        sys.exit(f"Stopped: {err}. Check the bot login, permissions and checkout.")
    except Exception as err:
        sys.exit(f"Stopped: {type(err).__name__}. Check the setup and retry.")
