from aiogram import Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery

from .. import carousel
from ..db import DB
from ..tmdb import TMDB, snapshot
from ..ui import CarCb, card_caption, card_kb, poster_url, render
from .quiz import start_quiz

router = Router(name="carousel")


@router.callback_query(CarCb.filter())
async def on_carousel(cb: CallbackQuery, callback_data: CarCb, state: FSMContext, db: DB, tmdb: TMDB) -> None:
    data = await state.get_data()
    car = data.get("car")
    if not car or car.get("msg_id") != cb.message.message_id:
        await cb.answer("Эта подборка устарела — открой новую из меню 🙂", show_alert=True)
        return

    action = callback_data.action
    items = car["items"]
    item = items[car["idx"]]

    if action in ("prev", "next"):
        car["idx"] = (car["idx"] + (1 if action == "next" else -1)) % len(items)
        await carousel.show(cb.message, car)
        await cb.answer()

    elif action == "open":
        d = await tmdb.movie(item["id"])
        st = await db.get_status(cb.from_user.id, item["id"])
        photo = poster_url(d.get("poster_path")) or poster_url(item["poster"])
        await render(cb.message, photo, card_caption(d, st), card_kb(d, st, "car"))
        await cb.answer()

    elif action == "want":
        d = await tmdb.movie(item["id"])
        await db.upsert_snapshot(snapshot(d))
        await db.add_want(cb.from_user.id, item["id"])
        await cb.answer(f"🔖 «{item['title']}» — в списке «Посмотреть позже»")

    elif action == "more":
        exclude = await db.library_ids(cb.from_user.id)
        if await carousel.next_batch(car, tmdb, exclude):
            await carousel.show(cb.message, car)
            await cb.answer()
        else:
            await cb.answer("Больше фильмов по этим условиям не нашлось", show_alert=True)

    elif action == "again":
        await cb.message.delete()
        await start_quiz(cb.message, state)
        await cb.answer()
        return

    await state.update_data(car=car)
