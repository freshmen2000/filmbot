#!/usr/bin/env bash
# Ночная резервная копия базы КиноКота.
#  - data:  все таблицы, кроме данных индекса кадров (frames, actor_faces) — каждую ночь, ~мегабайты;
#  - index: только frames и actor_faces — по воскресеньям (и если копии индекса ещё нет), ~сотни МБ.
# Локально — как есть (права 600), на VPS — зашифрованные age. Ротация — rotate.py.
# При ошибке кладёт на VPS файл ALERT-*, сторож пришлёт его текст в Telegram.
set -Eeuo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
source "$HERE/backup.env"
[ -n "$AGE_RECIPIENT" ] || { echo "AGE_RECIPIENT не задан в backup.env"; exit 1; }

SFTP=(sftp -q -b - -i "$SSH_KEY" -o BatchMode=yes -o StrictHostKeyChecking=accept-new "$VPS_USER@$VPS_HOST")
alert() {
  local f; f="$(mktemp)"; printf '%s\n' "$1" > "$f"
  printf 'put %s files/ALERT-backup-%s.txt\n' "$f" "$(date +%Y%m%d-%H%M)" | "${SFTP[@]}" >/dev/null 2>&1 || true
  rm -f "$f"
}
trap 'alert "Резервная копия КиноКота не создалась (devbox, $(date "+%d.%m %H:%M")): ошибка в строке $LINENO. Смотрите: journalctl -u kinokot-backup"' ERR

umask 077
mkdir -p "$BACKUP_DIR" "$BACKUP_DIR/.outgoing"
cd "$COMPOSE_DIR"
ts=$(date +%Y%m%d-%H%M)
dc() { docker compose exec -T postgres "$@"; }

dump() {  # dump <kind> <pg_dump args...>
  local kind=$1; shift
  local out="$BACKUP_DIR/kinokot-$kind-$ts.dump"
  dc pg_dump -U kinokot -d kinokot -Fc -Z6 "$@" > "$out.part"
  dc pg_restore --list < "$out.part" > /dev/null          # файл читается — значит, не обрезан
  mv "$out.part" "$out"
  age -r "$AGE_RECIPIENT" -o "$BACKUP_DIR/.outgoing/$(basename "$out").age" "$out"
  echo "$(basename "$out"): $(du -h "$out" | cut -f1)"
}

dump data --exclude-table-data=frames --exclude-table-data=actor_faces
if [ "$(date +%u)" = 7 ] || ! ls "$BACKUP_DIR"/kinokot-index-*.dump >/dev/null 2>&1; then
  dump index --data-only -t frames -t actor_faces
fi

# Выгрузка на VPS: сначала .part, потом переименование — недокачанный файл не выглядит готовым
batch=""
for f in "$BACKUP_DIR"/.outgoing/*.age; do
  [ -e "$f" ] || continue
  n=$(basename "$f")
  batch+="put $f files/$n.part"$'\n'"rename files/$n.part files/$n"$'\n'
done
if [ -n "$batch" ]; then
  printf '%s' "$batch" | "${SFTP[@]}"
  rm -f "$BACKUP_DIR"/.outgoing/*.age
fi

# Ротация: локально и на VPS
for n in $(ls -1 "$BACKUP_DIR" | python3 "$HERE/rotate.py"); do rm -f "$BACKUP_DIR/$n"; done
remote=$(echo "ls -1 files" | "${SFTP[@]}" | sed 's#^files/##' | grep -v '^sftp>' || true)
del=$(printf '%s\n' "$remote" | python3 "$HERE/rotate.py")
if [ -n "$del" ]; then
  printf '%s\n' "$del" | sed 's#^#rm files/#' | "${SFTP[@]}" > /dev/null
fi
echo "Готово. Локально: $(ls "$BACKUP_DIR" | grep -c dump), на VPS: $(printf '%s\n' "$remote" | grep -c '\.age$') (до ротации)"
