"""КиноКвиз: соло в личке, викторина в беседе, дуэль через inline-режим."""
import asyncio
import json
import logging
import time
import uuid
from html import escape

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandObject
from aiogram.fsm.context import FSMContext
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    LinkPreviewOptions,
    Message,
    PollAnswer,
    SwitchInlineQueryChosenChat,
)
from redis.asyncio import Redis

from ..db import DB
from ..tmdb import TMDB
from ..trivia import Question, make_question, make_round
from ..ui import BTN_QUIZ, NO_PREVIEW, DuelCb, TrivCb
from .kinoshow import start_setup

log = logging.getLogger(__name__)
router = Router(name="kinoquiz")

SOLO_QUESTIONS = 10
GROUP_DEFAULT, GROUP_MIN, GROUP_MAX = 5, 3, 15
GROUP_OPEN = 20          # секунд на вопрос в беседе
DUEL_QUESTIONS = 5
DUEL_TTL = 86400
MEDALS = ["🥇", "🥈", "🥉"]

CHALLENGE = SwitchInlineQueryChosenChat(query="дуэль", allow_user_chats=True, allow_group_chats=True)

_tasks: set[asyncio.Task] = set()  # фоновые игры в беседах (держим ссылки, чтобы их не собрал GC)


def challenge_button() -> InlineKeyboardButton:
    return InlineKeyboardButton(text="⚔️ Вызвать друга на дуэль", switch_inline_query_chosen_chat=CHALLENGE)


def options_kb(q: Question, make_cb) -> list[list[InlineKeyboardButton]]:
    return [[InlineKeyboardButton(text=opt, callback_data=make_cb(i))] for i, opt in enumerate(q.options)]


def places(scores: list[tuple[str, int]]) -> list[str]:
    """Строки таблицы: одинаковые очки — одно место."""
    lines, place, prev = [], 0, None
    for i, (name, points) in enumerate(scores):
        if points != prev:
            place, prev = i + 1, points
        mark = MEDALS[place - 1] if place <= 3 else f"{place}."
        lines.append(f"{mark} {escape(name)} — {points}")
    return lines


# --- меню и соло -------------------------------------------------------------------------


@router.message(Command("quiz"), F.chat.type == "private")
@router.message(F.text == BTN_QUIZ, F.chat.type == "private")
async def quiz_menu(message: Message, state: FSMContext, db: DB) -> None:
    await state.set_state(None)
    solo = await db.quiz_solo_stats(message.from_user.id)
    duel = await db.quiz_duel_stats(message.from_user.id)
    lines = [
        "🧠 <b>КиноКвиз</b>",
        "",
        f"<b>Соло</b> — {SOLO_QUESTIONS} вопросов: кадры, описания, актёры, режиссёры, годы.",
        "<b>Дуэль</b> — 5 одинаковых вопросов тебе и другу, кто ответит лучше.",
        "<b>В беседе</b> — добавь меня в чат и напиши /quiz: викторина для всех, таблица лидеров /quiztop.",
    ]
    if solo["games"]:
        lines += ["", f"Твой рекорд: <b>{solo['best']}/{SOLO_QUESTIONS}</b> · игр: {solo['games']}"]
    if duel["wins"] or duel["losses"] or duel["draws"]:
        lines.append(f"Дуэли: побед {duel['wins']} · поражений {duel['losses']} · ничьих {duel['draws']}")
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="▶️ Играть соло", callback_data=TrivCb(action="solo").pack())],
        [challenge_button()],
    ])
    await message.answer("\n".join(lines), reply_markup=kb)


def solo_header(tr: dict) -> str:
    line = f"🧠 Вопрос {tr['i'] + 1}/{SOLO_QUESTIONS} · ✅ {tr['score']}"
    if tr["streak"] >= 2:
        line += f" · 🔥 серия {tr['streak']}"
    return line


