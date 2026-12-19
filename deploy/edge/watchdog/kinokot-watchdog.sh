#!/usr/bin/env bash
# Сторож на VPS: раз в минуту проверяет, отвечает ли домашний API через туннель.
# 3 неудачи подряд → сообщение в Telegram «дом недоступен»; когда снова отвечает → «снова в сети» + сколько лежал.
# Настройки: /etc/kinokot-watchdog.env (BOT_TOKEN, CHAT_ID), права 600.
set -uo pipefail
source /etc/kinokot-watchdog.env
STATE=/var/lib/kinokot-watchdog
mkdir -p "$STATE"
FAILS_AT=3

send() {
  curl -s -m 20 -o /dev/null "https://api.telegram.org/bot${BOT_TOKEN}/sendMessage" \
    --data-urlencode "chat_id=${CHAT_ID}" --data-urlencode "text=$1" || true
}

fails=$(cat "$STATE/fails" 2>/dev/null || echo 0)
if curl -fs -m 10 -o /dev/null http://127.0.0.1:8090/health; then
  if [ -f "$STATE/down_since" ]; then
    since=$(cat "$STATE/down_since")
    mins=$(( ($(date +%s) - since) / 60 ))
    send "✅ КиноКот снова в сети (не отвечал ~${mins} мин)."
    rm -f "$STATE/down_since"
  fi
  echo 0 > "$STATE/fails"
else
  fails=$((fails + 1))
  echo "$fails" > "$STATE/fails"
  if [ "$fails" -eq "$FAILS_AT" ]; then
    date +%s -d "-$((FAILS_AT - 1)) min" > "$STATE/down_since"
    if ss -ltn 2>/dev/null | grep -q '127.0.0.1:8090'; then
      why="туннель есть, но API не отвечает — проверьте контейнер filmbot-api на devbox"
    else
      why="туннель с devbox не подключён — дома нет света/интернета или упал autossh"
    fi
    send "🚨 КиноКот недоступен уже ${FAILS_AT} мин: ${why}. Приложение показывает пользователям «нет связи»."
  fi
fi
