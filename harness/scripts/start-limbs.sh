#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$ROOT/limbs"

# 与 brain / nvwa 一样：只读本目录 .env（不进 git）
if [[ ! -f .env ]]; then
  if [[ -f .env.example ]]; then
    cp .env.example .env
    echo "[limbs] created .env from .env.example — 按需改 LIMBS_DUBBO_* 后重启"
  else
    echo "missing limbs/.env — copy from .env.example"
    exit 1
  fi
fi
set -a
# shellcheck disable=SC1091
source ./.env
set +a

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
  echo "[limbs] JAVA_HOME=$JAVA_HOME"
fi

echo "[limbs] env from $ROOT/limbs/.env  dubbo_enabled=${LIMBS_DUBBO_ENABLED:-false}"

MVN_SETTINGS="${LIMBS_MVN_SETTINGS:-/opt/homebrew/Cellar/maven/3.9.12/libexec/conf/settings.xml}"
MVN_REPO="${LIMBS_MVN_REPO:-/Users/judyma/Documents/repository}"
MVN_ARGS=()
if [[ -f "$MVN_SETTINGS" ]]; then
  MVN_ARGS+=(-s "$MVN_SETTINGS")
fi
if [[ -d "$MVN_REPO" ]]; then
  MVN_ARGS+=(-Dmaven.repo.local="$MVN_REPO")
fi

if command -v mvn >/dev/null 2>&1; then
  exec mvn "${MVN_ARGS[@]}" spring-boot:run
else
  echo "Maven not found. Open limbs in IDE and run LimbsApplication."
  exit 1
fi