async def send_solo_question(message: Message, state: FSMContext, tmdb: TMDB, redis: Redis, tr: dict) -> None:
    q = await make_question(tmdb, redis, set(tr["used"]))
    if not q:
        await message.answer("Не получилось придумать вопрос — база фильмов не отвечает. Попробуй позже 🙏")
        await state.update_data(trivia=None)
        return
    tr["used"].append(q.mid)
    tr["q"], tr["answered"] = q.to_dict(), False
    text = f"{solo_header(tr)}\n\n<b>{escape(q.text)}</b>"
    kb = InlineKeyboardMarkup(inline_keyboard=options_kb(q, lambda i: TrivCb(action="ans", v=i).pack()))
    if q.image:
        sent = await message.answer_photo(q.image, caption=text, reply_markup=kb)
    else:
        sent = await message.answer(text, reply_markup=kb)
    tr["msg"] = sent.message_id
    await state.update_data(trivia=tr)


async def edit_any(message: Message, text: str, kb: InlineKeyboardMarkup | None) -> None:
    try:
        if message.photo:
            await message.edit_caption(caption=text, reply_markup=kb)
        else:
            await message.edit_text(text, reply_markup=kb, link_preview_options=NO_PREVIEW)
    except TelegramBadRequest as exc:
        if "message is not modified" not in str(exc):
            raise


@router.callback_query(TrivCb.filter())
async def on_solo(cb: CallbackQuery, callback_data: TrivCb, state: FSMContext, db: DB, tmdb: TMDB,
                  redis: Redis) -> None:
    action = callback_data.action
    tr = (await state.get_data()).get("trivia")

    if action == "solo":
        await cb.answer("Поехали!")
        tr = {"i": 0, "score": 0, "streak": 0, "best_streak": 0, "used": [], "q": None, "msg": None}
        await send_solo_question(cb.message, state, tmdb, redis, tr)
        return

    if not tr or tr.get("msg") != cb.message.message_id:
        await cb.answer("Эта игра уже закончилась — начни новую: /quiz", show_alert=True)
        return

    q = Question.from_dict(tr["q"])
    if action == "ans":
        if tr["answered"]:
            await cb.answer()
            return
        tr["answered"] = True
        right = callback_data.v == q.correct
        if right:
            tr["score"] += 1
            tr["streak"] += 1
            tr["best_streak"] = max(tr["best_streak"], tr["streak"])
            verdict = "✅ <b>Верно!</b>"
        else:
            tr["streak"] = 0
            verdict = f"❌ Неверно. Правильный ответ: <b>{escape(q.options[q.correct])}</b>"
        last = tr["i"] + 1 >= SOLO_QUESTIONS
        kb = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="🏁 Итоги" if last else "▶️ Дальше", callback_data=TrivCb(action="next").pack()),
            InlineKeyboardButton(text="⏹ Хватит", callback_data=TrivCb(action="stop").pack()),
        ]])
        text = f"{solo_header(tr)}\n\n<b>{escape(q.text)}</b>\n\n{verdict}\n<i>{escape(q.explain)}</i>"
        await edit_any(cb.message, text, kb)
        await state.update_data(trivia=tr)
        await cb.answer("Верно!" if right else "Мимо")
        return

    if action == "next" and tr["answered"]:
        await cb.message.edit_reply_markup(reply_markup=None)
        tr["i"] += 1
        if tr["i"] < SOLO_QUESTIONS:
            await cb.answer()
            await send_solo_question(cb.message, state, tmdb, redis, tr)
            return
        await cb.answer()
        await finish_solo(cb.message, cb.from_user.id, state, db, tr)
        return

    if action == "stop":
        await cb.message.edit_reply_markup(reply_markup=None)
        await state.update_data(trivia=None)
        asked = tr["i"] + (1 if tr["answered"] else 0)
        await cb.message.answer(f"Игра остановлена. Правильных ответов: {tr['score']} из {asked}. "
                                "Сыграть ещё — /quiz")
        await cb.answer()
        return
    await cb.answer()


