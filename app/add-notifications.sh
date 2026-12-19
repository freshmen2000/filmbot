#!/usr/bin/env bash
# Один раз для v1.3: добавляет плагин локальных уведомлений той же версии, что и остальной Capacitor,
# и ставит версию приложения 1.3.0. Node на компьютере не нужен — всё в Docker (как setup.sh).
set -euo pipefail
cd "$(dirname "$0")"

docker run --rm -v "$PWD":/app -w /app node:22 sh -c '
  major=$(node -p "require(\"./node_modules/@capacitor/core/package.json\").version.split(\".\")[0]" 2>/dev/null || true)
  if [ -z "$major" ]; then npm ci >/dev/null; major=$(node -p "require(\"./node_modules/@capacitor/core/package.json\").version.split(\".\")[0]"); fi
  echo "Capacitor $major → @capacitor/local-notifications@^$major"
  npm install "@capacitor/local-notifications@^$major"
  npm pkg set version=1.3.0
  chown -R '"$(id -u):$(id -g)"' package.json package-lock.json node_modules
'
grep -E '"version"|local-notifications' package.json
