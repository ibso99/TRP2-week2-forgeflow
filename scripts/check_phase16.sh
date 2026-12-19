#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
unset SIMHOURS_RELAY_KEY SIMHOURS_REGISTRATION_SECRET OPENROUTER_API_KEY GROQ_API_KEY
bash scripts/check_phase15.sh
PYTHONPATH="$PWD/src" .venv/bin/python tests/replay_compact.py
echo "Phase 16 verified offline. No paid API request or Sim Hours run."
