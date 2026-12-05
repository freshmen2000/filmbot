"""Карточка актёра: биография, лучшие фильмы, новинки, фильмография (через карусель)."""
from datetime import date, timedelta

from aiogram import Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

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


BEST_MIN_VOTES = (300, 100, 30, 10, 3)  # у российского кино на TMDB оценок намного меньше, чем у голливудского
BEST_PRIOR = 6.5                        # «средний» рейтинг, к которому подтягиваем фильмы с малым числом оценок


def best_films(films: list[dict], want: int = 5) -> list[dict]:
    """Лучшие фильмы с поправкой на число оценок.

    Порог оценок подбирается под актёра: берём самый строгий, при котором набирается хотя бы `want` фильмов.
    Сортировка — по байесовскому рейтингу: 9.0 при 5 оценках не обгоняет 8.0 при 5000.
    """
    for min_votes in BEST_MIN_VOTES:
        pool = [c for c in films if (c.get("vote_count") or 0) >= min_votes]
        if len(pool) >= want or min_votes == BEST_MIN_VOTES[-1]:
            break

    counts = sorted(c.get("vote_count") or 0 for c in pool)
    weight = max(min_votes, counts[len(counts) // 2] if counts else 0)  # «вес» среднего — медиана оценок

    def score(c: dict) -> float:
        votes, rating = c.get("vote_count") or 0, c.get("vote_average") or 0
        return (votes * rating + weight * BEST_PRIOR) / (votes + weight)

    return sorted(pool, key=score, reverse=True)


def credits_pool(person: dict, kind: str) -> list[dict]:
    seen: set[int] = set()
    films = []
    for c in person.get("movie_credits", {}).get("cast", []):
        if c["id"] in seen or not c.get("poster_path") or not c.get("title"):
            continue
        seen.add(c["id"])
        films.append(c)
    if kind == "best":
        films = best_films(films)
    elif kind == "new":
        cutoff = (date.today() - timedelta(days=365)).isoformat()
        films = [c for c in films if (c.get("release_date") or "") >= cutoff]
        films.sort(key=lambda c: c.get("release_date") or "9999")
    else:
        films = [c for c in films if c.get("release_date")]
        films.sort(key=lambda c: c["release_date"], reverse=True)
    return [compact(c) for c in films]


TITLES = {"best": "🏆 Лучшие фильмы", "new": "🆕 Новинки и скоро", "films": "🎞 Фильмография"}


async def send_person(message: Message, person: dict, mid: int = 0, origin: str = "srch") -> None:
    """Карточка актёра новым сообщением."""
    photo = poster_url(person.get("profile_path"))
    caption, kb = person_caption(person), person_kb(person["id"], mid, origin)
    if photo:
        await message.answer_photo(photo, caption=caption, reply_markup=kb)
    else:
        await message.answer(caption, reply_markup=kb)


async def show_films(message: Message, state: FSMContext, tmdb: TMDB, person: dict, kind: str) -> bool:
    """Фильмы актёра каруселью (лучшие, новинки, все). → False, если показать нечего."""
    pool = credits_pool(person, kind)
    if not pool:
        return False
    car = {"source": "list", "pool": pool, "pos": 0, "shown": [], "items": [], "idx": 0}
    await carousel.next_batch(car, tmdb, set())
    sent = await carousel.show(message, car)
    car["msg_id"] = sent.message_id
    await state.update_data(car=car)
    return True


@router.callback_query(PersonCb.filter())
async def on_person(cb: CallbackQuery, callback_data: PersonCb, state: FSMContext, tmdb: TMDB) -> None:
    action, pid, mid, origin = callback_data.action, callback_data.pid, callback_data.mid, callback_data.origin

    if action == "close":
        await cb.message.delete()
        await cb.answer()
        return

    person = await tmdb.person(pid)

    if action in ("open", "send"):
        if action == "send" or not cb.message.photo:
            await send_person(cb.message, person, mid, origin)
        else:
            caption, kb = person_caption(person), person_kb(pid, mid, origin)
            await render(cb.message, poster_url(person.get("profile_path")), caption, kb)
        await cb.answer()
        return

    if not await show_films(cb.message, state, tmdb, person, action):
        await cb.answer(EMPTY.get(action, "Ничего не нашлось"), show_alert=True)
        return
    await cb.answer()
