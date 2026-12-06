"""Поиск фильма по кадру: 1–3 скриншота (можно альбомом) → самые похожие фильмы из индекса."""
import asyncio
import io
import json
import logging
import re
import uuid
from html import escape

from aiogram import Bot, F, Router
from aiogram.filters import Command, StateFilter
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from redis.asyncio import Redis

from ..config import Config
from ..db import DB
from ..faces import face_hints
from ..tmdb import TMDB
from ..ui import CardCb, FrameFbCb, send_card
from ..vision import MAYBE, SURE, Vision, VisionError, index_stats, search_frames

log = logging.getLogger(__name__)
router = Router(name="frames")

MAX_FRAMES = 3
FACE_GATE = 0.65  # ниже — скорее не кадр из фильма (фото человека и т. п.): лица не используем
ALBUM_WAIT = 1.5  # секунд ждём остальные фото альбома

_albums: dict[str, list[Message]] = {}


@router.message(StateFilter(None), F.chat.type == "private", F.photo)
async def on_photo(message: Message, bot: Bot, db: DB, tmdb: TMDB, redis: Redis, vision: Vision | None) -> None:
    if message.media_group_id:
        group = _albums.setdefault(message.media_group_id, [])
        group.append(message)
        if len(group) > 1:
            return  # альбом обработает первое сообщение
        await asyncio.sleep(ALBUM_WAIT)
        messages = _albums.pop(message.media_group_id, [message])
    else:
        messages = [message]
    await find_by_frames(message, messages[:MAX_FRAMES], bot, db, tmdb, redis, vision)


def feedback_kb(search_id: str, has_alternatives: bool) -> InlineKeyboardMarkup:
    row = [InlineKeyboardButton(text="✅ Угадал", callback_data=FrameFbCb(s=search_id, v="ok").pack())]
    if has_alternatives:
        row.append(InlineKeyboardButton(text="🔸 Есть ниже", callback_data=FrameFbCb(s=search_id, v="alt").pack()))
    row.append(InlineKeyboardButton(text="❌ Не то", callback_data=FrameFbCb(s=search_id, v="no").pack()))
    return InlineKeyboardMarkup(inline_keyboard=[row])


async def find_by_frames(message: Message, messages: list[Message], bot: Bot, db: DB, tmdb: TMDB, redis: Redis,
                         vision: Vision | None) -> None:
    if vision is None:
        await message.answer("Поиск по кадру пока выключен 🙏")
        return
    movies, frames = await index_stats(db)
    if not frames:
        await message.answer("Поиск по кадру ещё готовится: индекс кадров пуст. Загляни чуть позже 🙏")
        return
    n = len(messages)
    status = await message.answer(f"🔎 Ищу фильм по {'кадру' if n == 1 else f'{n} кадрам'} "
                                  f"среди {movies:,} фильмов…".replace(",", " "))
    images = []
    for m in messages:
        buf = io.BytesIO()
        await bot.download(m.photo[-1], destination=buf)
        images.append(buf.getvalue())
    try:
        vectors = await vision.embed(images)
        found = await search_frames(db, vectors)
    except VisionError:
        await status.edit_text("Сервис распознавания сейчас не отвечает. Попробуй через пару минут 🙏")
        return
    # Подсказка по лицам — только если это похоже на кадр из фильма (есть заметное совпадение по кадру).
    # Имя актёра не показываем: оно лишь поднимает в выдаче фильмы с похожим актёром.
    if found and found[0]["best"] >= FACE_GATE:
        try:
            hints = await face_hints(db, await vision.faces(images))
            if hints:
                found = await search_frames(db, vectors, hints=hints)
        except VisionError:
            pass  # модель лиц недоступна — работаем без подсказки

    if not found or found[0]["best"] < MAYBE:
        await status.edit_text(
            "Не узнаю этот кадр 😿\n\nЛучше всего получается с кадрами из известных фильмов: без рамок, "
            "подписей и интерфейса плеера. Можно прислать альбом из 2–3 кадров — так точнее.")
        return

    top, others = found[0], found[1:4]
    sure = top["best"] >= SURE and (len(found) == 1 or top["score"] - found[1]["score"] >= 0.03)
    rest = [o for o in others if o["best"] >= MAYBE]
    search_id = uuid.uuid4().hex[:12]
    await redis.set(f"fsearch:{search_id}", json.dumps({"n": n, "sure": sure, "found": found}, ensure_ascii=False),
                    ex=3 * 86400)
    d = await tmdb.movie(top["tmdb_id"])
    title = f"<b>{escape(top['title'])}</b>" + (f" ({top['year']})" if top["year"] else "")
    series = await series_name(tmdb, d, rest)
    if series and sure:
        head = f"🎯 Это «{escape(series)}», скорее всего — {title}"
    elif series:
        head = f"🤔 Похоже на фильм из серии «{escape(series)}», больше всего — на {title}"
    else:
        head = f"🎯 Похоже, это {title}" if sure else f"🤔 Не уверен, но больше всего похоже на {title}"
    hint = "" if sure or n >= MAX_FRAMES else "\nПришли ещё 1–2 кадра из этого фильма альбомом — так я буду точнее."
    await status.edit_text(f"{head}{hint}\n<i>Угадал? Ответ поможет мне точнее узнавать кадры.</i>",
                           reply_markup=feedback_kb(search_id, bool(rest)))
    await send_card(message, d, await db.get_status(message.from_user.id, d["id"]), "srch")

    if rest:
        rows = [[InlineKeyboardButton(
            text=f"🎬 {o['title']}" + (f" ({o['year']})" if o["year"] else ""),
            callback_data=CardCb(action="open", mid=o["tmdb_id"], origin="srch").pack())] for o in rest]
        await message.answer("Ещё возможные варианты:", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))


