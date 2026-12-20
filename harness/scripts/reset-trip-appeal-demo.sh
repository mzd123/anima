#!/usr/bin/env bash
# 演示前重置行程申诉数据
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
SQL="$ROOT/reality/sql/reset_trip_appeal_demo.sql"

export PATH="/opt/homebrew/opt/mysql@8.0/bin:/usr/local/opt/mysql@8.0/bin:$PATH"
if ! command -v mysql >/dev/null 2>&1; then
  echo "mysql client not found"
  exit 1
fi

echo "[demo] reset trip appeal data"
mysql -h 127.0.0.1 -uanima -panima123 --default-character-set=utf8mb4 < "$SQL"
echo "[demo] ready. 对 senses 说：刚才那单被扣了违约金，帮我申诉"
