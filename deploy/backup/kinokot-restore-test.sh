#!/usr/bin/env bash
# Ежемесячная проверка: последняя локальная копия разворачивается во временный Postgres,
# количество записей сверяется с рабочей базой. Ошибка → ALERT-файл на VPS → сообщение в Telegram.
set -Eeuo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
source "$HERE/backup.env"
SFTP=(sftp -q -b - -i "$SSH_KEY" -o BatchMode=yes "$VPS_USER@$VPS_HOST")
NAME=kinokot-restore-test
cleanup() { docker rm -f "$NAME" >/dev/null 2>&1 || true; }
fail() {
  local f; f="$(mktemp)"; printf 'Проверка восстановления копии КиноКота не прошла: %s\n' "$1" > "$f"
  printf 'put %s files/ALERT-restore-%s.txt\n' "$f" "$(date +%Y%m%d)" | "${SFTP[@]}" >/dev/null 2>&1 || true
  rm -f "$f"; echo "ОШИБКА: $1"; exit 1
}
trap cleanup EXIT
trap 'fail "ошибка в строке $LINENO"' ERR

data=$(ls -1t "$BACKUP_DIR"/kinokot-data-*.dump 2>/dev/null | head -1)
[ -n "$data" ] || fail "нет ни одной локальной копии"
cleanup
docker run -d --name "$NAME" -e POSTGRES_USER=kinokot -e POSTGRES_PASSWORD=test -e POSTGRES_DB=kinokot \
  pgvector/pgvector:pg16 >/dev/null
for _ in $(seq 60); do docker exec "$NAME" pg_isready -U kinokot -d kinokot >/dev/null 2>&1 && break; sleep 1; done
sleep 2
docker exec -i "$NAME" pg_restore -U kinokot -d kinokot --no-owner --exit-on-error < "$data"

q="SELECT (SELECT count(*) FROM users)||' '||(SELECT count(*) FROM user_movies)||' '||(SELECT count(*) FROM app_accounts)"
read -r ru rm ra < <(docker exec "$NAME" psql -U kinokot -d kinokot -tAc "$q")
read -r lu lm la < <(cd "$COMPOSE_DIR" && docker compose exec -T postgres psql -U kinokot -d kinokot -tAc "$q")
echo "Копия $(basename "$data"): users $ru/$lu, user_movies $rm/$lm, app_accounts $ra/$la (копия/сейчас)"
# Копия сделана ночью — в рабочей базе может быть чуть больше, но не меньше половины и не пусто
[ "$ru" -gt 0 ] && [ $((ru * 2)) -ge "$lu" ] || fail "в копии $ru пользователей, в рабочей базе $lu"
echo "Восстановление работает."
