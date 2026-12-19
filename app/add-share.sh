#!/usr/bin/env bash
# Один раз для v1.5: плагины «Поделиться» и файлов (для слайдов кино-итогов) той же версии, что и Capacitor,
# и версия приложения 1.5.0. Node на компьютере не нужен — всё в Docker.
set -euo pipefail
cd "$(dirname "$0")"
docker run --rm -v "$PWD":/app -w /app -e HOME=/tmp node:24 sh -c '
  major=$(node -p "require(\"./node_modules/@capacitor/android/package.json\").version.split(\".\")[0]")
  echo "Capacitor $major"
  npm install "@capacitor/share@^$major" "@capacitor/filesystem@^$major"
  npm pkg set version=1.5.0
  chown -R '"$(id -u):$(id -g)"' package.json package-lock.json node_modules
'
grep -E '"version"|capacitor/(share|filesystem)' package.json
