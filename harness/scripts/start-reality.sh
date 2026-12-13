#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$ROOT/reality"

if [[ ! -f .env ]]; then
  if [[ -f .env.example ]]; then
    cp .env.example .env
    echo "[reality] created .env from .env.example"
  fi
fi
set -a
# shellcheck disable=SC1091
[[ -f .env ]] && source ./.env
set +a

if [[ -z "${JAVA_HOME:-}" ]] || ! "$JAVA_HOME/bin/java" -version 2>&1 | grep -Eq '"1[7-9]\.|"2[0-9]\.'; then
  if [[ -d "$HOME/Library/Java/JavaVirtualMachines/temurin-17.0.20/Contents/Home" ]]; then
    export JAVA_HOME="$HOME/Library/Java/JavaVirtualMachines/temurin-17.0.20/Contents/Home"
  elif command -v /usr/libexec/java_home >/dev/null 2>&1; then
    export JAVA_HOME="$(/usr/libexec/java_home -v 17 2>/dev/null || true)"
  fi
fi
if [[ -n "${JAVA_HOME:-}" ]]; then
  export PATH="$JAVA_HOME/bin:$PATH"
fi

echo "[reality] nacos=${REALITY_NACOS:-127.0.0.1:8848} dubbo_port=${REALITY_DUBBO_PORT:-20880}"
mvn -q -DskipTests install
# 不要用 -am：父 POM packaging=pom 时 spring-boot:run 会误跑到 reality 根模块
exec mvn -pl reality-server spring-boot:run