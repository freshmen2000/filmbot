#!/usr/bin/env bash
# Установка сторожа на VPS. Запускать на devbox: ./deploy/edge/watchdog/install.sh
# Токен бота и ваш Telegram id берутся из ~/filmbot/.env (BOT_TOKEN, первый из ADMIN_IDS)
# и передаются на VPS через ssh, не появляясь на экране.
set -euo pipefail
cd "$(dirname "$0")"
VPS="${VPS:-vagan@208.92.226.157}"
ENV_FILE="${ENV_FILE:-$HOME/filmbot/.env}"

token=$(grep -E '^BOT_TOKEN=' "$ENV_FILE" | head -1 | cut -d= -f2- | tr -d '"'"'"' ')
chat=$(grep -E '^ADMIN_IDS=' "$ENV_FILE" | head -1 | cut -d= -f2- | tr -d '"'"'"' ' | cut -d, -f1)
[ -n "$token" ] && [ -n "$chat" ] || { echo "Нет BOT_TOKEN или ADMIN_IDS в $ENV_FILE"; exit 1; }

scp -q kinokot-watchdog.sh kinokot-watchdog.service kinokot-watchdog.timer "$VPS:/tmp/"
printf 'BOT_TOKEN=%s\nCHAT_ID=%s\n' "$token" "$chat" | ssh "$VPS" 'set -e
  sudo install -m 600 -o root -g root /dev/stdin /etc/kinokot-watchdog.env
  sudo install -m 755 /tmp/kinokot-watchdog.sh /usr/local/bin/kinokot-watchdog
  sudo install -m 644 /tmp/kinokot-watchdog.service /tmp/kinokot-watchdog.timer /etc/systemd/system/
  rm -f /tmp/kinokot-watchdog.*
  sudo systemctl daemon-reload
  sudo systemctl enable --now kinokot-watchdog.timer
  sudo systemctl start kinokot-watchdog.service
  systemctl list-timers kinokot-watchdog.timer --no-pager | head -3'

echo
echo "Проверка связи с Telegram — должно прийти тестовое сообщение:"
ssh "$VPS" 'sudo bash -c "source /etc/kinokot-watchdog.env; curl -s -m 20 -o /dev/null -w \"HTTP %{http_code}\n\" https://api.telegram.org/bot\$BOT_TOKEN/sendMessage --data-urlencode chat_id=\$CHAT_ID --data-urlencode \"text=🐈 Сторож КиноКота на VPS установлен. Сообщу, если дом станет недоступен.\""'
