#!/usr/bin/env bash
# Разовая проверка (и инструкция на случай беды): скачать с VPS последнюю зашифрованную копию,
# расшифровать секретным ключом age и убедиться, что это рабочий дамп.
#   ./decrypt-test.sh /путь/к/ключу.txt
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
source "$HERE/backup.env"
KEY="${1:?Укажите файл с секретным ключом age (AGE-SECRET-KEY-...)}"
SFTP=(sftp -q -b - -i "$SSH_KEY" -o BatchMode=yes "$VPS_USER@$VPS_HOST")
last=$(echo "ls -1t files" | "${SFTP[@]}" | sed 's#^files/##' | grep '^kinokot-data-.*\.age$' | head -1)
[ -n "$last" ] || { echo "На VPS нет копий"; exit 1; }
tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
echo "get files/$last $tmp/" | "${SFTP[@]}" >/dev/null
age -d -i "$KEY" -o "$tmp/data.dump" "$tmp/$last"
cd "$COMPOSE_DIR"
tables=$(docker compose exec -T postgres pg_restore --list < "$tmp/data.dump" | grep -c 'TABLE DATA')
echo "$last расшифрован, внутри $tables таблиц с данными — копия на VPS рабочая."
