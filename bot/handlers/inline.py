"""Inline-режим: «📤 Поделиться» и поиск фильмов из любого чата через @KinoKot4u_bot."""
from aiogram import Bot, Router
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, InlineQuery, InlineQueryResultPhoto

from ..tmdb import IMG_BASE, TMDB, TMDBError
from ..ui import share_caption

router = Router(name="inline")

THUMB_BASE = "https://image.tmdb.org/t/p/w185"
MAX_RESULTS = 10


def open_kb(username: str, mid: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(
        text="🐈‍⬛ Открыть в КиноКоте", url=f"https://t.me/{username}?start=m_{mid}")]])


@router.inline_query()
async def on_inline(query: InlineQuery, tmdb: TMDB, bot: Bot) -> None:
    text = query.query.strip()
    try:
        if text.startswith("m:") and text[2:].isdigit():
            movies = [await tmdb.movie(int(text[2:]))]
        elif len(text) >= 2:
            movies = (await tmdb.search(text)).get("results", [])
        else:
            movies = (await tmdb.discover({"sort_by": "popularity.desc", "vote_count.gte": 500}, 1)).get("results", [])
    except TMDBError:
        movies = []

    me = await bot.me()
    results = [
        InlineQueryResultPhoto(
            id=str(m["id"]),
            photo_url=IMG_BASE + m["poster_path"],
            thumbnail_url=THUMB_BASE + m["poster_path"],
            title=m.get("title"),
            caption=share_caption(m, me.username),
            parse_mode="HTML",
            reply_markup=open_kb(me.username, m["id"]),
        )
        for m in movies if m.get("poster_path")
    ][:MAX_RESULTS]
    await query.answer(results, cache_time=300, is_personal=False)
