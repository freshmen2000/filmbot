"""Поиск фильма свободным текстом и случайный фильм."""
from html import escape

from aiogram import F, Router
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, Message

from ..db import DB
from ..tmdb import TMDB
from ..ui import BTN_RANDOM, MENU_TEXTS, CardCb, send_card, year_of

router = Router(name="search")

MAX_RESULTS = 8


@router.message(Command("random"))
@router.message(F.text == BTN_RANDOM)
async def cmd_random(message: Message, state: FSMContext, db: DB, tmdb: TMDB) -> None:
    await state.set_state(None)
    picked = await tmdb.random_movie(await db.library_ids(message.from_user.id))
    if not picked:
        await message.answer("Не получилось подобрать фильм, попробуй ещё раз 🙏")
        return
    d = await tmdb.movie(picked["id"])
    await send_card(message, d, await db.get_status(message.from_user.id, d["id"]), "rnd")


@router.message(StateFilter(None), F.text, ~F.text.in_(MENU_TEXTS), ~F.text.startswith("/"))
async def on_search(message: Message, tmdb: TMDB) -> None:
    query = message.text.strip()[:100]
    data = await tmdb.search(query)
    results = sorted(data.get("results", []), key=lambda m: m.get("popularity", 0), reverse=True)[:MAX_RESULTS]
    if not results:
        await message.answer(f"По запросу «{escape(query)}» ничего не нашлось 😿\nПопробуй другое написание "
                             "или оригинальное название.")
        return
    rows = []
    for m in results:
        label = (m.get("title") or m.get("original_title") or "Без названия")
        if year_of(m):
            label += f" ({year_of(m)})"
        if m.get("vote_count"):
            label += f" · ★{m.get('vote_average', 0):.1f}"
        rows.append([InlineKeyboardButton(
            text=label, callback_data=CardCb(action="open", mid=m["id"], origin="srch").pack())])
    await message.answer(f"🔍 Нашёл по запросу «{escape(query)}»:",
                         reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
