"""Run regression tests against intentionally faulty copies in temporary directories."""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MUTATIONS = [
    ("late on day 30", "policy", "late = days > window", "late = days >= window"),
    ("approve at limit", "policy", "amount > limit", "amount >= limit"),
    ("ignore prior refunds", "policy", "item.paid_cents - item.prior_cents", "item.paid_cents"),
    ("charge label per item", "policy", "item_total - label", "item_total - label * len(ticket.items)"),
    ("drop holiday bonus", "policy", "base + bonus + shipping", "base + shipping"),
    ("gift receives cash", "policy", 'if ticket.gift_recipient:\n        clauses.append("R8")',
     'if False:\n        clauses.append("R8")'),
    ("ignore legal threat", "policy", "ticket.legal or ", ""),
    ("pay on denial", "desk", "if event.approved:", "if True:"),
    ("repeat approval", "desk", "if not decided:", "if True:"),
    ("discard world result", "sim/responses", 'WRAPPERS = ("result", ', 'WRAPPERS = ('),
    ("trust stale return count", "sim/shift", 'if await return_count(self.svc, case["customer"]) > 3:', "if False:"),
    ("ignore nested rejection", "sim/responses", "_check(nested)", "pass"),
    ("force gift condition question", "policy", "None in conditions and not gift_request", "None in conditions"),
    ("refund retained kit part", "sim/intake", "if re.search(keep, text[:match.start()], re.I):", "if False:"),
    ("ignore receipt mismatch", "sim/shift", 'raise Fault("receipt_mismatch")', "pass"),
    ("close after first settlement", "sim/shift", 'set(case["pending"]) == set(case["settled"])',
     'bool(case["settled"])'),
]


RUN3_MUTATIONS = [
    ("stop after six reads", "sim/gateway", "attempts = 4 if pantry else 12", "attempts = 4 if pantry else 6"),
    ("miss nested stock code", "sim/responses",
     'if operation == "payments_replacement" and _stock_failure', 'if False and _stock_failure'),
    ("let damage imply injury", "sim/intent",
     'if basic.fault in {"defect", "damaged"} and not re.search(', 'if False and not re.search('),
    ("mix handbook and interview evidence", "sim/discovery",
     "interview_mentions=sorted(interview_mentions)", "interview_mentions=sorted(page_mentions)"),
]


PHASE7_MUTATIONS = [
    ("trust mismatched release", "sim/publish",
     'receipt.get("product_id", self.product) != self.product', "False"),
    ("accept invalid cost", "sim/openrouter",
     'if not number.is_finite() or number < 0:', 'if False:'),
    ("ignore budget", "sim/openrouter",
     "if self._charge(run, reserve) > self.limit:", "if False:"),
    ("skip calendar validation", "larkspur/contract",
     "date.fromisocalendar(int(week[:4]), int(week[-2:]), 1)", "pass"),
    ("lose packing report replay", "sim/factory",
     'previous = self.db.get(self.run, "first_delivery", work)', 'previous = None'),
]


PHASE8_MUTATIONS = [
    ("question overrun", "larkspur/discovery", "MAX_QUESTIONS = 60", "MAX_QUESTIONS = 61"),
    ("trust an ambiguous approval", "larkspur/discovery",
     'if topic == "approval" and not re.search(', 'if False and not re.search('),
    ("treat conflicting replies as agreement", "larkspur/mold",
     'elif len(values) == 1:', 'elif len(values) >= 1:'),
    ("open the release gate from a draft", "larkspur/mold",
     '"allow_release": False', '"allow_release": True'),
]


PHASE9_MUTATIONS = [
    ("ignore meal hazards", "larkspur/rules", "return avoid.isdisjoint(hazards)", "return True"),
    ("allow changes at cutoff", "larkspur/rules", "return now < limit", "return now <= limit"),
    ("approve at wrong boundary", "larkspur/rules",
     "amount > policy.approval_limit", "amount >= policy.approval_limit"),
    ("skip balance recheck", "larkspur/desk", 'if current != case["balance"]:', 'if False:'),
    ("pay on rejected approval", "larkspur/desk",
     'stage="pay" if decision == "approved" else "deny"', 'stage="pay"'),
]


PHASE10_MUTATIONS = [
    ("discard the inclusive boundary", "larkspur/compiler",
     "inclusive = boundary.lower() in", "inclusive = False and boundary.lower() in"),
    ("trust a modified interview", "larkspur/compiler",
     "if rebuilt != mold or fingerprint(rebuilt) != fingerprint(mold):", "if False:"),
    ("ignore contradictory sources", "larkspur/compiler",
     "if len({fingerprint(v) for v, _ in entries}) != 1:", "if False:"),
    ("reuse a version with new contents", "larkspur/generate",
     "verify_product(result, candidate)", "pass"),
    ("accept invented model quotes", "larkspur/interpretation",
     'source["answer"] != idea.quote', 'False'),
]