async def finish_solo(message: Message, user_id: int, state: FSMContext, db: DB, tr: dict) -> None:
    before = await db.quiz_solo_stats(user_id)
    game_id = await db.quiz_start(user_id, "solo")
    await db.quiz_finish(game_id, [(user_id, tr["score"], tr["score"])])
    await state.update_data(trivia=None)
    score = tr["score"]
    mood = next(text for limit, text in ((9, "🏆 Великолепно!"), (7, "👏 Отлично!"), (4, "🙂 Неплохо!"),
                                         (0, "🎬 Есть куда расти!")) if score >= limit)
    lines = [f"🏁 <b>Итог: {score}/{SOLO_QUESTIONS}</b> — {mood}"]
    if tr["best_streak"] >= 2:
        lines.append(f"Лучшая серия: 🔥 {tr['best_streak']} подряд")
    if before["games"] and score > before["best"]:
        lines.append(f"🎉 Новый рекорд! Было {before['best']}/{SOLO_QUESTIONS}")
    elif before["games"]:
        lines.append(f"Твой рекорд: {before['best']}/{SOLO_QUESTIONS}")
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔁 Ещё раз", callback_data=TrivCb(action="solo").pack())],
        [challenge_button()],
    ])
    await message.answer("\n".join(lines), reply_markup=kb)


# --- викторина в беседе ---------------------------------------------------------------------


def _group_keys(chat_id: int) -> tuple[str, str]:
    return f"quiz:active:{chat_id}", f"quiz:stop:{chat_id}"


@router.message(Command("quiz"), F.chat.type.in_({"group", "supergroup"}))
async def group_quiz(message: Message, command: CommandObject, bot: Bot, db: DB, tmdb: TMDB, redis: Redis) -> None:
    """/quiz — большой КиноКвиз с подготовкой (kinoshow.py); /quiz N — быстрые N вопросов, как раньше."""
    if not (command.args and command.args.strip().isdigit()):
        await start_setup(message, bot, redis)
        return
    count = max(GROUP_MIN, min(GROUP_MAX, int(command.args.strip())))
    active, stop = _group_keys(message.chat.id)
    ttl = count * (GROUP_OPEN + 10) + 120
    if not await redis.set(active, message.from_user.id, nx=True, ex=ttl):
        await message.answer("Квиз уже идёт 🙂 Остановить: /stopquiz")
        return
    await redis.delete(stop)
    task = asyncio.create_task(run_group_game(bot, message.chat.id, count, db, tmdb, redis))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


@router.message(Command("stopquiz"), F.chat.type.in_({"group", "supergroup"}))
async def group_stop(message: Message, bot: Bot, redis: Redis) -> None:
    active, stop = _group_keys(message.chat.id)
    starter = await redis.get(active)
    if not starter:
        await message.answer("Сейчас квиз не идёт. Начать: /quiz")
        return
    member = await bot.get_chat_member(message.chat.id, message.from_user.id)
    if str(message.from_user.id) != starter and member.status not in ("creator", "administrator"):
        await message.answer("Остановить квиз может тот, кто его начал, или администратор чата.")
        return
    await redis.set(stop, 1, ex=600)
    await message.answer("Хорошо, это будет последний вопрос ⏹")


@router.message(Command("quiztop"), F.chat.type.in_({"group", "supergroup"}))
async def group_top(message: Message, db: DB) -> None:
    rows = await db.quiz_chat_top(message.chat.id)
    if not rows:
        await message.answer("В этой беседе ещё не играли в КиноКвиз. Начать: /quiz")
        return
    lines = ["🏆 <b>Рейтинг КиноКвиза в беседе</b>", ""]
    lines += [f"{line} · игр {r['games']}, побед {r['wins']}"
              for line, r in zip(places([(r["name"], int(r["points"])) for r in rows]), rows, strict=True)]
    await message.answer("\n".join(lines))


