"""Карточка фильма: закладки, оценка, отзыв, похожие, случайный фильм."""
from html import escape

import httpx
from aiogram import Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from .. import carousel
from ..db import DB
from ..facts import facts_caption, get_facts
from ..tmdb import TMDB, snapshot
from ..ui import (
    CardCb,
    PersonCb,
    RateCb,
    card_caption,
    card_kb,
    compact,
    poster_url,
    rating_kb,
    render,
    send_card,
    skip_review_kb,
)
from .review import ReviewSt

router = Router(name="card")


def _title(d: dict) -> str:
    return escape(d.get("title") or d.get("original_title") or "Фильм")


async def ask_review(message: Message, state: FSMContext, d: dict, origin: str, rated: int | None = None) -> None:
    await state.set_state(ReviewSt.waiting)
    await state.update_data(review={"mid": d["id"], "chat": message.chat.id, "msg": message.message_id,
                                    "origin": origin, "photo": bool(message.photo)})
    head = f"<b>{_title(d)}</b>\n\n"
    if rated:
        head += f"Оценка {rated}/10 сохранена ✅\n\n"
    await render(message, None, head + "Напиши отзыв одним сообщением — или нажми «Пропустить».",
                 skip_review_kb(d["id"], origin))


def back_to_card_kb(mid: int, origin: str) -> list[InlineKeyboardButton]:
    return [InlineKeyboardButton(text="← К фильму", callback_data=CardCb(action="show", mid=mid, origin=origin).pack())]


@router.callback_query(CardCb.filter())
async def on_card(cb: CallbackQuery, callback_data: CardCb, state: FSMContext, db: DB, tmdb: TMDB,
                  http: httpx.AsyncClient) -> None:
    action, mid, origin = callback_data.action, callback_data.mid, callback_data.origin
    uid, msg = cb.from_user.id, cb.message

    if action == "open":
        d = await tmdb.movie(mid)
        await send_card(msg, d, await db.get_status(uid, mid), origin)
        await cb.answer()
        return

    if action == "back":
        car = (await state.get_data()).get("car")
        if origin == "car" and car and car.get("msg_id") == msg.message_id:
            await carousel.show(msg, car)
        else:
            await msg.delete()
        await cb.answer()
        return

    if action == "similar":
        rec = await tmdb.recommendations(mid)
        pool = [compact(m) for m in rec.get("results", []) if m.get("poster_path")]
        if not pool:
            await cb.answer("Похожих фильмов не нашлось", show_alert=True)
            return
        car = {"source": "list", "pool": pool, "pos": 0, "shown": [mid], "items": [], "idx": 0}
        if not await carousel.next_batch(car, tmdb, await db.library_ids(uid)):
            car.update(pos=0, shown=[mid])
            await carousel.next_batch(car, tmdb, set())
        sent = await carousel.show(msg, car)
        car["msg_id"] = sent.message_id
        await state.update_data(car=car)
        await cb.answer()
        return

    if action == "another":
        picked = await tmdb.random_movie(await db.library_ids(uid) | {mid})
        if not picked:
            await cb.answer("Не получилось подобрать фильм, попробуй ещё раз", show_alert=True)
            return
        d = await tmdb.movie(picked["id"])
        st = await db.get_status(uid, d["id"])
        await render(msg, poster_url(d.get("poster_path")), card_caption(d, st), card_kb(d, st, "rnd"))
        await cb.answer()
        return

    d = await tmdb.movie(mid)

    if action == "actors":
        cast = d.get("credits", {}).get("cast", [])[:8]
        if not cast:
            await cb.answer("TMDB не знает актёров этого фильма", show_alert=True)
            return
        rows = []
        for c in cast:
            label = c["name"] + (f" — {c['character']}" if c.get("character") else "")
            rows.append([InlineKeyboardButton(
                text=label[:60], callback_data=PersonCb(action="open", pid=c["id"], mid=mid, origin=origin).pack())])
        rows.append(back_to_card_kb(mid, origin))
        await render(msg, None, f"<b>{_title(d)}</b>\n\n🎭 В ролях — выбери актёра:",
                     InlineKeyboardMarkup(inline_keyboard=rows))
        await cb.answer()
        return

    if action == "facts":
        await cb.answer("Ищу факты…")
        facts = await get_facts(d, http, tmdb.redis)
        kb = InlineKeyboardMarkup(inline_keyboard=[back_to_card_kb(mid, origin)])
        await render(msg, None, facts_caption(d, facts), kb)
        return

    toast = None
    if action == "want":
        await db.upsert_snapshot(snapshot(d))
        await db.add_want(uid, mid)
        toast = "🔖 Добавлено в «Посмотреть позже»"
    elif action in ("unwant", "remove"):
        await db.remove(uid, mid)
        toast = "Удалено из твоих фильмов"
    elif action == "watched":
        await render(msg, None, f"<b>{_title(d)}</b>\n\nОцени фильм от 1 до 10:", rating_kb(mid, origin))
        await cb.answer()
        return
    elif action == "review":
        await ask_review(msg, state, d, origin)
        await cb.answer()
        return
    elif action == "skiprev":
        await state.set_state(None)

    st = await db.get_status(uid, mid)
    await render(msg, None, card_caption(d, st), card_kb(d, st, origin))
    await cb.answer(toast)


@router.callback_query(RateCb.filter())
async def on_rate(cb: CallbackQuery, callback_data: RateCb, state: FSMContext, db: DB, tmdb: TMDB) -> None:
    mid, value, origin = callback_data.mid, callback_data.value, callback_data.origin
    d = await tmdb.movie(mid)
    if value == 0:
        st = await db.get_status(cb.from_user.id, mid)
        await render(cb.message, None, card_caption(d, st), card_kb(d, st, origin))
        await cb.answer()
        return
    await db.upsert_snapshot(snapshot(d))
    await db.set_rating(cb.from_user.id, mid, value)
    await ask_review(cb.message, state, d, origin, rated=value)
    await cb.answer()
