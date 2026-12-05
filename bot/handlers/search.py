"""Свободный текст в личке: название фильма, имя актёра или описание обычными словами. И случайный фильм."""
from html import escape

from aiogram import F, Router
from aiogram.enums import ChatAction
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, Message

from .. import carousel
from ..db import DB
from ..nlq import QueryParser, build_selection, clean_title, has_filters, is_descriptive, norm_title, person_view
from ..tmdb import TMDB
from ..ui import BTN_RANDOM, MENU_TEXTS, CardCb, PersonCb, QuizCb, send_card, year_of
from .person import EMPTY, TITLES, send_person, show_films

router = Router(name="search")

MAX_RESULTS = 8

EXAMPLES = (
    "• <i>что-нибудь как Интерстеллар, но покороче</i>\n"
    "• <i>корейский триллер про месть</i>\n"
    "• <i>лёгкая комедия 90-х без мелодрам</i>"
)


def mood_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(
        text="🎲 Подобрать под настроение", callback_data=QuizCb(step=-1, value="new").pack())]])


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


async def fallback_search(tmdb: TMDB, query: str) -> list[dict]:
    """Запасной поиск, когда TMDB не нашёл фразу целиком.

    TMDB различает «е» и «ё» («увидеть все» ≠ «Увидеть всё»). Ищем по самым длинным словам запроса
    и оставляем фильмы, чьё название совпадает с запросом без учёта регистра, ё и знаков препинания.
    """
    target = norm_title(query)
    words = sorted(set(target.split()), key=len, reverse=True)
    if not target or len(words) < 2:
        return []
    found: dict[int, dict] = {}
    for word in words[:2]:
        if len(word) < 4:
            continue
        for m in (await tmdb.search(word)).get("results", []):
            titles = (norm_title(m.get("title") or ""), norm_title(m.get("original_title") or ""))
            if target in titles:
                found.setdefault(m["id"], {**m, "media_type": "movie"})
    return list(found.values())


