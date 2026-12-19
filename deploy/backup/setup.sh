#!/usr/bin/env bash
# Установка резервного копирования. Запускать на devbox один раз: ./deploy/backup/setup.sh
#  1) ключ SSH для выгрузки и пара ключей age для шифрования;
#  2) на VPS — пользователь kbackup: только SFTP в /srv/kbackup/files, без shell;
#  3) таймеры systemd: копия каждую ночь в 03:30, проверка восстановления 1-го числа в 05:00;
#  4) первая копия прямо сейчас.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
cd "$HERE"
command -v age >/dev/null || sudo apt-get install -y age
[ -f backup.env ] || cp backup.env.example backup.env
source ./backup.env
VPS_ADMIN="${VPS_ADMIN:-vagan@$VPS_HOST}"

[ -f "$SSH_KEY" ] || ssh-keygen -q -t ed25519 -N "" -f "$SSH_KEY" -C "kinokot-backup@$(hostname)"

SECRET="$HOME/kinokot-backup-age-SECRET.txt"
if [ -z "$AGE_RECIPIENT" ]; then
  age-keygen -o "$SECRET" 2>/dev/null
  chmod 600 "$SECRET"
  AGE_RECIPIENT=$(age-keygen -y "$SECRET")
  sed -i "s|^AGE_RECIPIENT=.*|AGE_RECIPIENT=\"$AGE_RECIPIENT\"|" backup.env
fi

echo "== VPS: пользователь kbackup (только SFTP)"
ssh "$VPS_ADMIN" "sudo bash -s -- '$(cat "$SSH_KEY.pub")'" <<'REMOTE'
set -e
PUB="$1"
id kbackup >/dev/null 2>&1 || adduser --system --group --shell /usr/sbin/nologin --home /home/kbackup kbackup >/dev/null
install -d -m 755 -o root -g root /srv/kbackup
install -d -m 700 -o kbackup -g kbackup /srv/kbackup/files
install -d -m 700 -o kbackup -g kbackup /home/kbackup/.ssh
echo "restrict $PUB" > /home/kbackup/.ssh/authorized_keys
chown kbackup:kbackup /home/kbackup/.ssh/authorized_keys && chmod 600 /home/kbackup/.ssh/authorized_keys
cat > /etc/ssh/sshd_config.d/50-kbackup.conf <<CONF
Match User kbackup
    ChrootDirectory /srv/kbackup
    ForceCommand internal-sftp
    AllowTcpForwarding no
    X11Forwarding no
    PermitTTY no
Match all
CONF
sshd -t && systemctl reload ssh
echo "VPS готов: /srv/kbackup/files"
REMOTE

echo "== Таймеры systemd на devbox"
sudo tee /etc/systemd/system/kinokot-backup.service >/dev/null <<UNIT
[Unit]
Description=KinoKot: резервная копия базы
After=docker.service network-online.target
Wants=network-online.target

[Service]
Type=oneshot
User=$USER
ExecStart=$HERE/kinokot-backup.sh
UNIT
sudo tee /etc/systemd/system/kinokot-backup.timer >/dev/null <<'UNIT'
[Unit]
Description=KinoKot: резервная копия каждую ночь

[Timer]
OnCalendar=*-*-* 03:30 Europe/Moscow
Persistent=true
RandomizedDelaySec=5min

[Install]
WantedBy=timers.target
UNIT
sudo tee /etc/systemd/system/kinokot-restore-test.service >/dev/null <<UNIT
[Unit]
Description=KinoKot: проверка восстановления из копии
After=docker.service

[Service]
Type=oneshot
User=$USER
ExecStart=$HERE/kinokot-restore-test.sh
UNIT
sudo tee /etc/systemd/system/kinokot-restore-test.timer >/dev/null <<'UNIT'
[Unit]
Description=KinoKot: проверка восстановления раз в месяц

[Timer]
OnCalendar=*-*-01 05:00 Europe/Moscow
Persistent=true

[Install]
WantedBy=timers.target
UNIT
sudo systemctl daemon-reload
sudo systemctl enable --now kinokot-backup.timer kinokot-restore-test.timer

echo "== Первая копия"
sudo systemctl start kinokot-backup.service
journalctl -u kinokot-backup -n 8 --no-pager -o cat
echo "== Проверка восстановления"
sudo systemctl start kinokot-restore-test.service
journalctl -u kinokot-restore-test -n 3 --no-pager -o cat

if [ -f "$SECRET" ]; then
  cat <<MSG

=================================================================
СЕКРЕТНЫЙ КЛЮЧ для расшифровки копий с VPS: $SECRET
1) Сохраните содержимое файла в KeePass (запись «КиноКот — ключ резервных копий»).
2) Проверьте, что им расшифровывается копия с VPS:
     $HERE/decrypt-test.sh $SECRET
3) Удалите файл с devbox:  shred -u $SECRET
Без этого ключа копии на VPS не прочитать — ни вам, ни тому, кто взломает VPS.
=================================================================
MSG
fi
