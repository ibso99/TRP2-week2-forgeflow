"""Read an existing local Relay journal without printing keys, IDs, or conversations."""

import argparse
import json
import sqlite3
from collections import Counter
from contextlib import closing
from pathlib import Path


def audit(db, run):
    rows = db.execute("SELECT value FROM state WHERE kind='larkspur_questions' AND scope=?", (run,))
    questions = [q for row in rows for q in json.loads(row[0])]
    calls = db.execute("SELECT value FROM evidence WHERE kind='service' AND scope=?", (run,))
    asks = [r for row in calls if (r := json.loads(row[0])).get("tool") == "ask_person"]
    statuses = Counter(q.get("status") for q in questions)
    print("Question reservations", len(questions), "| answered", statuses["answered"],
          "| unclear", statuses["unclear"], "| review", statuses["review"],
          "| unconfirmed", statuses["unconfirmed"])
    print("Logged interview calls", len(asks), "| marked ok", sum(r.get("code") == "ok" for r in asks),
          "| within 100 ms of 4 seconds", sum(3900 <= r.get("elapsed_ms", -1) <= 4100 for r in asks))
    print("Saved nonempty answers", sum(bool(q.get("answer")) for q in questions))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--state", type=Path, default=Path(".runtime/relay"))
    args = parser.parse_args()
    path = (args.state / "state.sqlite3").resolve()
    if not path.is_file():
        raise SystemExit("Relay evidence unavailable. Check your project directory.")
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        audit(db, args.run_id)
