"""Сервис «vision»: отпечатки (эмбеддинги) кадров моделью SigLIP на GPU.

Работает в LXC 120 рядом с Ollama. В интернет не ходит (кроме первой загрузки модели с Hugging Face):
картинки присылает бот, сервис возвращает нормированные векторы.

  GET  /health          → модель, размерность, устройство, есть ли модель лиц
  POST /embed (files[]) → {"vectors": [[...], ...]} в том же порядке
  POST /faces (files[]) → {"faces": [[{"embedding", "score", "area"}, ...], ...]} — до 3 крупнейших лиц на картинку

Лица (InsightFace buffalo_l, лицензия только для некоммерческого использования) нужны боту как скрытая подсказка:
поднять в выдаче фильмы с похожим актёром. Сервис ничего не сохраняет — ни картинки, ни отпечатки.
"""
import io
import logging
import os
import time

import open_clip
import torch
from fastapi import FastAPI, File, HTTPException, UploadFile
from PIL import Image, UnidentifiedImageError

MODEL = os.getenv("VISION_MODEL", "ViT-SO400M-14-SigLIP-384")
PRETRAINED = os.getenv("VISION_PRETRAINED", "webli")
MAX_BATCH = int(os.getenv("VISION_MAX_BATCH", "32"))

logging.basicConfig(level="INFO", format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("vision")

device = "cuda" if torch.cuda.is_available() else "cpu"
dtype = torch.float16 if device == "cuda" else torch.float32
log.info("Загружаю %s (%s) на %s…", MODEL, PRETRAINED, device)
model, _, preprocess = open_clip.create_model_and_transforms(MODEL, pretrained=PRETRAINED)
model = model.to(device=device, dtype=dtype).eval()
with torch.no_grad():  # размерность узнаём на пробной картинке
    DIM = int(model.encode_image(preprocess(Image.new("RGB", (64, 64))).unsqueeze(0).to(device, dtype)).shape[-1])
log.info("Готово: размерность %d", DIM)

FACES = None
if os.getenv("VISION_FACES", "1") == "1":
    try:
        import numpy as np
        import onnxruntime as ort
        from insightface.app import FaceAnalysis

        if hasattr(ort, "preload_dlls"):  # CUDA/cuDNN из pip-пакетов, которые поставил PyTorch
            ort.preload_dlls()
        FACES = FaceAnalysis(name="buffalo_l", root=os.getenv("INSIGHTFACE_HOME", "/opt/vision/insightface"),
                             allowed_modules=["detection", "recognition"],
                             providers=["CUDAExecutionProvider", "CPUExecutionProvider"])
        FACES.prepare(ctx_id=0, det_size=(640, 640))
        log.info("Модель лиц загружена: %s", ort.get_available_providers())
    except Exception:  # noqa: BLE001 — без модели лиц основной сервис должен работать
        log.exception("Модель лиц не загрузилась — /faces недоступен")
        FACES = None

app = FastAPI(title="KinoKot vision")


@app.get("/health")
def health() -> dict:
    return {"model": MODEL, "pretrained": PRETRAINED, "dim": DIM, "device": device, "faces": FACES is not None}


@app.post("/embed")
def embed(files: list[UploadFile] = File(...)) -> dict:  # noqa: B008 — так FastAPI описывает загрузку файлов
    if not files or len(files) > MAX_BATCH:
        raise HTTPException(400, f"Нужно от 1 до {MAX_BATCH} картинок")
    started = time.perf_counter()
    tensors = []
    for f in files:
        try:
            img = Image.open(io.BytesIO(f.file.read())).convert("RGB")
        except (UnidentifiedImageError, OSError) as exc:
            raise HTTPException(400, f"{f.filename}: не картинка") from exc
        tensors.append(preprocess(img))
    batch = torch.stack(tensors).to(device=device, dtype=dtype)
    with torch.no_grad():
        vecs = model.encode_image(batch)
        vecs = torch.nn.functional.normalize(vecs.float(), dim=-1)
    log.info("embed: %d шт. за %.0f мс", len(files), (time.perf_counter() - started) * 1000)
    return {"dim": DIM, "vectors": vecs.cpu().tolist()}


@app.post("/faces")
def faces(files: list[UploadFile] = File(...)) -> dict:  # noqa: B008
    if FACES is None:
        raise HTTPException(503, "Модель лиц не загружена")
    if not files or len(files) > MAX_BATCH:
        raise HTTPException(400, f"Нужно от 1 до {MAX_BATCH} картинок")
    result = []
    for f in files:
        try:
            img = Image.open(io.BytesIO(f.file.read())).convert("RGB")
        except (UnidentifiedImageError, OSError) as exc:
            raise HTTPException(400, f"{f.filename}: не картинка") from exc
        found = FACES.get(np.asarray(img)[:, :, ::-1])  # InsightFace ждёт BGR
        items = []
        for face in found:
            x1, y1, x2, y2 = face.bbox
            area = float(max(x2 - x1, 0) * max(y2 - y1, 0))
            if face.det_score >= 0.6 and min(x2 - x1, y2 - y1) >= 40:
                items.append({"embedding": face.normed_embedding.astype(float).tolist(),
                              "score": float(face.det_score), "area": area})
        items.sort(key=lambda i: -i["area"])
        result.append(items[:3])
    return {"faces": result}
