#!/usr/bin/env bash
# Выкладка сайта (главная, /privacy, /delete) и Caddyfile на VPS. Запускать на devbox:
#   ./deploy/edge/site-deploy.sh
# Перед первым запуском заполните deploy/edge/site.env.
set -euo pipefail
cd "$(dirname "$0")"
source ./site.env
if [[ "$OPERATOR_NAME" == __* || "$CONTACT_EMAIL" == __* ]]; then
  echo "Заполните OPERATOR_NAME и CONTACT_EMAIL в deploy/edge/site.env"; exit 1
fi

tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
mkdir -p "$tmp/site"
cp site/* "$tmp/site/"
esc() { printf '%s' "$1" | sed 's/[&|\\]/\\&/g'; }
for f in "$tmp"/site/*.html; do
  sed -i "s|__OPERATOR_NAME__|$(esc "$OPERATOR_NAME")|g; s|__CONTACT_EMAIL__|$(esc "$CONTACT_EMAIL")|g; s|__POLICY_DATE__|$(esc "$POLICY_DATE")|g" "$f"
done
if [ -n "${RUSTORE_URL:-}" ]; then
  sed -i "s|__RUSTORE_URL__|$(esc "$RUSTORE_URL")|g" "$tmp/site/index.html"
else
  sed -i 's|<a class="btn accent" href="__RUSTORE_URL__">Скачать в RuStore</a>|<span class="btn">Скоро в RuStore</span>|' "$tmp/site/index.html"
fi
if grep -l "__[A-Z_]*__" "$tmp"/site/*.html; then echo "Остались незаполненные метки"; exit 1; fi

# Почту для Let's Encrypt берём из текущего Caddyfile на сервере
email=$(ssh "$VPS" "sudo awk '/^[[:space:]]*email /{print \$2; exit}' /etc/caddy/Caddyfile")
[ -n "$email" ] || { echo "Не нашёл email в /etc/caddy/Caddyfile на VPS"; exit 1; }
sed "s|__ACME_EMAIL__|$(esc "$email")|" Caddyfile > "$tmp/Caddyfile"

ssh "$VPS" "rm -rf /tmp/kinokot-deploy && mkdir -p /tmp/kinokot-deploy"
scp -q -r "$tmp/site" "$tmp/Caddyfile" "$VPS:/tmp/kinokot-deploy/"
ssh "$VPS" 'set -e
  sudo mkdir -p /var/log/caddy /var/www/kinokot
  sudo caddy validate --adapter caddyfile --config /tmp/kinokot-deploy/Caddyfile >/dev/null 2>&1
  # validate запускается от root и может создать файл журнала — отдаём его пользователю caddy
  sudo chown -R caddy:caddy /var/log/caddy
  sudo cp /etc/caddy/Caddyfile /etc/caddy/Caddyfile.bak
  sudo install -m 644 /tmp/kinokot-deploy/Caddyfile /etc/caddy/Caddyfile
  sudo cp -r /tmp/kinokot-deploy/site/. /var/www/kinokot/
  sudo chmod -R a+rX /var/www/kinokot
  sudo systemctl reload caddy
  rm -rf /tmp/kinokot-deploy'

for p in / /privacy /delete; do
  printf "%-10s %s\n" "$p" "$(curl -s -o /dev/null -w '%{http_code}' "https://xn--h1adblfb2a.xn--p1ai$p")"
done
