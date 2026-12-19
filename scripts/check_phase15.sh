#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
bash scripts/check_phase142.sh
echo 'Phase 15 offline checks passed. No paid API request or Sim Hours run.'
