#!/usr/bin/env bash
# Run from anywhere. Keep all packages inside this project's environment.
set -euo pipefail
cd "$(dirname "$0")/.."
if [[ ! -x .venv/bin/python ]]; then
    for binary in "${PYTHON:-python3.13}" python3.12 python3; do
        if command -v "$binary" >/dev/null && "$binary" -c 'import sys; sys.exit(sys.version_info < (3,12))'; then
            "$binary" -m venv .venv
            break
        fi
    done
fi
if [[ ! -x .venv/bin/python ]]; then
    echo "Install Python 3.12 or 3.13 and rerun this script." >&2
    exit 1
fi
.venv/bin/python -m pip install -c constraints.txt --editable .
.venv/bin/python -m pip check
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/python scripts/smoke.py
