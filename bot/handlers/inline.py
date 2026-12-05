"""Inline-режим: «📤 Поделиться» и поиск фильмов из любого чата через @KinoKot4u_bot.

- Запрос `m:<id>` (кнопка «Поделиться» в карточке) → один пункт-строка «📤 Отправить …»: так сразу видно,
  что на него нужно нажать. В чат уходит сообщение с большим постером (превью ссылки над текстом).
- Обычный текст → лента постеров с результатами поиска.
- Пустой запрос → популярные фильмы.
"""
from aiogram import Bot, Router
from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InlineQuery,
    InlineQueryResultArticle,
    InlineQueryResultPhoto,
    InputTextMessageContent,
    LinkPreviewOptions,
)
from redis.asyncio import Redis

from ..tmdb import IMG_BASE, TMDB, TMDBError
from ..ui import cut, share_caption, year_of
from .kinoquiz import DUEL_QUESTIONS, create_duel, duel_invite_kb, duel_invite_text

router = Router(name="inline")

THUMB_BASE = "https://image.tmdb.org/t/p/w185"
MAX_RESULTS = 10


def open_kb(username: str, mid: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(
        text="🐈‍⬛ Открыть в КиноКоте", url=f"https://t.me/{username}?start=m_{mid}")]])


def share_result(d: dict, username: str) -> InlineQueryResultArticle:
    title = d.get("title") or d.get("original_title") or "Фильм"
    year = year_of(d)
    rating = f"★ {d.get('vote_average', 0):.1f} · " if d.get("vote_count") else ""
    poster = d.get("poster_path")
    return InlineQueryResultArticle(
        id=f"share-{d['id']}",
        title=f"📤 Отправить «{cut(title, 40)}»" + (f" ({year})" if year else ""),
        description=f"{rating}Нажми, чтобы отправить карточку фильма",
        thumbnail_url=THUMB_BASE + poster if poster else None,
        input_message_content=InputTextMessageContent(
            message_text=share_caption(d, username),
            parse_mode="HTML",
            # Постер показывается крупным превью над текстом
            link_preview_options=LinkPreviewOptions(
                url=IMG_BASE + poster, prefer_large_media=True, show_above_text=True,
            ) if poster else LinkPreviewOptions(is_disabled=True),
        ),
        reply_markup=open_kb(username, d["id"]),
    )


def poster_result(m: dict, username: str) -> InlineQueryResultPhoto:
    return InlineQueryResultPhoto(
        id=str(m["id"]),
        photo_url=IMG_BASE + m["poster_path"],
        thumbnail_url=THUMB_BASE + m["poster_path"],
        title=m.get("title"),
        caption=share_caption(m, username),
        parse_mode="HTML",
        reply_markup=open_kb(username, m["id"]),
    )


DUEL_WORDS = {"дуэль", "duel", "вызов", "квиз", "кинодуэль"}


async def duel_result(query: InlineQuery, redis: Redis) -> InlineQueryResultArticle:
    name = query.from_user.first_name or "Киноман"
    duel_id = await create_duel(redis, query.from_user.id, name)
    return InlineQueryResultArticle(
        id=f"duel-{duel_id}",
        title="⚔️ Вызвать на КиноДуэль",
        description=f"{DUEL_QUESTIONS} вопросов о кино: кто ответит лучше?",
        input_message_content=InputTextMessageContent(message_text=duel_invite_text(name), parse_mode="HTML",
                                                      link_preview_options=LinkPreviewOptions(is_disabled=True)),
        reply_markup=duel_invite_kb(duel_id),
    )


@router.inline_query()
async def on_inline(query: InlineQuery, tmdb: TMDB, bot: Bot, redis: Redis) -> None:
    text = query.query.strip()
    me = await bot.me()

    if text.lower() in DUEL_WORDS:
        # Каждый раз новая дуэль: кэш отключён, результат личный.
        await query.answer([await duel_result(query, redis)], cache_time=0, is_personal=True)
        return

    if text.startswith("m:") and text[2:].isdigit():
        try:
            d = await tmdb.movie(int(text[2:]))
        except TMDBError:
            await query.answer([], cache_time=5)
            return
        await query.answer([share_result(d, me.username)], cache_time=300, is_personal=False)
        return

    try:
        if len(text) >= 2:
            movies = (await tmdb.search(text)).get("results", [])
        else:
            movies = (await tmdb.discover({"sort_by": "popularity.desc", "vote_count.gte": 500}, 1)).get("results", [])
    except TMDBError:
        movies = []

    results = [poster_result(m, me.username) for m in movies if m.get("poster_path")][:MAX_RESULTS]
    await query.answer(results, cache_time=300, is_personal=False)
