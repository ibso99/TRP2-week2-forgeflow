"""Check the Phase 18 references and optional local receipt without network access."""

import argparse
import asyncio
import hashlib
import json
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
BASE = "1066e43e98b87b0f47ac8de3e03e36a18d61da89"
HELPER_SHA = "34f2d13539e7e486279d28fde64bb9f993d411d68e4ef46edf16f1b8b15ec298"


def require(ok, message):
    if not ok:
        raise SystemExit(message)


def expected_record():
    helper = HERE / "forgeflow_phase18.py"
    require(hashlib.sha256(helper.read_bytes()).hexdigest() == HELPER_SHA,
            "Rehearsal script differs from the recorded version.")
    sys.path.insert(0, str(HERE))
    from forgeflow_phase18 import LOGIN, NAMES, VERSION, examples

    report = (HERE.parent / "verification/phase18.md").read_text(encoding="utf-8")
    run = "phase18-synthetic-" + BASE[:12]
    require("/commit/" + BASE in report and report.count("\nVerified ") == 2,
            "Check the baseline or the number of terminal references.")
    products = []
    sources = asyncio.run(examples())
    require(set(sources) == {"halden", "larkspur"}, "Missing synthetic example.")
    for mode, source in sources.items():
        repo = LOGIN + "/forgeflow-" + NAMES[mode]
        match = re.search(rf"^Verified {re.escape(repo)} issue 1 commit ([a-f0-9]{{40}})$",
                          report, re.MULTILINE)
        require(match, f"Missing terminal reference for {mode}.")
        sha = match.group(1)
        url = "https://github.com/" + repo
        digest = hashlib.sha256(source.encode()).hexdigest()
        require(f"({url}/issues/1)" in report and f"({url}/commit/{sha})" in report
                and digest in report, f"Check links and regenerated source for {mode}.")
        label = hashlib.sha256(("synthetic-" + mode).encode()).hexdigest()[:24]
        products.append(dict(product=mode, repository=repo, private=True, issue=1,
                             commit=sha, version=VERSION, file=f"releases/{run}/{label}.py",
                             replay_matched=True, source_sha256=digest))
    return dict(test="GitHub archive rehearsal", synthetic=True, sim_hours=False,
                harness_commit=BASE, run=run, bot=LOGIN, products=products)


def check_receipt(path, expected):
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
        stamp = datetime.fromisoformat(record.pop("verified_utc"))
    except (OSError, ValueError, TypeError, AttributeError, KeyError):
        raise SystemExit("Cannot read the private receipt or its UTC timestamp.") from None
    require(stamp.utcoffset() == timedelta(0), "Receipt timestamp must be UTC.")
    require(json.dumps(record, sort_keys=True) == json.dumps(expected, sort_keys=True),
            "Receipt mismatch. Review the original record locally.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--receipt", type=Path, help="Private JSON from the original Mac")
    args = parser.parse_args()
    expected = expected_record()
    print("Both references and regenerated source hashes agree. No network calls.")
    if args.receipt:
        check_receipt(args.receipt, expected)
        print("Private receipt matches both products and the original harness baseline.")
    else:
        print("Private receipt not checked.")
