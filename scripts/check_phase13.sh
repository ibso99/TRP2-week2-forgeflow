#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
unset SIMHOURS_RELAY_KEY SIMHOURS_REGISTRATION_SECRET OPENROUTER_API_KEY GROQ_API_KEY
unset FORGEFLOW_MODEL FORGEFLOW_MODEL_DISCOVERY FORGEFLOW_MODEL_INTENT FORGEFLOW_MODEL_VERIFY
unset FORGEFLOW_MODEL_BUILD FORGEFLOW_BUDGET_USD FORGEFLOW_USE_GROQ
export PYTHONPATH="$PWD/src"
.venv/bin/forgeflow-relay --help | grep -q larkspur
if [[ "${1:-}" == "--install" ]]; then
    .venv/bin/python -m pip check
    .venv/bin/python -m unittest discover -s tests -v
else
    bash scripts/check_phase12.sh
fi
.venv/bin/python tests/rehearse_field.py
.venv/bin/python tests/check_pantry_model.py
echo "Phase 13 verified locally. No OpenRouter request or Sim Hours run."
