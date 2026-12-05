"""Карусель из 5 фильмов: выборка из TMDB и отображение в одном сообщении."""
from aiogram.types import Message

from .tmdb import TMDB
from .ui import carousel_caption, carousel_kb, compact, poster_url, render

BATCH = 5
MAX_PAGES_PER_BATCH = 5


async def next_batch(car: dict, tmdb: TMDB, exclude: set[int]) -> list[dict]:
    """Добирает следующие 5 фильмов без повторов и без фильмов из списков пользователя.

    car — состояние карусели в FSM:
      source = "quiz" | "nlq": params, page, total_pages (выдача /discover постранично)
      source = "list": pool, pos (готовый список, например рекомендации)
    """
    shown = set(car.get("shown", []))
    skip = exclude | shown
    batch: list[dict] = []

    if car["source"] in ("quiz", "nlq"):
        for _ in range(MAX_PAGES_PER_BATCH):
            if len(batch) >= BATCH:
                break
            if car["page"] > min(car.get("total_pages", 1), 500):
                car["page"] = 1  # выдача закончилась — идём по кругу
            data = await tmdb.discover(car["params"], car["page"])
            car["total_pages"] = data.get("total_pages") or 1
            for m in data.get("results", []):
                if m["id"] in skip or not m.get("poster_path"):
                    continue
                batch.append(compact(m))
                skip.add(m["id"])
                if len(batch) >= BATCH:
                    break
            car["page"] += 1
    else:
        pool, pos = car["pool"], car.get("pos", 0)
        while pos < len(pool) and len(batch) < BATCH:
            item = pool[pos]
            pos += 1
            if item["id"] not in skip:
                batch.append(item)
                skip.add(item["id"])
        car["pos"] = pos

    car["shown"] = list(shown | {i["id"] for i in batch})
    if batch:
        car["items"], car["idx"] = batch, 0
    return batch


async def show(message: Message, car: dict) -> Message:
    """Показывает текущий фильм карусели. Фото-сообщение редактирует, иначе шлёт новое."""
    item = car["items"][car["idx"]]
    caption = carousel_caption(item, car["idx"], len(car["items"]))
    kb = carousel_kb(car["source"])
    photo = poster_url(item["poster"])
    if message.photo:
        await render(message, photo, caption, kb)
        return message
    return await message.answer_photo(photo, caption=caption, reply_markup=kb)
