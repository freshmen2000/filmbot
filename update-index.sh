#!/bin/bash
# Еженедельное обновление индекса поиска по кадру: новинки → их актёры → кадры из трейлеров.
# cron на devbox (понедельник, 04:17):
#   17 4 * * 1  cd /home/vagan/filmbot && ./update-index.sh >> /home/vagan/filmbot-index.log 2>&1
set -uo pipefail
cd "$(dirname "$0")"
echo "=== $(date '+%F %T') обновление индекса"
docker compose run --rm bot python -m bot.indexer --fresh 400 2>&1 | grep -v "HTTP Request" | tail -3
docker compose run --rm bot python -m bot.faces_indexer 2>&1 | tail -2
docker compose --profile tools run --rm trailers --limit 60 --max-frames 15 2>&1 | grep -E "ERROR|Готово" | tail -2
docker compose --profile tools stop pot >/dev/null 2>&1
echo "=== $(date '+%F %T') готово"