async def run_group_game(bot: Bot, chat_id: int, count: int, db: DB, tmdb: TMDB, redis: Redis) -> None:
    active, stop = _group_keys(chat_id)
    game_id = None
    try:
        await bot.send_message(chat_id, f"🧠 <b>КиноКвиз!</b> {count} вопросов, на каждый {GROUP_OPEN} секунд.\n"
                                        "Отвечайте в опросах — очко получает каждый, кто ответил верно.")
        game_id = await db.quiz_start(chat_id, "group")
        used: set[int] = set()
        asked = 0
        upcoming = asyncio.create_task(make_question(tmdb, redis, used))
        for i in range(count):
            q = await upcoming
            if i + 1 < count:  # следующий вопрос готовим, пока идёт текущий
                upcoming = asyncio.create_task(make_question(tmdb, redis, used))
            if not q:
                continue
            title = f"Вопрос {i + 1}/{count}"
            if q.image:
                await bot.send_photo(chat_id, q.image, caption=f"🎬 {title}: из какого фильма этот кадр?")
                question = f"{title}. Из какого фильма кадр выше?"
            else:
                question = f"{title}. {q.text}"
            msg = await bot.send_poll(
                chat_id, question=question[:300], options=q.options, type="quiz", correct_option_id=q.correct,
                is_anonymous=False, open_period=GROUP_OPEN, explanation=q.explain[:200])
            await redis.set(f"quiz:poll:{msg.poll.id}", json.dumps({"game": game_id, "correct": q.correct}),
                            ex=3600)
            asked += 1
            await asyncio.sleep(GROUP_OPEN + 2)
            if await redis.get(stop):
                break
        if not upcoming.done():
            upcoming.cancel()
        await finish_group(bot, chat_id, game_id, asked, db, redis)
    except Exception:  # noqa: BLE001 — игра в фоне: сообщаем в чат и пишем в лог
        log.exception("КиноКвиз в чате %s упал", chat_id)
        try:
            await bot.send_message(chat_id, "Квиз прервался из-за ошибки 😿 Попробуйте ещё раз: /quiz")
        except Exception:  # noqa: BLE001
            pass
    finally:
        await redis.delete(active, stop)


async def finish_group(bot: Bot, chat_id: int, game_id: int, asked: int, db: DB, redis: Redis) -> None:
    points = {int(k): int(v) for k, v in (await redis.hgetall(f"quiz:game:{game_id}:points")).items()}
    names = await redis.hgetall(f"quiz:game:{game_id}:names")
    await redis.delete(f"quiz:game:{game_id}:points", f"quiz:game:{game_id}:names")
    await db.quiz_finish(game_id, [(uid, pts, pts) for uid, pts in points.items()])
    if not points:
        await bot.send_message(chat_id, "🏁 Квиз окончен, но никто не ответил 😿 Ещё раз: /quiz")
        return
    table = sorted(((names.get(str(uid), "Игрок"), pts) for uid, pts in points.items()), key=lambda r: -r[1])
    lines = [f"🏁 <b>Итоги КиноКвиза</b> ({asked} вопр.)", "", *places(table), "",
             "Общий рейтинг беседы: /quiztop · Ещё раунд: /quiz"]
    await bot.send_message(chat_id, "\n".join(lines))


@router.poll_answer()
async def on_poll_answer(answer: PollAnswer, redis: Redis) -> None:
    if not answer.user or not answer.option_ids:
        return
    if await redis.exists(f"show:poll:{answer.poll_id}"):  # большой КиноКвиз: считает движок, тут только запись
        key = f"show:ans:{answer.poll_id}"
        await redis.hset(key, answer.user.id, json.dumps(
            {"o": answer.option_ids[0], "t": time.time(), "n": answer.user.first_name or "Игрок"}, ensure_ascii=False))
        await redis.expire(key, 7200)
        return
    raw = await redis.get(f"quiz:poll:{answer.poll_id}")
    if not raw or not answer.user or not answer.option_ids:
        return
    info = json.loads(raw)
    key = f"quiz:game:{info['game']}"
    right = answer.option_ids[0] == info["correct"]
    await redis.hincrby(f"{key}:points", answer.user.id, 1 if right else 0)
    await redis.hset(f"{key}:names", answer.user.id, answer.user.first_name or "Игрок")
    await redis.expire(f"{key}:points", 7200)
    await redis.expire(f"{key}:names", 7200)


