"""«Что смотрим вечером?» — голосование в беседе: настроение → 5 фильмов → голоса → победитель."""
import json
import random
from html import escape

from aiogram import Bot, F, Router
from aiogram.enums import ChatType
from aiogram.filters import Command
from aiogram.filters.callback_data import CallbackData
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from ..tmdb import IMG_BASE, TMDB
from ..ui import compact, cut, share_caption
from .quiz import QUESTIONS, build_params

router = Router(name="vote")

TTL = 24 * 3600
FILMS = 5
MOODS = QUESTIONS[0][2]  # те же варианты настроения, что в опросе
GROUPS = {ChatType.GROUP, ChatType.SUPERGROUP}


class VoteCb(CallbackData, prefix="v"):
    action: str  # mood, pick, reroll, finish
    value: str


def _key(chat_id: int, msg_id: int) -> str:
    return f"vote:{chat_id}:{msg_id}"


def mood_kb() -> InlineKeyboardMarkup:
    rows, row = [], []
    for value, label in MOODS:
        row.append(InlineKeyboardButton(text=label, callback_data=VoteCb(action="mood", value=value).pack()))
        if len(row) == 2:
            rows.append(row)
            row = []
    return InlineKeyboardMarkup(inline_keyboard=rows + ([row] if row else []))


def bar(n: int, total: int) -> str:
    filled = round(8 * n / total) if total else 0
    return "▓" * filled + "░" * (8 - filled)


def vote_view(v: dict) -> tuple[str, InlineKeyboardMarkup]:
    votes = list(v["votes"].values())
    total = len(votes)
    lines = [f"🍿 <b>Что смотрим вечером?</b>\nНастроение: {escape(v['mood_label'])}\n"]
    for i, f in enumerate(v["films"]):
        n = votes.count(i)
        meta = " · ".join(([f"★ {f['rating']}"] if f["rating"] else []) + f["genres"][:2])
        lines.append(f"{i + 1}. <b>{escape(f['title'])}</b>" + (f" ({f['year']})" if f["year"] else "")
                     + (f"\n    {meta}" if meta else "") + f"\n    {bar(n, total)} {n}")
    lines.append(f"\nПроголосовали: {total}. Голос можно поменять.")
    rows = [[InlineKeyboardButton(text=f"{i + 1} · {cut(f['title'], 30)}",
                                  callback_data=VoteCb(action="pick", value=str(i)).pack())]
            for i, f in enumerate(v["films"])]
    rows.append([
        InlineKeyboardButton(text="🔄 Другие фильмы", callback_data=VoteCb(action="reroll", value="").pack()),
        InlineKeyboardButton(text="🏁 Итоги", callback_data=VoteCb(action="finish", value="").pack()),
    ])
    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows)


async def pick_films(tmdb: TMDB, mood: str, exclude: set[int]) -> list[dict]:
    params = build_params({"mood": mood}, [])
    first = await tmdb.discover(params, 1)
    page = random.randint(1, max(min(first.get("total_pages") or 1, 5), 1))
    data = first if page == 1 else await tmdb.discover(params, page)
    pool = [m for m in data.get("results", []) if m.get("poster_path") and m["id"] not in exclude]
    return [compact(m) for m in random.sample(pool, min(FILMS, len(pool)))]


@router.message(Command("vote"), F.chat.type.in_(GROUPS))
async def cmd_vote(message: Message) -> None:
    await message.answer(
        f"🍿 <b>Что смотрим вечером?</b>\n\n{escape(message.from_user.first_name)}, "
        "выбери настроение — я предложу 5 фильмов, и все проголосуют.",
        reply_markup=mood_kb())


@router.message(Command("vote"))
async def cmd_vote_private(message: Message) -> None:
    await message.answer("Голосование работает в беседах 👥 Добавь меня в групповой чат и напиши там /vote.\n"
                         "А для себя — кнопка «🎲 Под настроение».")


@router.callback_query(VoteCb.filter())
async def on_vote(cb: CallbackQuery, callback_data: VoteCb, tmdb: TMDB, bot: Bot) -> None:
    redis = tmdb.redis
    msg = cb.message
    key = _key(msg.chat.id, msg.message_id)
    action = callback_data.action

    if action == "mood":
        label = dict(MOODS).get(callback_data.value, "")
        films = await pick_films(tmdb, callback_data.value, set())
        if not films:
            await cb.answer("Не нашёл фильмов, попробуй другое настроение", show_alert=True)
            return
        v = {"owner": cb.from_user.id, "mood": callback_data.value, "mood_label": label,
             "films": films, "votes": {}, "shown": [f["id"] for f in films]}
        await redis.set(key, json.dumps(v, ensure_ascii=False), ex=TTL)
        text, kb = vote_view(v)
        await msg.edit_text(text, reply_markup=kb)
        await cb.answer()
        return

    raw = await redis.get(key)
    if not raw:
        await cb.answer("Голосование устарело — начните новое: /vote", show_alert=True)
        return
    v = json.loads(raw)

    if action == "pick":
        idx = int(callback_data.value)
        v["votes"][str(cb.from_user.id)] = idx
        await redis.set(key, json.dumps(v, ensure_ascii=False), ex=TTL)
        text, kb = vote_view(v)
        await msg.edit_text(text, reply_markup=kb)
        await cb.answer(f"Голос за «{v['films'][idx]['title']}» учтён")
        return

    if cb.from_user.id != v["owner"]:
        await cb.answer("Это может сделать только тот, кто начал голосование", show_alert=True)
        return

    if action == "reroll":
        films = await pick_films(tmdb, v["mood"], set(v["shown"]))
        if not films:
            await cb.answer("Больше фильмов с таким настроением не нашлось", show_alert=True)
            return
        v.update(films=films, votes={}, shown=v["shown"] + [f["id"] for f in films])
        await redis.set(key, json.dumps(v, ensure_ascii=False), ex=TTL)
        text, kb = vote_view(v)
        await msg.edit_text(text, reply_markup=kb)
        await cb.answer("Новые варианты, голоса сброшены")
        return

    if action == "finish":
        votes = list(v["votes"].values())
        if not votes:
            await cb.answer("Пока никто не проголосовал", show_alert=True)
            return
        counts = [votes.count(i) for i in range(len(v["films"]))]
        best = max(counts)
        winner_idx = random.choice([i for i, n in enumerate(counts) if n == best])  # ничья — жребий
        winner = v["films"][winner_idx]
        await redis.delete(key)
        text, _ = vote_view(v)
        await msg.edit_text(text.rsplit("\n", 1)[0] + f"\n\n🏁 <b>Голосование завершено.</b> Голосов: {len(votes)}")

        me = await bot.me()
        d = await tmdb.movie(winner["id"])
        caption = "🏆 <b>Смотрим сегодня:</b>\n\n" + share_caption(d, me.username)
        kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(
            text="🐈‍⬛ Открыть в КиноКоте", url=f"https://t.me/{me.username}?start=m_{winner['id']}")]])
        await msg.answer_photo(IMG_BASE + winner["poster"], caption=caption, reply_markup=kb)
        await cb.answer()
