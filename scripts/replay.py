"""Check the ten published outcomes through the installed JSON-lines command."""

import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
EXPECTED = [
    ("refund", 17200, "solved"), ("refund", 41200, "pending_approval"),
    ("offer", 15200, "waiting_on_customer"), ("replacement", 0, "solved"),
    ("decline", 0, "solved"), ("identify", 0, "waiting_on_customer"),
    ("credit", 8200, "solved"), ("handoff", 0, "with_person"),
    ("refund", 4343, "solved"), ("handoff", 0, "with_person"),
]


def main() -> None:
    cases = (ROOT / "examples" / "halden.jsonl").read_text()
    with TemporaryDirectory() as tmp:
        command = [sys.executable, "-m", "forgeflow.halden.cli", "run",
                   "--db", str(Path(tmp) / "run.sqlite3")]
        result = subprocess.run(command, input=cases, capture_output=True, text=True, check=True)
        rows = [json.loads(line) for line in result.stdout.splitlines()]
    print("Case  Action        Cents  Ticket state           Policy clauses")
    for number, (row, expected) in enumerate(zip(rows, EXPECTED, strict=True), 1):
        decision = row["decision"]
        actual = decision["action"], decision["amount_cents"], row["ticket_status"]
        if actual != expected or decision["ticket_id"] != f"E{number}":
            raise SystemExit(f"E{number} expected {expected}, received {actual}")
        action, amount, status = actual
        print(f"E{number:<4} {action:<12} {amount:>6}  {status:<22} {','.join(decision['clauses'])}")
    print("All ten published initial decisions passed in a temporary local shift.")


if __name__ == "__main__":
    main()
