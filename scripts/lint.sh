#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
ok=0

echo "[lint] python syntax..."
python3 -m compileall -q "$ROOT/brain/app" && echo "  python ok" || ok=1

echo "[lint] required files..."
for f in AGENTS.md Makefile brain/app/main.py limbs/pom.xml senses/package.json vault/pom.xml vault-web/package.json; do
  [[ -f "$ROOT/$f" ]] || { echo "  missing $f"; ok=1; }
done

echo "[lint] architecture markers..."
grep -q "brain" "$ROOT/AGENTS.md"
grep -q "limbs" "$ROOT/AGENTS.md"
grep -q "senses" "$ROOT/AGENTS.md"
grep -q "vault" "$ROOT/AGENTS.md"

[[ $ok -eq 0 ]] && echo "[lint] passed" || { echo "[lint] failed"; exit 1; }
