#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"

echo "[test] brain..."
cd "$ROOT/brain"
if [[ ! -d .venv ]]; then
  echo "  skip (no .venv)"
  exit 0
fi
.venv/bin/python -m pytest -q tests/
echo "[test] done (limbs/senses tests optional in scaffold)"