PHASE11_MUTATIONS = [
    ("approve an edited ticket", "larkspur/desk",
     'fingerprint(ticket_text(raw)) != case["text_hash"]', 'False'),
    ("ignore a changed order", "larkspur/desk",
     'return fingerprint(current.model_dump()) == case["order_hash"]', "return True"),
    ("trust rewritten boundaries", "larkspur/audit",
     'fingerprint(json.loads(files["boundaries.json"])) == fingerprint(cases)', 'True'),
    ("drop source verification", "larkspur/audit",
     'report["evidence"] == evidence', 'True'),
    ("ignore appended code", "larkspur/audit",
     'ast.dump(tree) == ast.dump(ast.parse(spec))', 'True'),
]


PHASE12_MUTATIONS = [
    ("discard early webhooks", "larkspur/adapter", "pending[stamp] = record", "pass"),
    ("reuse changed delivery", "larkspur/adapter",
     'if db.get(run, "pantry_request", item, digest) != digest:', 'if False:'),
    ("ignore unfamiliar change lines", "larkspur/adapter",
     'raise Fault("unsupported_change")', 'continue'),
    ("allow conflicting service records", "larkspur/services",
     'raise Fault("conflicting_service_record")', 'pass'),
    ("ignore the cutoff week", "larkspur/services",
     'raise Fault("wrong_cutoff_week")', 'pass'),
]


def run(source: Path, pattern: str) -> subprocess.CompletedProcess:
    env = dict(os.environ, PYTHONPATH=str(source), PYTHONDONTWRITEBYTECODE="1")
    return subprocess.run(
        [sys.executable, "-m", "unittest", "discover", "-s", str(ROOT / "tests"),
         "-p", pattern],
        cwd=source.parent, capture_output=True, text=True, env=env, timeout=30,
    )


def main() -> None:
    report = []
    for pattern in ("test_halden*.py", "test_phase5_examples.py", "test_phase6.py",
                    "test_phase7*.py", "test_phase8.py", "test_phase9.py", "test_phase10.py", "test_phase11.py", "test_phase12.py"):
        baseline = run(ROOT / "src", pattern)
        if baseline.returncode:
            raise SystemExit(baseline.stderr)
    mutations = (MUTATIONS + RUN3_MUTATIONS + PHASE7_MUTATIONS + PHASE8_MUTATIONS
                 + PHASE9_MUTATIONS + PHASE10_MUTATIONS + PHASE11_MUTATIONS + PHASE12_MUTATIONS)
    for mutation in mutations:
        name, module, old, bad = mutation
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "src"
            shutil.copytree(ROOT / "src" / "forgeflow", source / "forgeflow",
                            ignore=shutil.ignore_patterns("__pycache__"))
            relative = module if "/" in module else f"halden/{module}"
            path = source / "forgeflow" / f"{relative}.py"
            code = path.read_text()
            if code.count(old) != 1:
                raise SystemExit(f"Review mutation target for {name}")
            path.write_text(code.replace(old, bad))
            phase5 = module.startswith("sim/") or "gift_request" in old
            pattern = "test_phase5_examples.py" if phase5 else "test_halden*.py"
            if mutation in PHASE12_MUTATIONS:
                pattern = "test_phase12.py"
            if mutation in PHASE11_MUTATIONS:
                pattern = "test_phase11.py"
            if mutation in PHASE10_MUTATIONS:
                pattern = "test_phase10.py"
            if mutation in PHASE9_MUTATIONS:
                pattern = "test_phase9.py"
            if mutation in PHASE8_MUTATIONS:
                pattern = "test_phase8.py"
            if mutation in PHASE7_MUTATIONS:
                pattern = "test_phase7*.py"
            result = run(source, "test_phase6.py" if mutation in RUN3_MUTATIONS else pattern)
            failures = re.findall(r"^(FAIL|ERROR): (test_\w+)", result.stderr, re.MULTILINE)
            caught = result.returncode == 1 and bool(failures)
            report.append({"fault": name, "detected": caught, "tests": failures})
    print(json.dumps(report, indent=2))
    if not all(row["detected"] for row in report):
        raise SystemExit("A fault survived or the mutation test did not run correctly")


if __name__ == "__main__":
    main()
