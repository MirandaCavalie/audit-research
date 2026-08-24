#!/usr/bin/env bash
# Everything that must be green before a change ships.
set -euo pipefail
cd "$(dirname "$0")/.."

# Prefer the repository's own virtualenv so the checks never run against a
# different firm_scout that happens to be installed elsewhere.
if [ -z "${PYTHON:-}" ]; then
  if [ -x .venv/bin/python ]; then PYTHON=.venv/bin/python; else PYTHON=python3; fi
fi

echo "== pytest =="
"$PYTHON" -m pytest tests -q

echo "== schemas =="
"$PYTHON" scripts/validate_schemas.py

echo "== ruff =="
"$PYTHON" -m ruff check .

echo "== all checks passed =="