async def series_name(tmdb: TMDB, top: dict, rest: list[dict]) -> str | None:
    """Если среди вариантов есть другие части той же серии (коллекции TMDB) — её название."""
    collection = top.get("belongs_to_collection") or {}
    if not collection.get("id") or not rest:
        return None
    for other in rest[:3]:
        od = await tmdb.movie(other["tmdb_id"])
        if (od.get("belongs_to_collection") or {}).get("id") == collection["id"]:
            name = collection.get("name") or ""
            return re.sub(r"\s*[(\-—–:]?\s*(коллекция|collection)\)?\s*$", "", name, flags=re.I).strip() or None
    return None


VERDICTS = {"ok": "✅ Спасибо! Записал, что угадал.", "alt": "🔸 Спасибо! Учту, что верный был среди вариантов.",
            "no": "❌ Спасибо, учту. Попробуй прислать 2–3 разных кадра альбомом — так точнее."}


@router.callback_query(FrameFbCb.filter())
async def on_feedback(cb: CallbackQuery, callback_data: FrameFbCb, db: DB, redis: Redis) -> None:
    key = f"fsearch:{callback_data.s}"
    raw = await redis.get(key)
    if not raw or callback_data.v not in VERDICTS:
        await cb.answer("Этот поиск уже устарел")
        return
    await redis.delete(key)  # одна оценка на поиск
    await db.frame_feedback_add(cb.from_user.id, callback_data.v, json.loads(raw))
    first_line = (cb.message.html_text or "").split("\n")[0]
    await cb.message.edit_text(f"{first_line}\n{VERDICTS[callback_data.v]}")
    await cb.answer("Спасибо!")


@router.message(Command("framestats"))
async def frame_stats(message: Message, db: DB, cfg: Config) -> None:
    """Точность поиска по кадру по оценкам пользователей (только для админов из ADMIN_IDS)."""
    if message.from_user.id not in cfg.admin_ids:
        return
    movies, frames = await index_stats(db)
    rows = await db.frame_feedback_stats()
    lines = [f"📊 <b>Поиск по кадру</b>: в индексе {movies} фильмов, {frames} кадров", ""]
    if not rows:
        lines.append("Оценок пока нет.")
    names = {"ok": "угадал", "alt": "в вариантах", "no": "мимо"}
    for r in rows:
        lines.append(f"{'уверен' if r['sure'] else 'не уверен'} · {names[r['verdict']]}: {r['n']} — "
                     f"ср. сходство {r['score']:.3f}, лучший кадр {r['best']:.3f}, отрыв {r['margin']:.3f}")
    total = sum(r["n"] for r in rows)
    ok = sum(r["n"] for r in rows if r["verdict"] == "ok")
    if total:
        lines += ["", f"Точность топ-1: <b>{ok / total:.0%}</b> из {total}"]
    await message.answer("\n".join(lines))
