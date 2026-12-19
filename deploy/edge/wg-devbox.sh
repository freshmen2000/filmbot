#!/usr/bin/env bash
# Туннель WireGuard с devbox на VPS (devbox подключается сам, изнутри дома — входящие порты дома не нужны).
#   sudo ./wg-devbox.sh init                      — установить WireGuard, создать ключ, показать публичный ключ
#   sudo ./wg-devbox.sh up <ключ VPS> <IP VPS>     — поднять туннель 10.77.0.2 ↔ 10.77.0.1 и включить автозапуск
set -euo pipefail
case "${1:-}" in
  init)
    command -v wg >/dev/null || { apt-get update -q && apt-get -y -q install wireguard; }
    umask 077
    [ -f /etc/wireguard/devbox.key ] || wg genkey > /etc/wireguard/devbox.key
    echo "DEVBOX_PUBKEY=$(wg pubkey < /etc/wireguard/devbox.key)"
    ;;
  up)
    VPS_PUB="${2:?Нужен публичный ключ VPS}"
    VPS_IP="${3:?Нужен IP VPS}"
    umask 077
    cat > /etc/wireguard/wg0.conf <<CONF
[Interface]
Address = 10.77.0.2/24
PrivateKey = $(cat /etc/wireguard/devbox.key)

[Peer]
# VPS (Москва): кинокот.рф → Caddy → сюда (192.168.0.128:8090)
PublicKey = $VPS_PUB
Endpoint = $VPS_IP:51820
AllowedIPs = 10.77.0.1/32
PersistentKeepalive = 25
CONF
    systemctl enable wg-quick@wg0 >/dev/null
    systemctl restart wg-quick@wg0
    sleep 2
    wg show wg0 | sed -E 's/(private key: ).*/\1(скрыт)/'
    ping -c 3 -W 2 10.77.0.1 && echo "Туннель работает ✅"
    ;;
  *)
    echo "Использование: $0 init | up <ключ VPS> <IP VPS>"; exit 1;;
esac
