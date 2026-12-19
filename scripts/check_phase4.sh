#!/usr/bin/env bash
# Run all local checks without connecting a real worker or model.
set -euo pipefail
cd "$(dirname "$0")/.."
unset GROQ_API_KEY SIMHOURS_RELAY_KEY FORGEFLOW_USE_GROQ
bash scripts/check.sh
.venv/bin/python scripts/replay.py
.venv/bin/python tests/rehearse.py
echo "Phase 4 local checks passed. No live model request or Sim Hours run was started."
