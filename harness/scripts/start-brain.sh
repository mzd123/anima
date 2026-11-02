#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$ROOT/brain"
if [[ ! -d .venv ]]; then
  echo "missing .venv — run: make setup"
  exit 1
fi
set -a
[[ -f .env ]] && . ./.env
set +a
exec .venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
