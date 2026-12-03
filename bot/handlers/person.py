"""Карточка актёра: биография, лучшие фильмы, новинки, фильмография (через карусель)."""
from datetime import date, timedelta

from aiogram import Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup

from .. import carousel
from ..tmdb import TMDB
from ..ui import CardCb, PersonCb, compact, person_caption, poster_url, render

router = Router(name="person")

EMPTY = {
    "best": "У этого актёра пока нет фильмов с достаточным числом оценок",
    "new": "Новых и анонсированных фильмов с этим актёром пока нет",
    "films": "TMDB не знает фильмов с этим актёром",
}


def person_kb(pid: int, mid: int, origin: str) -> InlineKeyboardMarkup:
    def btn(text: str, action: str) -> InlineKeyboardButton:
        return InlineKeyboardButton(text=text, callback_data=PersonCb(action=action, pid=pid, mid=mid,
                                                                      origin=origin).pack())

    rows = [
        [btn("🏆 Лучшие фильмы", "best"), btn("🆕 Новинки и скоро", "new")],
        [btn("🎞 Вся фильмография", "films")],
    ]
    if mid:
        rows.append([InlineKeyboardButton(text="← К фильму",
                                          callback_data=CardCb(action="show", mid=mid, origin=origin).pack())])
    else:
        rows.append([btn("✖️ Закрыть", "close")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def credits_pool(person: dict, kind: str) -> list[dict]:
    seen: set[int] = set()
    films = []
    for c in person.get("movie_credits", {}).get("cast", []):
        if c["id"] in seen or not c.get("poster_path") or not c.get("title"):
            continue
        seen.add(c["id"])
        films.append(c)
    if kind == "best":
        films = [c for c in films if (c.get("vote_count") or 0) >= 300]
        films.sort(key=lambda c: c.get("vote_average") or 0, reverse=True)
    elif kind == "new":
        cutoff = (date.today() - timedelta(days=365)).isoformat()
        films = [c for c in films if (c.get("release_date") or "") >= cutoff]
        films.sort(key=lambda c: c.get("release_date") or "9999")
    else:
        films = [c for c in films if c.get("release_date")]
        films.sort(key=lambda c: c["release_date"], reverse=True)
    return [compact(c) for c in films]


@router.callback_query(PersonCb.filter())
async def on_person(cb: CallbackQuery, callback_data: PersonCb, state: FSMContext, tmdb: TMDB) -> None:
    action, pid, mid, origin = callback_data.action, callback_data.pid, callback_data.mid, callback_data.origin

    if action == "close":
        await cb.message.delete()
        await cb.answer()
        return

    person = await tmdb.person(pid)

    if action in ("open", "send"):
        photo = poster_url(person.get("profile_path"))
        caption, kb = person_caption(person), person_kb(pid, mid, origin)
        if action == "send" or not cb.message.photo:
            if photo:
                await cb.message.answer_photo(photo, caption=caption, reply_markup=kb)
            else:
                await cb.message.answer(caption, reply_markup=kb)
        else:
            await render(cb.message, photo, caption, kb)
        await cb.answer()
        return

    pool = credits_pool(person, action)
    if not pool:
        await cb.answer(EMPTY.get(action, "Ничего не нашлось"), show_alert=True)
        return
    car = {"source": "list", "pool": pool, "pos": 0, "shown": [], "items": [], "idx": 0}
    await carousel.next_batch(car, tmdb, set())
    sent = await carousel.show(cb.message, car)
    car["msg_id"] = sent.message_id
    await state.update_data(car=car)
    await cb.answer()
