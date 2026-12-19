"""Read local Pantry totals. Never display messages, participant identifiers or raw requests."""

import argparse
import json
import re
import sqlite3
from collections import Counter
from contextlib import closing
from pathlib import Path


def code(value):
    return value if isinstance(value, str) and re.fullmatch(r"[a-z0-9_]{1,64}", value) else "unknown"


def inspect(db, run):
    rows = db.execute("SELECT kind,value FROM state WHERE scope=? AND kind IN "
                      "('box_case','lifecycle','pantry_queue','ticket_failed')", (run,))
    states, holds, actions, calls = (Counter() for _ in range(4))
    pending = failed = stopped = 0
    for kind, data in rows:
        if kind == "box_case":
            case = json.loads(data)
            states[code(case.get("stage"))] += 1
            actions[code(case.get("action"))] += 1
            if case.get("reason"):
                holds[code(case["reason"])] += 1
        elif kind == "pantry_queue":
            pending += 1
        elif kind == "ticket_failed":
            failed += 1
        elif kind == "lifecycle":
            stopped += 1
    builds, released, held, shapes = [], [], {}, {}
    events = db.execute("SELECT kind,value FROM evidence WHERE scope=? ORDER BY seq", (run,))
    for kind, data in events:
        d = json.loads(data)
        if kind == "service":
            calls[code(d["tool"]) + "/" + code(d["code"])] += 1
        elif kind == "build_failed":
            builds.append(code(d.get("code")))
        elif kind == "release" and re.fullmatch(r"\d+\.\d+\.\d+", str(d.get("version"))):
            released.append(d["version"])
        elif kind == "requirements":
            held = {code(k):code(v) for k,v in d.get("review", {}).items() if v != "covered"}
        elif kind == "record_shape":
            shapes[code(d["operation"])] = {code(k):code(v) for k,v in d["fields"].items()}
    if not (states or calls or builds or released or pending or failed):
        raise SystemExit("No matching evidence found.")
    return dict(stopped=bool(stopped), queued=pending, failed_jobs=failed, states=dict(states),
                actions=dict(actions), holds=dict(holds), releases=released, build_errors=builds,
                review_holds=held, calls=dict(calls), record_types=shapes)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", required=True)
    opts = parser.parse_args()
    path = Path(".runtime/relay/state.sqlite3").resolve()
    if not path.is_file():
        raise SystemExit("Run from the ForgeFlow checkout with local evidence.")
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        print(json.dumps(inspect(db, opts.run_id), indent=2))


if __name__ == "__main__":
    main()
