#!/usr/bin/env bash
# Первичная настройка приложения: ставит зависимости и создаёт Android-проект (папка android/).
# Запускать один раз на devbox в контейнере Node (ставить Node на devbox не нужно):
#   cd ~/filmbot/app && docker run --rm -u "$(id -u):$(id -g)" -e HOME=/tmp -v "$PWD":/app -w /app node:22 bash setup.sh
set -euo pipefail
cd "$(dirname "$0")"

npm install react react-dom \
  @capacitor/core @capacitor/app @capacitor/app-launcher @capacitor/browser @capacitor/preferences
npm install -D vite @vitejs/plugin-react typescript @types/react @types/react-dom \
  @capacitor/cli @capacitor/android

npm run build
[ -d android ] || npx cap add android
npx cap sync android

echo
echo "Готово. Закоммитьте app/ (package.json, package-lock.json, android/) — APK соберёт GitHub Actions."
