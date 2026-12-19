#!/usr/bin/env bash
# The full offline check only uses temporary databases and loopback servers.
set -euo pipefail
cd "$(dirname "$0")/.."
unset FORGEFLOW_USE_GROQ GROQ_API_KEY SIMHOURS_RELAY_KEY SIMHOURS_REGISTRATION_SECRET
python_bin=.venv/bin/python
"$python_bin" -m pip check
"$python_bin" - <<'PY'
from pathlib import Path
from forgeflow.sim import gateway, verification

for module in (gateway, verification):
    if Path(module.__file__).resolve().parent != Path("src/forgeflow/sim").resolve():
        raise SystemExit("Check the editable installation in this checkout.")
if gateway.WORLD_URL != "https://simhours.10academy.org/api/mcp":
    raise SystemExit("Unexpected world URL.")
for version in ("v1", "v2"):
    verification.check_release(version)
print("Checked installed code, world URL and both policy versions.")
PY
"$python_bin" -m unittest discover -s tests -v
"$python_bin" scripts/mutation_check.py
"$python_bin" tests/rehearse.py
echo "Offline checks passed. No Sim Hours run started."
