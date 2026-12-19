#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
bash scripts/check_phase13.sh --install
PYTHONPATH="$PWD/src" .venv/bin/python tests/check_pantry_model.py --focused
echo "Phase 14 verified offline. No paid requests or Sim Hours run."
