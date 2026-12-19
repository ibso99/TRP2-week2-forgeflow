#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
unset OPENROUTER_API_KEY FORGEFLOW_MODEL FORGEFLOW_MODEL_DISCOVERY FORGEFLOW_MODEL_INTENT
unset FORGEFLOW_MODEL_BUILD FORGEFLOW_MODEL_VERIFY FORGEFLOW_BUDGET_USD
export PYTHONPATH="$PWD/src"
.venv/bin/forgeflow-relay --help | grep -q openrouter-check
bash scripts/check_phase5.sh
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
.venv/bin/python -m forgeflow.larkspur.demo --state "$tmp"
.venv/bin/python -m forgeflow.larkspur.workflow_demo
.venv/bin/python -m forgeflow.larkspur.build_demo --state "$tmp/build"
.venv/bin/python -m forgeflow.larkspur.examiner --state "$tmp/build"
.venv/bin/python tests/rehearse_pantry.py
echo "Phase 12 verified locally. No OpenRouter requests or live Sim Hours runs."
