#!/bin/bash
# Доустановка модели лиц в уже работающий сервис vision (v2.4). Запускать внутри LXC 120 из /opt/vision.
set -euo pipefail
cd /opt/vision
apt-get update -qq
apt-get install -y -qq python3-dev build-essential libxcb1 libgl1 libglib2.0-0 >/dev/null
echo ">>> InsightFace и onnxruntime-gpu (сборка — пара минут)…"
venv/bin/pip install -q --retries 10 -r requirements.txt
# insightface тянет и CPU-версию onnxruntime — она перекрывает GPU-версию, оставляем только onnxruntime-gpu
venv/bin/pip uninstall -y -q onnxruntime || true
venv/bin/pip install -q --force-reinstall --no-deps onnxruntime-gpu
cp vision.service /etc/systemd/system/vision.service
systemctl daemon-reload
systemctl restart vision
echo ">>> Перезапущено. Модель лиц (~300 МБ) скачается при старте:  journalctl -u vision -f"
