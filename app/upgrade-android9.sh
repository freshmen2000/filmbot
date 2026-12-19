#!/usr/bin/env bash
# Перевод Android-проекта на шаблон Capacitor 9 (Android Gradle Plugin 9, Kotlin встроен).
# Нужно, потому что core/android/плагины уже 9.x, а папка android/ создана старым CLI 8.7.1 (AGP 8),
# и Kotlin-плагины Capacitor 9 (local-notifications) в нём не собираются.
#
# Что делает: ставит @capacitor/cli@^9, переносит android/ в android.old/, создаёт android/ заново
# и возвращает наши ресурсы (иконки, сплэш, значок уведомлений, строки) из android.old/.
# Подпись не затрагивается: ключ подставляет GitHub Actions при сборке.
set -euo pipefail
cd "$(dirname "$0")"

[ -d android ] || { echo "Нет папки android/"; exit 1; }
[ -d android.old ] && { echo "android.old/ уже есть — удалите или переименуйте её"; exit 1; }
mv android android.old

docker run --rm -v "$PWD":/app -w /app -e HOME=/tmp node:22 sh -c '
  set -e
  npm install -D "@capacitor/cli@^9"
  npm run build
  npx cap add android
  # наши ресурсы поверх шаблонных
  cp -r android.old/app/src/main/res/. android/app/src/main/res/
  npx cap sync android
  chown -R '"$(id -u):$(id -g)"' package.json package-lock.json node_modules android dist
'

echo
echo "=== Версии сборки в новом проекте ==="
grep -h "com.android.tools.build:gradle" android/build.gradle || true
grep -h "distributionUrl" android/gradle/wrapper/gradle-wrapper.properties || true
echo
echo "=== Отличия AndroidManifest (старый → новый); пусто — значит, ничего своего там не было ==="
diff android.old/app/src/main/AndroidManifest.xml android/app/src/main/AndroidManifest.xml || true
echo
echo "Проверьте вывод выше и, если всё в порядке:"
echo "  rm -rf android.old && git add -A && git commit -m 'android: шаблон Capacitor 9' && git push"
