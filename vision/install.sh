#!/bin/bash
# Установка сервиса vision в LXC 120 (запускать внутри контейнера из /opt/vision).
set -euo pipefail
cd /opt/vision
apt-get update -qq
apt-get install -y -qq python3-venv python3-pip python3-dev build-essential curl libxcb1 libgl1 libglib2.0-0 >/dev/null
[ -d venv ] || python3 -m venv venv
echo ">>> PyTorch с CUDA (~3 ГБ, несколько минут)…"
venv/bin/pip install -q --upgrade pip
venv/bin/pip install -q torch torchvision --index-url https://download.pytorch.org/whl/cu128
echo ">>> open_clip, FastAPI, InsightFace (сборка insightface — пара минут)…"
venv/bin/pip install -q --retries 10 -r requirements.txt
# insightface тянет и CPU-версию onnxruntime — она перекрывает GPU-версию, оставляем только onnxruntime-gpu
venv/bin/pip uninstall -y -q onnxruntime || true
venv/bin/pip install -q --force-reinstall --no-deps onnxruntime-gpu
venv/bin/python -c "import torch; print('CUDA:', torch.cuda.is_available(), torch.cuda.get_device_name(0) if torch.cuda.is_available() else '')"
cp vision.service /etc/systemd/system/vision.service
systemctl daemon-reload
systemctl enable --now vision
echo ">>> Сервис запущен. Первая загрузка модели (~1,7 ГБ с Hugging Face) займёт пару минут:"
echo "    journalctl -u vision -f"
