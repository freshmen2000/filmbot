#!/usr/bin/env bash
# Настройка VPS-входа КиноКота. Запускать на VPS от root, один раз (повторный запуск безопасен):
#   sudo ACME_EMAIL=<почта> ./edge-setup.sh "<публичный SSH-ключ туннеля devbox>"
# Делает: пользователь vagan (только ключ), запрет входа root и по паролю, swap, ufw, fail2ban,
# пользователь tunnel (только проброс 127.0.0.1:8090 и :2222), Caddy с HTTPS.
# WireGuard не используем: в России его поток обрывается через несколько минут, SSH работает стабильно.
set -euo pipefail
TUNNEL_PUB="${1:?Укажите публичный SSH-ключ туннеля (вывод ./tunnel-devbox.sh key) первым аргументом}"
ACME_EMAIL="${ACME_EMAIL:?Укажите почту для Let’s Encrypt: ACME_EMAIL=... ./edge-setup.sh <ключ>}"
USER_NAME=vagan
HERE="$(cd "$(dirname "$0")" && pwd)"
export DEBIAN_FRONTEND=noninteractive

echo "== Пакеты"
apt-get update -q
apt-get -y -q upgrade
apt-get -y -q install ufw fail2ban unattended-upgrades curl gpg \
  debian-keyring debian-archive-keyring apt-transport-https

echo "== Пользователь $USER_NAME (вход только по ключу)"
id "$USER_NAME" >/dev/null 2>&1 || adduser --disabled-password --gecos "" "$USER_NAME"
usermod -aG sudo "$USER_NAME"
echo "$USER_NAME ALL=(ALL) NOPASSWD:ALL" > "/etc/sudoers.d/90-$USER_NAME"
chmod 440 "/etc/sudoers.d/90-$USER_NAME"
install -d -m 700 -o "$USER_NAME" -g "$USER_NAME" "/home/$USER_NAME/.ssh"
KEYS="/home/$USER_NAME/.ssh/authorized_keys"
touch "$KEYS"
cat /root/.ssh/authorized_keys "$KEYS" 2>/dev/null | sort -u > "$KEYS.new" && mv "$KEYS.new" "$KEYS"
chown "$USER_NAME:$USER_NAME" "$KEYS" && chmod 600 "$KEYS"
if [ ! -s "$KEYS" ]; then
  echo "!! Нет ни одного SSH-ключа — сначала добавьте ключ (ssh-copy-id root@<IP>), иначе потеряете доступ"; exit 1
fi

echo "== SSH: без root и без паролей"
cat > /etc/ssh/sshd_config.d/00-hardening.conf <<CONF
PermitRootLogin no
PasswordAuthentication no
KbdInteractiveAuthentication no
CONF
sshd -t && systemctl reload ssh

echo "== Swap 1 ГБ"
if ! swapon --show | grep -q .; then
  fallocate -l 1G /swapfile && chmod 600 /swapfile && mkswap /swapfile >/dev/null && swapon /swapfile
  grep -q '^/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi

echo "== fail2ban"
cat > /etc/fail2ban/jail.local <<CONF
[sshd]
enabled = true
maxretry = 5
bantime = 1h
CONF
systemctl enable fail2ban >/dev/null && systemctl restart fail2ban

echo "== Пользователь tunnel: только обратный проброс портов"
id tunnel >/dev/null 2>&1 || adduser --system --group --shell /usr/sbin/nologin --home /home/tunnel tunnel
install -d -m 700 -o tunnel -g tunnel /home/tunnel/.ssh
echo "restrict,port-forwarding,permitlisten=\"127.0.0.1:8090\",permitlisten=\"127.0.0.1:2222\" $TUNNEL_PUB" \
  > /home/tunnel/.ssh/authorized_keys
chown tunnel:tunnel /home/tunnel/.ssh/authorized_keys && chmod 600 /home/tunnel/.ssh/authorized_keys

echo "== Файрвол: 22, 80, 443"
ufw default deny incoming >/dev/null
ufw default allow outgoing >/dev/null
for rule in 22/tcp 80/tcp 443/tcp 443/udp; do ufw allow "$rule" >/dev/null; done
ufw --force enable >/dev/null

echo "== Caddy"
if ! command -v caddy >/dev/null; then
  curl -1sLf https://dl.cloudsmith.io/public/caddy/stable/gpg.key | gpg --dearmor --yes -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
  curl -1sLf https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt > /etc/apt/sources.list.d/caddy-stable.list
  apt-get update -q && apt-get -y -q install caddy
fi
install -d /var/www/kinokot
cp -r "$HERE/site/." /var/www/kinokot/
sed "s|__ACME_EMAIL__|$ACME_EMAIL|" "$HERE/Caddyfile" > /etc/caddy/Caddyfile
caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile >/dev/null
systemctl enable caddy >/dev/null && systemctl restart caddy

echo
echo "Готово. Дальше на devbox: ./tunnel-devbox.sh <IP этого VPS>"
