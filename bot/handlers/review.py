"""Ожидание текста отзыва после оценки фильма."""
from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import Message

from ..db import DB
from ..tmdb import TMDB
from ..ui import MENU_TEXTS, NO_PREVIEW, card_caption, card_kb, send_card

router = Router(name="review")

REVIEW_LIMIT = 1000


class ReviewSt(StatesGroup):
    waiting = State()


@router.message(ReviewSt.waiting, F.text, ~F.text.in_(MENU_TEXTS), ~F.text.startswith("/"))
async def on_review(message: Message, state: FSMContext, db: DB, tmdb: TMDB, bot: Bot) -> None:
    data = await state.get_data()
    target = data.get("review")
    await state.set_state(None)
    if not target:
        return

    await db.set_review(message.from_user.id, target["mid"], message.text.strip()[:REVIEW_LIMIT])
    try:
        await message.delete()  # чат остаётся чистым: отзыв виден в карточке
    except TelegramBadRequest:
        pass

    d = await tmdb.movie(target["mid"])
    st = await db.get_status(message.from_user.id, target["mid"])
    caption, kb = card_caption(d, st), card_kb(d, st, target["origin"])
    try:
        if target["photo"]:
            await bot.edit_message_caption(chat_id=target["chat"], message_id=target["msg"],
                                           caption=caption, reply_markup=kb)
        else:
            await bot.edit_message_text(text=caption, chat_id=target["chat"], message_id=target["msg"],
                                        reply_markup=kb, link_preview_options=NO_PREVIEW)
    except TelegramBadRequest:
        await send_card(message, d, st, target["origin"])


@router.message(ReviewSt.waiting, ~F.text)
async def on_review_not_text(message: Message) -> None:
    await message.answer("Напиши отзыв текстом или нажми «Пропустить» под карточкой.")
