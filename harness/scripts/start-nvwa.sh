#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$ROOT/nvwa"

# 与 brain 一样：只读本目录 .env（不进 git）
if [[ ! -f .env ]]; then
  if [[ -f .env.example ]]; then
    cp .env.example .env
    echo "[nvwa] created .env from .env.example — 请填写 BAILIAN_*_API_KEY 后重启"
  else
    echo "missing nvwa/.env — copy from .env.example"
    exit 1
  fi
fi
set -a
# shellcheck disable=SC1091
source ./.env
set +a

export NVWA_ADMIN_TOKEN="${NVWA_ADMIN_TOKEN:-dawn-nvwa-dev}"

# Spring Boot 3 needs JDK 17+
if [[ -z "${JAVA_HOME:-}" ]] || ! "$JAVA_HOME/bin/java" -version 2>&1 | grep -Eq '"1[7-9]\.|"2[0-9]\.'; then
  if [[ -d "$HOME/Library/Java/JavaVirtualMachines/temurin-17.0.20/Contents/Home" ]]; then
    export JAVA_HOME="$HOME/Library/Java/JavaVirtualMachines/temurin-17.0.20/Contents/Home"
  elif command -v /usr/libexec/java_home >/dev/null 2>&1; then
    export JAVA_HOME="$(/usr/libexec/java_home -v 17 2>/dev/null || true)"
  fi
fi
if [[ -n "${JAVA_HOME:-}" ]]; then
  export PATH="$JAVA_HOME/bin:$PATH"
  echo "[nvwa] JAVA_HOME=$JAVA_HOME"
fi

echo "[nvwa] env from $ROOT/nvwa/.env  index_id=${BAILIAN_KB_INDEX_ID:-}"

if command -v mvn >/dev/null 2>&1; then
  exec mvn spring-boot:run
else
  echo "Maven not found. Open nvwa in IDE and run NvwaApplication."
  exit 1
fi
