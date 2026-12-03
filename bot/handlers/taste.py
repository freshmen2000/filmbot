"""Онбординг вкуса (/taste) и персональная подборка «🎯 Для тебя» (/foryou)."""
import asyncio
import random
from collections import defaultdict
from html import escape

from aiogram import Router
from aiogram.filters import Command
from aiogram.filters.callback_data import CallbackData
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from .. import carousel
from ..db import DB
from ..tmdb import TMDB, snapshot
from ..ui import QuizCb, compact, poster_url, render

router = Router(name="taste")

WORLD_COUNT, RU_COUNT = 10, 2
LIKE_RATING, DISLIKE_RATING = 8, 3


class TasteCb(CallbackData, prefix="t"):
    action: str  # start, like, dislike, skip, stop, foryou
    mid: int


def start_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(
        text="🎯 Настроить мой вкус (1 минута)", callback_data=TasteCb(action="start", mid=0).pack())]])


def _taste_view(taste: dict) -> tuple[str | None, str, InlineKeyboardMarkup]:
    item = taste["queue"][taste["pos"]]
    meta = ([f"★ {item['rating']}"] if item["rating"] else []) + item["genres"]
    caption = (
        f"<b>Настроим твой вкус</b> · {taste['pos'] + 1}/{len(taste['queue'])}\n\n"
        f"<b>{escape(item['title'])}</b>" + (f" ({item['year']})" if item["year"] else "") + "\n"
        + " · ".join(meta)
    )

    def btn(text: str, action: str) -> InlineKeyboardButton:
        return InlineKeyboardButton(text=text, callback_data=TasteCb(action=action, mid=item["id"]).pack())

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [btn("👍 Понравился", "like"), btn("👎 Не моё", "dislike")],
        [btn("🙈 Не смотрел", "skip")],
        [btn("Хватит, покажи подборку", "stop")],
    ])
    return poster_url(item["poster"]), caption, kb


def _done_view(taste: dict) -> tuple[str, InlineKeyboardMarkup]:
    rated = taste["liked"] + taste["disliked"]
    text = (f"<b>Готово!</b> Учёл {rated} оценок: 👍 {taste['liked']} · 👎 {taste['disliked']}.\n\n"
            "Эти фильмы больше не попадут в подборки, а понравившиеся помогут собрать "
            "персональную подборку.")
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🎯 Подборка для тебя", callback_data=TasteCb(action="foryou", mid=0).pack())],
        [InlineKeyboardButton(text="🎲 Под настроение", callback_data=QuizCb(step=-1, value="new").pack())],
    ])
    return text, kb


async def build_queue(db: DB, tmdb: TMDB, user_id: int) -> list[dict]:
    exclude = await db.library_ids(user_id)
    base = {"sort_by": "vote_count.desc", "include_adult": "false"}
    world_pages = await asyncio.gather(tmdb.discover(base, 1), tmdb.discover(base, 2))
    ru = await tmdb.discover({**base, "with_origin_country": "RU"}, 1)

    def pick(results: list[dict], n: int) -> list[dict]:
        pool = [m for m in results if m["id"] not in exclude and m.get("poster_path")]
        return random.sample(pool, min(n, len(pool)))

    world = pick([m for page in world_pages for m in page.get("results", [])], WORLD_COUNT)
    queue = world + pick(ru.get("results", []), RU_COUNT)
    random.shuffle(queue)
    return [compact(m) for m in queue]


async def start_taste(message: Message, state: FSMContext, db: DB, tmdb: TMDB, user_id: int) -> None:
    queue = await build_queue(db, tmdb, user_id)
    if not queue:
        await message.answer("Ты уже оценил все популярные фильмы, которые я знаю 😮")
        return
    taste = {"queue": queue, "pos": 0, "liked": 0, "disliked": 0}
    await state.update_data(taste=taste)
    photo, caption, kb = _taste_view(taste)
    await message.answer_photo(photo, caption=caption, reply_markup=kb)


async def foryou_pool(db: DB, tmdb: TMDB, user_id: int) -> list[dict]:
    """Рекомендации TMDB по лучшим оценкам пользователя; чем чаще фильм встречается, тем выше."""
    top = await db.top_rated_ids(user_id)
    if not top:
        return []
    exclude = await db.library_ids(user_id)
    recs = await asyncio.gather(*(tmdb.recommendations(mid) for mid in top))
    score: dict[int, float] = defaultdict(float)
    films: dict[int, dict] = {}
    for rec in recs:
        for rank, m in enumerate(rec.get("results", [])):
            if m["id"] in exclude or not m.get("poster_path"):
                continue
            score[m["id"]] += 1 + (20 - rank) / 40  # повторы важнее позиции
            films[m["id"]] = m
    ranked = sorted(films.values(), key=lambda m: (score[m["id"]], m.get("vote_average") or 0), reverse=True)
    return [compact(m) for m in ranked[:40]]


async def show_foryou(message: Message, state: FSMContext, db: DB, tmdb: TMDB, user_id: int) -> bool:
    pool = await foryou_pool(db, tmdb, user_id)
    if not pool:
        return False
    car = {"source": "list", "pool": pool, "pos": 0, "shown": [], "items": [], "idx": 0}
    await carousel.next_batch(car, tmdb, set())
    sent = await carousel.show(message, car)
    car["msg_id"] = sent.message_id
    await state.update_data(car=car)
    return True


NO_TOP = ("Пока не на что опереться 🙂 Поставь хотя бы одну оценку 8+ "
          "или пройди быструю настройку вкуса.")


@router.message(Command("taste"))
async def cmd_taste(message: Message, state: FSMContext, db: DB, tmdb: TMDB) -> None:
    await state.set_state(None)
    await start_taste(message, state, db, tmdb, message.from_user.id)


@router.message(Command("foryou"))
async def cmd_foryou(message: Message, state: FSMContext, db: DB, tmdb: TMDB) -> None:
    await state.set_state(None)
    if not await show_foryou(message, state, db, tmdb, message.from_user.id):
        await message.answer(NO_TOP, reply_markup=start_kb())


@router.callback_query(TasteCb.filter())
async def on_taste(cb: CallbackQuery, callback_data: TasteCb, state: FSMContext, db: DB, tmdb: TMDB) -> None:
    action, uid = callback_data.action, cb.from_user.id

    if action == "start":
        await cb.answer()
        await start_taste(cb.message, state, db, tmdb, uid)
        return
    if action == "foryou":
        await cb.answer()
        if not await show_foryou(cb.message, state, db, tmdb, uid):
            await cb.message.answer(NO_TOP, reply_markup=start_kb())
        return

    taste = (await state.get_data()).get("taste")
    if not taste or taste["queue"][taste["pos"]]["id"] != callback_data.mid:
        await cb.answer("Эта настройка устарела — начни заново: /taste", show_alert=True)
        return

    if action in ("like", "dislike"):
        d = await tmdb.movie(callback_data.mid)
        await db.upsert_snapshot(snapshot(d))
        await db.add_taste(uid, callback_data.mid, LIKE_RATING if action == "like" else DISLIKE_RATING)
        taste["liked" if action == "like" else "disliked"] += 1

    taste["pos"] += 1
    if action == "stop" or taste["pos"] >= len(taste["queue"]):
        text, kb = _done_view(taste)
        await render(cb.message, None, text, kb)
        await state.update_data(taste=None)
    else:
        photo, caption, kb = _taste_view(taste)
        await render(cb.message, photo, caption, kb)
        await state.update_data(taste=taste)
    await cb.answer()
