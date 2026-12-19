#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
unset SIMHOURS_RELAY_KEY SIMHOURS_REGISTRATION_SECRET GROQ_API_KEY OPENROUTER_API_KEY
unset PYTHONPATH
.venv/bin/python - <<'PY'
from pathlib import Path
from forgeflow.sim import recovery
if Path(recovery.__file__).resolve() != Path("src/forgeflow/sim/recovery.py").resolve():
    raise SystemExit("The virtual environment points to a different checkout.")
PY
.venv/bin/forgeflow-relay --help | grep -q -- '--resume-run'
bash scripts/check_phase14.sh
PYTHONPATH="$PWD/src" .venv/bin/python tests/rehearse_pantry.py
echo "Phase 14.2 verified offline. No Sim Hours run or paid model calls."
