#!/usr/bin/env bash
set -euo pipefail

echo "[verify] agent health (if running)..."
if curl -sf http://127.0.0.1:8000/health >/dev/null; then
  echo "  agent: ok"
else
  echo "  agent: not running (skip)"
fi

echo "[verify] mcp health (if running)..."
if curl -sf http://127.0.0.1:8081/actuator/health >/dev/null; then
  echo "  mcp: ok"
else
  echo "  mcp: not running (skip)"
fi

echo "[verify] smoke finished"
