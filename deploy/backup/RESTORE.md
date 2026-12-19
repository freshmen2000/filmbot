# Восстановление базы КиноКота из резервной копии

Где копии:
- devbox: `~/backups/kinokot/` (BACKUP_DIR в backup.env) — обычные файлы `.dump`;
- VPS: `/srv/kbackup/files/` — зашифрованные `.dump.age`, расшифровать можно только ключом из KeePass.

Два вида файлов: `kinokot-data-*` — всё важное (аккаунты, списки, оценки), каждую ночь;
`kinokot-index-*` — индекс поиска по кадру (frames, actor_faces), раз в неделю.

## Если devbox жив, база испорчена
    cd ~/filmbot
    docker compose stop bot api
    docker compose exec -T postgres psql -U kinokot -d postgres -c "DROP DATABASE kinokot WITH (FORCE)" -c "CREATE DATABASE kinokot OWNER kinokot"
    docker compose exec -T postgres pg_restore -U kinokot -d kinokot --no-owner < ~/backups/kinokot/kinokot-data-<дата>.dump
    docker compose exec -T postgres pg_restore -U kinokot -d kinokot --no-owner --data-only < ~/backups/kinokot/kinokot-index-<дата>.dump
    docker compose up -d bot api

## Если devbox потерян
1. Поднять filmbot заново (git clone, .env из KeePass, `docker compose up -d postgres`).
2. Секретный ключ age из KeePass сохранить в файл `key.txt`.
3. Скачать с VPS последние копии (под vagan): `sudo cp /srv/kbackup/files/kinokot-*-<дата>.dump.age ~ && sudo chown vagan ~/kinokot-*.age`, затем `scp` на новую машину.
4. Расшифровать: `age -d -i key.txt -o data.dump kinokot-data-<дата>.dump.age` (и так же index).
5. Восстановить командами из раздела выше, затем `shred -u key.txt`.
