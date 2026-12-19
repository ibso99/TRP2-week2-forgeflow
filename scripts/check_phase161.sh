#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
unset SIMHOURS_RELAY_KEY SIMHOURS_REGISTRATION_SECRET OPENROUTER_API_KEY GROQ_API_KEY
bash scripts/check_phase16.sh
PYTHONPATH="$PWD/src" .venv/bin/python tests/replay_support.py
echo 'Phase 16.1 verified offline. No paid requests or Sim Hours run.'
