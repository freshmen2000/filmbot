"""/itogi — итоги текущего месяца на сегодня, /settings — включение и выключение ежемесячных итогов."""
from datetime import datetime
from zoneinfo import ZoneInfo

import httpx
from aiogram import Router
from aiogram.filters import Command
from aiogram.filters.callback_data import CallbackData
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from ..db import DB
from ..reports import service

router = Router(name="reports")


class SettingsCb(CallbackData, prefix="set"):
    action: str


def settings_view(enabled: bool) -> tuple[str, InlineKeyboardMarkup]:
    text = (
        "<b>⚙️ Настройки</b>\n\n"
        f"Ежемесячные «Кино-итоги»: <b>{'включены ✅' if enabled else 'выключены'}</b>\n"
        "Приходят 1-го числа в 12:00 по Москве: сколько фильмов ты посмотрел, "
        "фильм и актёр месяца, любимый жанр."
    )
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(
        text="Выключить итоги" if enabled else "Включить итоги",
        callback_data=SettingsCb(action="reports").pack())]])
    return text, kb


@router.message(Command("itogi"))
async def cmd_itogi(message: Message, db: DB, http: httpx.AsyncClient) -> None:
    settings = await db.user_settings(message.from_user.id)
    tz = settings.get("timezone") or service.DEFAULT_TZ
    now = datetime.now(ZoneInfo(tz))

    r = await service.build(db, message.from_user.id, now.year, now.month, tz)
    preview = True
    if r is None:
        # В этом месяце ещё пусто — показываем прошлый месяц целиком.
        year, month = (now.year - 1, 12) if now.month == 1 else (now.year, now.month - 1)
        r = await service.build(db, message.from_user.id, year, month, tz)
        preview = False
    if r is None:
        await message.answer(
            "Пока нечего подводить 🙂\nОтмечай просмотренные фильмы кнопкой «✅ Уже смотрел» — "
            "и в начале месяца я пришлю красивые итоги.")
        return

    wait = await message.answer("Собираю твои итоги… 🎬")
    images = await service.render_report(r, http)
    await wait.delete()
    await service.send(message.bot, message.chat.id, r, images, preview=preview)


@router.message(Command("settings"))
async def cmd_settings(message: Message, db: DB) -> None:
    settings = await db.user_settings(message.from_user.id)
    text, kb = settings_view(settings["reports_enabled"])
    await message.answer(text, reply_markup=kb)


@router.callback_query(SettingsCb.filter())
async def on_settings(cb: CallbackQuery, db: DB) -> None:
    enabled = await db.toggle_reports(cb.from_user.id)
    text, kb = settings_view(bool(enabled))
    await cb.message.edit_text(text, reply_markup=kb)
    await cb.answer("Готово")