async def show_search(message: Message, db: DB, tmdb: TMDB, query: str, year: int | None = None) -> bool:
    """Фильмы и люди по названию. Один результат — сразу карточка, несколько — список.

    → False, если ничего не нашлось.
    """
    if year:
        movies = (await tmdb.search(query, year)).get("results", [])
        results = [{**m, "media_type": "movie"} for m in movies]
    else:
        data = await tmdb.search_multi(query)
        results = [r for r in data.get("results", []) if r.get("media_type") in ("movie", "person")]
    if not results:
        results = await fallback_search(tmdb, query)
    if not results:
        return False
    if len(results) == 1:
        only = results[0]
        if only["media_type"] == "person":
            await send_person(message, await tmdb.person(only["id"]))
        else:
            d = await tmdb.movie(only["id"])
            await send_card(message, d, await db.get_status(message.from_user.id, d["id"]), "srch")
        return True
    results = sorted(results, key=lambda m: m.get("popularity", 0), reverse=True)[:MAX_RESULTS]
    rows = []
    for m in results:
        if m["media_type"] == "person":
            rows.append([InlineKeyboardButton(
                text=f"🎭 {m.get('name')}",
                callback_data=PersonCb(action="send", pid=m["id"], mid=0, origin="srch").pack())])
            continue
        label = "🎬 " + (m.get("title") or m.get("original_title") or "Без названия")
        if year_of(m):
            label += f" ({year_of(m)})"
        if m.get("vote_count"):
            label += f" · ★{m.get('vote_average', 0):.1f}"
        rows.append([InlineKeyboardButton(
            text=label, callback_data=CardCb(action="open", mid=m["id"], origin="srch").pack())])
    shown = escape(query) + (f", {year}" if year else "")
    await message.answer(f"🔍 Нашёл по запросу «{shown}» (🎬 фильмы, 🎭 актёры):",
                         reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    return True


def pick_person(results: list[dict], name: str) -> dict | None:
    """Однозначный человек из поиска: единственный, точное совпадение имени или явный лидер по известности."""
    if not results:
        return None
    if len(results) == 1:
        return results[0]
    exact = [r for r in results if (r.get("name") or "").lower().replace("ё", "е") == name.lower().replace("ё", "е")]
    if len(exact) == 1:
        return exact[0]
    first, second = results[0], results[1]
    if (first.get("popularity") or 0) >= 3 * (second.get("popularity") or 0.01):
        return first
    return None


async def show_person(message: Message, state: FSMContext, tmdb: TMDB, name: str, view: str) -> bool:
    """Человек по имени: сразу карточка или его фильмы. → False, если человек не определён однозначно."""
    picked = pick_person((await tmdb.search_person(name)).get("results", []), name)
    if not picked:
        return False
    person = await tmdb.person(picked["id"])
    if view == "info":
        await send_person(message, person)
        return True
    if await show_films(message, state, tmdb, person, view):
        return True
    await message.answer(EMPTY[view])
    await send_person(message, person)
    return True


async def search_title(message: Message, db: DB, tmdb: TMDB, title: str, year: int | None = None) -> bool:
    """Название как есть, затем без служебных слов в начале («фильм …», «найди фильм …»)."""
    variants = list(dict.fromkeys([title, clean_title(title)]))
    for variant in variants:
        if year and await show_search(message, db, tmdb, variant, year):
            return True
        if await show_search(message, db, tmdb, variant):
            return True
    return False


async def not_found(message: Message, query: str) -> None:
    await message.answer(
        f"По запросу «{escape(query)}» ничего не нашлось 😿\n\n"
        "Если это название — попробуй другое написание или оригинальное. "
        f"А можно описать словами, что хочется посмотреть:\n{EXAMPLES}",
        reply_markup=mood_kb())


async def show_selection(message: Message, state: FSMContext, db: DB, tmdb: TMDB, q: dict) -> None:
    car, summary = await build_selection(q, tmdb)
    if car:
        if not await carousel.next_batch(car, tmdb, await db.library_ids(message.from_user.id)):
            await carousel.next_batch(car, tmdb, set())  # всё подходящее уже в списках — покажем всё равно
    if not car or not car["items"]:
        await message.answer(f"{summary}\n\nПод такие условия фильмов не нашлось 😿 "
                             "Попробуй убрать часть условий или пройди опрос:", reply_markup=mood_kb())
        return
    await message.answer(summary)
    sent = await carousel.show(message, car)
    car["msg_id"] = sent.message_id
    await state.update_data(car=car)


@router.message(StateFilter(None), F.chat.type == "private", F.text, ~F.text.in_(MENU_TEXTS), ~F.text.startswith("/"))
async def on_text(message: Message, state: FSMContext, db: DB, tmdb: TMDB, nlq: QueryParser) -> None:
    query = message.text.strip()[:300]

    # Короткий текст без признаков описания — сначала обычный поиск по названию (быстро, без LLM).
    if not is_descriptive(query) and await search_title(message, db, tmdb, query[:100]):
        return

    await message.bot.send_chat_action(message.chat.id, ChatAction.TYPING)
    q = await nlq.parse(query)

    if q["intent"] == "title":
        if await search_title(message, db, tmdb, q["title"], q["year"]):
            return
        await not_found(message, query)
        return
    if q["intent"] == "person":
        view = person_view(q, query)
        if view != "info":
            await message.answer(f"{TITLES[view]}: <b>{escape(q['person'])}</b>")
        if await show_person(message, state, tmdb, q["person"], view):
            return
        if await show_search(message, db, tmdb, q["person"]):
            return
        await not_found(message, query)
        return
    if not has_filters(q) and await search_title(message, db, tmdb, query[:100]):
        return  # условий в запросе нет — скорее всего, это всё-таки название
    await show_selection(message, state, db, tmdb, q)
