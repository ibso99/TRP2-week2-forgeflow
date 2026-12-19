#!/usr/bin/env bash
# Rehearse Relay and the returns desk on loopback only.
set -euo pipefail
cd "$(dirname "$0")/.."
.venv/bin/python -m unittest discover -s tests -p 'test_relay_integration.py' -v
.venv/bin/forgeflow-relay --help