# --- дуэль (inline-сообщение) ---------------------------------------------------------------


def new_duel_id() -> str:
    return uuid.uuid4().hex[:16]


async def create_duel(redis: Redis, user_id: int, name: str) -> str:
    duel_id = new_duel_id()
    state = {"a": {"id": user_id, "name": name}, "b": None, "qs": [], "i": 0, "ans": {}, "score": {}, "last": ""}
    await redis.set(f"duel:{duel_id}", json.dumps(state, ensure_ascii=False), ex=DUEL_TTL)
    return duel_id


def duel_invite_text(name: str) -> str:
    return (f"⚔️ <b>{escape(name)}</b> вызывает на КиноДуэль!\n\n"
            f"{DUEL_QUESTIONS} вопросов о кино — кадры, актёры, режиссёры, годы. Кто ответит лучше?")


def duel_invite_kb(duel_id: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(
        text="✅ Принять вызов", callback_data=DuelCb(action="accept", d=duel_id).pack())]])


def duel_view(st: dict, duel_id: str, bot_username: str) -> tuple[str, InlineKeyboardMarkup, LinkPreviewOptions]:
    a, b = st["a"], st["b"]
    sa, sb = st["score"].get(str(a["id"]), 0), st["score"].get(str(b["id"]), 0)
    lines = [f"⚔️ <b>КиноДуэль</b>: {escape(a['name'])} vs {escape(b['name'])}", f"Счёт: <b>{sa} : {sb}</b>"]
    if st["last"]:
        lines += ["", st["last"]]
    if st["i"] >= len(st["qs"]):
        if sa == sb:
            lines += ["", "🤝 <b>Ничья!</b>"]
        else:
            winner = a if sa > sb else b
            lines += ["", f"🏆 Победил(а) <b>{escape(winner['name'])}</b>!"]
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="⚔️ Реванш", switch_inline_query_chosen_chat=CHALLENGE)],
            [InlineKeyboardButton(text="🐈‍⬛ Открыть КиноКот", url=f"https://t.me/{bot_username}")],
        ])
        return "\n".join(lines), kb, NO_PREVIEW
    q = Question.from_dict(st["qs"][st["i"]])
    status = [f"{escape(p['name'])} {'✅ ответил(а)' if str(p['id']) in st['ans'] else '⏳ думает'}" for p in (a, b)]
    lines += ["", f"<b>Вопрос {st['i'] + 1}/{len(st['qs'])}.</b> {escape(q.text)}", "", " · ".join(status)]
    kb = InlineKeyboardMarkup(inline_keyboard=options_kb(
        q, lambda i: DuelCb(action="ans", d=duel_id, q=st["i"], o=i).pack()))
    preview = (LinkPreviewOptions(url=q.image, prefer_large_media=True, show_above_text=True)
               if q.image else NO_PREVIEW)
    return "\n".join(lines), kb, preview


async def _edit_inline(bot: Bot, inline_id: str, text: str, kb: InlineKeyboardMarkup,
                       preview: LinkPreviewOptions) -> None:
    try:
        await bot.edit_message_text(text=text, inline_message_id=inline_id, reply_markup=kb,
                                    link_preview_options=preview)
    except TelegramBadRequest as exc:
        if "message is not modified" not in str(exc):
            raise


