#!/usr/bin/env bash
# 启动本地 Nacos（单机）。优先 Docker；Windows 也可：powershell harness/scripts/start-nacos.ps1
set -euo pipefail

if command -v docker >/dev/null 2>&1; then
  if docker ps --format '{{.Names}}' | grep -qx 'anima-nacos'; then
    echo "[nacos] already running (anima-nacos)"
    exit 0
  fi
  if docker ps -a --format '{{.Names}}' | grep -qx 'anima-nacos'; then
    docker start anima-nacos
  else
    docker run -d --name anima-nacos \
      -e MODE=standalone \
      -p 8848:8848 -p 9848:9848 \
      nacos/nacos-server:v2.5.5
  fi
  echo "[nacos] waiting :8848..."
  for i in $(seq 1 60); do
    if curl -sf "http://127.0.0.1:8848/nacos/" >/dev/null 2>&1; then
      echo "[nacos] ready  http://127.0.0.1:8848/nacos  (nacos/nacos)"
      exit 0
    fi
    sleep 2
  done
  echo "[nacos] timeout"
  exit 1
fi

# Windows / no docker: use standalone under NACOS_HOME
if command -v powershell.exe >/dev/null 2>&1; then
  ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
  exec powershell.exe -NoProfile -ExecutionPolicy Bypass -File "$ROOT/harness/scripts/start-nacos.ps1"
fi

echo "docker not found and no powershell. Install Docker, or download:"
echo "  https://download.nacos.io/nacos-server/nacos-server-2.5.5.zip"
echo "then set NACOS_HOME and run bin/startup.sh|.cmd -m standalone"
exit 1
