#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"

echo "[setup] checking toolchain..."
python3.11 --version || python3 --version
java -version 2>&1 | head -1 || true
node --version || true

echo "[setup] brain (python)..."
cd "$ROOT/brain"
if [[ ! -d .venv ]]; then
  python3.11 -m venv .venv 2>/dev/null || python3 -m venv .venv
fi
# shellcheck disable=SC1091
source .venv/bin/activate
pip install -q -r requirements.txt
cp -n .env.example .env 2>/dev/null || true

echo "[setup] limbs (java)..."
cd "$ROOT/limbs"
cp -n .env.example .env 2>/dev/null || true
if command -v mvn >/dev/null 2>&1; then
  mvn -q -DskipTests dependency:resolve || true
else
  echo "  mvn not found — skip resolve; install Maven or use IDE later"
fi

echo "[setup] senses (vue)..."
cd "$ROOT/senses"
if command -v npm >/dev/null 2>&1; then
  npm install --silent
else
  echo "  npm not found — skip"
fi

echo "[setup] vault (java)..."
cd "$ROOT/vault"
cp -n .env.example .env 2>/dev/null || true
if command -v mvn >/dev/null 2>&1; then
  mvn -q -DskipTests dependency:resolve || true
else
  echo "  mvn not found — skip resolve"
fi

echo "[setup] vault-web (vue)..."
cd "$ROOT/vault-web"
if command -v npm >/dev/null 2>&1; then
  npm install --silent
else
  echo "  npm not found — skip"
fi

echo "[setup] done"