@router.callback_query(DuelCb.filter())
async def on_duel(cb: CallbackQuery, callback_data: DuelCb, bot: Bot, db: DB, tmdb: TMDB, redis: Redis) -> None:
    if not cb.inline_message_id:
        await cb.answer()
        return
    duel_id, key = callback_data.d, f"duel:{callback_data.d}"
    me = await bot.me()
    async with redis.lock(f"{key}:lock", timeout=30, blocking_timeout=20):
        raw = await redis.get(key)
        if not raw:
            await cb.answer("Этот вызов устарел — отправь новый 🙂", show_alert=True)
            return
        st = json.loads(raw)
        uid = cb.from_user.id

        if callback_data.action == "accept":
            if uid == st["a"]["id"]:
                await cb.answer("Это твой вызов — дождись соперника 🙂", show_alert=True)
                return
            if st["b"]:
                await cb.answer("Дуэль уже идёт" if uid != st["b"]["id"] else "Отвечай на вопросы в сообщении 🙂")
                return
            await cb.answer("Вызов принят! Готовлю вопросы…")
            st["b"] = {"id": uid, "name": cb.from_user.first_name or "Соперник"}
            await _edit_inline(bot, cb.inline_message_id,
                               f"⚔️ {escape(st['a']['name'])} vs {escape(st['b']['name'])}\n\n⏳ Готовлю вопросы…",
                               InlineKeyboardMarkup(inline_keyboard=[]), NO_PREVIEW)
            st["qs"] = [q.to_dict() for q in await make_round(tmdb, redis, DUEL_QUESTIONS)]
            if not st["qs"]:
                await _edit_inline(bot, cb.inline_message_id,
                                   "Не получилось подготовить вопросы 😿 Отправь вызов ещё раз.",
                                   InlineKeyboardMarkup(inline_keyboard=[]), NO_PREVIEW)
                await redis.delete(key)
                return
            await redis.set(key, json.dumps(st, ensure_ascii=False), ex=DUEL_TTL)
            await _edit_inline(bot, cb.inline_message_id, *duel_view(st, duel_id, me.username))
            return

        # ответ на вопрос
        players = {str(st["a"]["id"]), str(st["b"]["id"]) if st["b"] else ""}
        if str(uid) not in players:
            await cb.answer("Это чужая дуэль 🙂 Брось свой вызов: набери @" + me.username + " дуэль", show_alert=True)
            return
        if callback_data.q != st["i"] or st["i"] >= len(st["qs"]):
            await cb.answer("Этот вопрос уже позади")
            return
        if str(uid) in st["ans"]:
            await cb.answer("Ты уже ответил(а) — ждём соперника ⏳")
            return
        q = Question.from_dict(st["qs"][st["i"]])
        right = callback_data.o == q.correct
        st["ans"][str(uid)] = right
        if right:
            st["score"][str(uid)] = st["score"].get(str(uid), 0) + 1
        await cb.answer("✅ Верно!" if right else f"❌ Мимо! Правильно: {q.options[q.correct]}"[:200])

        if len(st["ans"]) == 2:  # оба ответили — показываем ответ и следующий вопрос
            marks = " · ".join(f"{escape(p['name'])} {'✅' if st['ans'][str(p['id'])] else '❌'}"
                               for p in (st["a"], st["b"]))
            st["last"] = f"Вопрос {st['i'] + 1}: <b>{escape(q.options[q.correct])}</b> — {marks}"
            st["i"] += 1
            st["ans"] = {}
            if st["i"] >= len(st["qs"]):
                await save_duel(db, st)
        await redis.set(key, json.dumps(st, ensure_ascii=False), ex=DUEL_TTL)
        await _edit_inline(bot, cb.inline_message_id, *duel_view(st, duel_id, me.username))


async def save_duel(db: DB, st: dict) -> None:
    game_id = await db.quiz_start(0, "duel")
    points = {p["id"]: st["score"].get(str(p["id"]), 0) for p in (st["a"], st["b"])}
    await db.quiz_finish(game_id, [(uid, pts, pts) for uid, pts in points.items()])
