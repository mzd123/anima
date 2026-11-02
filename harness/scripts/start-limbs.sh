#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$ROOT/limbs"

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

if command -v mvn >/dev/null 2>&1; then
  exec mvn spring-boot:run
else
  echo "Maven not found. Open limbs in IDE and run LimbsApplication."
  exit 1
fi
