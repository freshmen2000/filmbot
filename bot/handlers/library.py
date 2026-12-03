"""«Мои фильмы»: вкладки «Посмотреть позже» и «Просмотрено», статистика."""
from html import escape
from math import ceil

from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from ..db import DB, PAGE_SIZE
from ..ui import BTN_LIBRARY, CardCb, LibCb, fmt_runtime

router = Router(name="library")

TABS = {"want": "🔖 Посмотреть позже", "watched": "✅ Просмотрено"}


async def library_view(db: DB, uid: int, tab: str, page: int) -> tuple[str, InlineKeyboardMarkup]:
    counts = await db.library_counts(uid)
    pages = max(ceil(counts[tab] / PAGE_SIZE), 1)
    page = min(max(page, 0), pages - 1)
    items = await db.library_page(uid, tab, page)

    rows = [[
        InlineKeyboardButton(text=("• " if t == tab else "") + f"{label} ({counts[t]})",
                             callback_data=LibCb(tab=t, page=0).pack())
        for t, label in TABS.items()
    ]]
    for it in items:
        label = it["title"] + (f" ({it['year']})" if it["year"] else "")
        if tab == "watched" and it["rating"]:
            label += f" · ★{it['rating']}"
        rows.append([InlineKeyboardButton(
            text=label, callback_data=CardCb(action="open", mid=it["tmdb_id"], origin="lib").pack())])
    if pages > 1:
        rows.append([
            InlineKeyboardButton(text="◀", callback_data=LibCb(tab=tab, page=(page - 1) % pages).pack()),
            InlineKeyboardButton(text=f"{page + 1} / {pages}", callback_data=LibCb(tab=tab, page=page).pack()),
            InlineKeyboardButton(text="▶", callback_data=LibCb(tab=tab, page=(page + 1) % pages).pack()),
        ])
    rows.append([InlineKeyboardButton(text="📊 Моя статистика", callback_data=LibCb(tab="stats", page=0).pack())])

    text = "<b>📚 Мои фильмы</b>\n\n"
    if not items:
        text += ("Здесь пока пусто. Добавляй фильмы кнопкой «🔖 Посмотреть позже»."
                 if tab == "want" else "Здесь появятся фильмы, которые ты отметишь как просмотренные.")
    else:
        text += "Нажми на фильм, чтобы открыть карточку."
    return text, InlineKeyboardMarkup(inline_keyboard=rows)


async def stats_view(db: DB, uid: int) -> tuple[str, InlineKeyboardMarkup]:
    s = await db.stats(uid)
    back = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="← К моим фильмам", callback_data=LibCb(tab="watched", page=0).pack()),
    ]])
    if not s["films"]:
        return "<b>📊 Моя статистика</b>\n\nОтметь хотя бы один фильм как просмотренный — и здесь появятся цифры.", back
    lines = [
        "<b>📊 Моя статистика</b>\n",
        f"🎬 Посмотрено фильмов: <b>{s['films']}</b>",
    ]
    if s["minutes"]:
        lines.append(f"⏱ Время в кино: <b>{fmt_runtime(s['minutes'])}</b>")
    if s["avg_rating"]:
        lines.append(f"⭐ Средняя оценка: <b>{s['avg_rating']:.1f}</b>")
    if s["top_genre"]:
        lines.append(f"🎞 Любимый жанр: <b>{escape(s['top_genre'])}</b>")
    if s["best"]:
        lines.append(f"🏆 Лучший фильм: <b>{escape(s['best']['title'])}</b> ({s['best']['rating']}/10)")
    return "\n".join(lines), back


@router.message(Command("list"))
@router.message(F.text == BTN_LIBRARY)
async def cmd_library(message: Message, state: FSMContext, db: DB) -> None:
    await state.set_state(None)
    text, kb = await library_view(db, message.from_user.id, "want", 0)
    await message.answer(text, reply_markup=kb)


@router.callback_query(LibCb.filter())
async def on_library(cb: CallbackQuery, callback_data: LibCb, db: DB) -> None:
    if callback_data.tab == "stats":
        text, kb = await stats_view(db, cb.from_user.id)
    else:
        text, kb = await library_view(db, cb.from_user.id, callback_data.tab, callback_data.page)
    try:
        await cb.message.edit_text(text, reply_markup=kb)
    except TelegramBadRequest as exc:
        if "message is not modified" not in str(exc):
            raise
    await cb.answer()
