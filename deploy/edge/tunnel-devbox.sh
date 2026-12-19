#!/usr/bin/env bash
# Обратный SSH-туннель devbox → VPS: открывает на VPS 127.0.0.1:8090 (API дома) и 127.0.0.1:2222 (SSH devbox).
#   ./tunnel-devbox.sh key            — создать ключ туннеля ~/.ssh/kinokot_tunnel (публичную часть — в edge-setup.sh)
#   ./tunnel-devbox.sh <IP VPS>       — установить и запустить службу kinokot-tunnel (autossh, автоперезапуск)
set -euo pipefail
KEY="$HOME/.ssh/kinokot_tunnel"
if [ "${1:-}" = "key" ]; then
  [ -f "$KEY" ] || ssh-keygen -t ed25519 -N "" -C kinokot-tunnel -f "$KEY"
  cat "$KEY.pub"; exit 0
fi
VPS_IP="${1:?Использование: $0 key | <IP VPS>}"
command -v autossh >/dev/null || { sudo apt-get update -q && sudo apt-get -y -q install autossh; }
ssh-keyscan -H "$VPS_IP" >> "$HOME/.ssh/known_hosts" 2>/dev/null
sudo tee /etc/systemd/system/kinokot-tunnel.service >/dev/null <<UNIT
[Unit]
Description=КиноКот: обратный SSH-туннель на VPS (кинокот.рф → API дома)
After=network-online.target docker.service
Wants=network-online.target

[Service]
User=$USER
Environment=AUTOSSH_GATETIME=0
ExecStart=/usr/bin/autossh -M 0 -N -o ServerAliveInterval=15 -o ServerAliveCountMax=3 -o ExitOnForwardFailure=yes -i $KEY -R 127.0.0.1:8090:192.168.0.128:8090 -R 127.0.0.1:2222:127.0.0.1:22 tunnel@$VPS_IP
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
UNIT
sudo systemctl daemon-reload && sudo systemctl enable --now kinokot-tunnel
sleep 5 && systemctl is-active kinokot-tunnel
