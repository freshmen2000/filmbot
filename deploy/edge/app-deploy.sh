#!/usr/bin/env bash
# Сборка веб-версии (кинокот.рф/app/) и выкладка на VPS. Запускать на devbox: ./deploy/edge/app-deploy.sh
# Собирается в Docker (node:24), Node на компьютере не нужен. Перед первым запуском — site-deploy.sh (Caddyfile с /app).
set -euo pipefail
cd "$(dirname "$0")"
source ./site.env
APP="$(cd ../../app && pwd)"

docker run --rm -v "$APP":/app -w /app -e HOME=/tmp -e VITE_BASE=/app/ \
  -e VITE_API_URL=https://xn--h1adblfb2a.xn--p1ai node:24 sh -c '
  npm ci --no-audit --no-fund >/dev/null && npx vite build --outDir dist-web --emptyOutDir
  chown -R '"$(id -u):$(id -g)"' dist-web node_modules'
[ -f "$APP/dist-web/index.html" ] || { echo "Сборка не удалась"; exit 1; }

ssh "$VPS" "rm -rf /tmp/kinokot-app && mkdir -p /tmp/kinokot-app"
scp -q -r "$APP"/dist-web/. "$VPS:/tmp/kinokot-app/"
ssh "$VPS" 'set -e
  sudo mkdir -p /var/www/kinokot/app.new
  sudo cp -r /tmp/kinokot-app/. /var/www/kinokot/app.new/
  sudo chmod -R a+rX /var/www/kinokot/app.new
  sudo rm -rf /var/www/kinokot/app.old
  [ -d /var/www/kinokot/app ] && sudo mv /var/www/kinokot/app /var/www/kinokot/app.old
  sudo mv /var/www/kinokot/app.new /var/www/kinokot/app
  rm -rf /tmp/kinokot-app'
rm -rf "$APP/dist-web"
printf "/app/  %s\n" "$(curl -s -o /dev/null -w '%{http_code}' https://xn--h1adblfb2a.xn--p1ai/app/)"
