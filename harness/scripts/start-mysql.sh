#!/usr/bin/env bash
# 启动本机 MySQL 8.0（Homebrew）并初始化 dawn 库表
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
SCHEMA="$ROOT/brain/sql/schema.sql"

export PATH="/opt/homebrew/opt/mysql@8.0/bin:/usr/local/opt/mysql@8.0/bin:$PATH"

if ! command -v mysql >/dev/null 2>&1; then
  echo "mysql client not found. Run: brew install mysql@8.0"
  exit 1
fi

DATADIR="/opt/homebrew/var/mysql"
if [[ ! -d "$DATADIR/mysql" ]]; then
  echo "[mysql] initializing data dir..."
  mkdir -p "$DATADIR"
  mysqld --initialize-insecure --user="$(whoami)" --datadir="$DATADIR"
fi

echo "[mysql] starting brew service mysql@8.0..."
brew services start mysql@8.0 >/dev/null 2>&1 || mysql.server start || true

echo "[mysql] waiting for port 3306..."
for i in $(seq 1 40); do
  if mysqladmin ping -h 127.0.0.1 -uroot --silent 2>/dev/null; then
    echo "[mysql] up"
    break
  fi
  sleep 1
  if [[ $i -eq 40 ]]; then
    echo "[mysql] timeout; try: brew services restart mysql@8.0"
    exit 1
  fi
done

echo "[mysql] ensure user/db/schema..."
mysql -h 127.0.0.1 -uroot <<'SQL'
CREATE DATABASE IF NOT EXISTS dawn
  DEFAULT CHARACTER SET utf8mb4
  DEFAULT COLLATE utf8mb4_general_ci;
CREATE USER IF NOT EXISTS 'dawn'@'%' IDENTIFIED BY 'dawn123';
CREATE USER IF NOT EXISTS 'dawn'@'localhost' IDENTIFIED BY 'dawn123';
GRANT ALL PRIVILEGES ON dawn.* TO 'dawn'@'%';
GRANT ALL PRIVILEGES ON dawn.* TO 'dawn'@'localhost';
FLUSH PRIVILEGES;
SQL

mysql -h 127.0.0.1 -udawn -pdawn123 dawn < "$SCHEMA"
mysql -h 127.0.0.1 -udawn -pdawn123 -e "SHOW TABLES FROM dawn; DESCRIBE dawn.chat_message;"
echo "[mysql] ready  user=dawn  password=dawn123  db=dawn  port=3306"
