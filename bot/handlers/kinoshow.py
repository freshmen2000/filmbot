"""КиноШоу: большой квиз в беседе.

Подготовка — в одном сообщении, которое бот редактирует: «каждый сам за себя» или команды (2–5) → деление
наугад (среди нажавших «Я в игре») или по выбору → капитаны пишут названия (нет ответа — подсказки qwen) →
длина игры. Затем раунды по 2 задания: 🎬 кадр, 🔍 кадр по частям, 😀 эмодзи, 🎭 кто это, ⚡ блиц (2 серии
по 5), 🎰 финал со ставками. Очки — см. bot/showscore.py.
"""
import asyncio
import json
import logging
import random
import time
from html import escape

import httpx
from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters.callback_data import CallbackData
from aiogram.types import (
    BufferedInputFile,
    CallbackQuery,
    ForceReply,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InputMediaPhoto,
    Message,
)
from redis.asyncio import Redis

from ..db import DB
from ..nlq import QueryParser
from ..showscore import STAKES, Scoreboard
from ..tmdb import TMDB
from ..trivia import Question, frame_stages, make_question, team_name_ideas

log = logging.getLogger(__name__)
router = Router(name="kinoshow")

COLORS = ["🔴", "🔵", "🟢", "🟡", "🟣"]
MEDALS = ["🥇", "🥈", "🥉"]
SETUP_TTL = 1800
HOST_IDLE = 120          # секунд бездействия ведущего — управлять может любой участник
NAME_WAIT, IDEAS_WAIT = 60, 30
BET_WAIT = 20
TASKS = 2
BLITZ_SERIES, BLITZ_LEN = 2, 5
PAUSE = 3

ROUNDS = {
    "frame": ("🎬 Кадр", "Из какого фильма этот кадр? 20 секунд на ответ.", ["frame"], 20),
    "parts": ("🔍 Кадр по частям", "Кадр проясняется каждые 10 секунд. Ответ на мозаику — 3 очка, "
              "на средний кадр — 2, на чёткий — 1.", ["frame"], 30),
    "emoji": ("😀 Фильм в эмодзи", "Угадайте фильм по эмодзи. 25 секунд.", ["emoji"], 25),
    "who": ("🎭 Кто это?", "Узнайте актёра по фото. 15 секунд.", ["who"], 15),
    "blitz": ("⚡ Блиц", f"{BLITZ_SERIES} серии по {BLITZ_LEN} вопросов, по 10 секунд на каждый!",
              ["year", "director", "actor", "tagline", "rating"], 10),
    "final": ("🎰 Финал со ставками", "Перед каждым вопросом ставка 0, 25 или 50% очков: верный ответ удваивает "
              "ставку, неверный сжигает. Обычные очки за ответ тоже начисляются.",
              ["frame", "overview", "actor", "director"], 25),
}
MAIN_ROUNDS = ["frame", "parts", "emoji", "who", "blitz"]

_tasks: set[asyncio.Task] = set()


class ShowCb(CallbackData, prefix="sh"):
    a: str     # mode, n, split, join, unjoin, pick, go, nm, len, bet, late, rematch
    v: int = 0


def _keys(chat_id: int) -> dict[str, str]:
    return {"setup": f"show:setup:{chat_id}", "active": f"quiz:active:{chat_id}", "stop": f"quiz:stop:{chat_id}",
            "game": f"show:game:{chat_id}"}


def mention(uid: int | str, name: str) -> str:
    return f'<a href="tg://user?id={uid}">{escape(name)}</a>'


def _spawn(coro) -> None:
    task = asyncio.create_task(coro)
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


async def load(redis: Redis, chat_id: int) -> dict | None:
    raw = await redis.get(_keys(chat_id)["setup"])
    return json.loads(raw) if raw else None


async def save(redis: Redis, chat_id: int, st: dict) -> None:
    await redis.set(_keys(chat_id)["setup"], json.dumps(st, ensure_ascii=False), ex=SETUP_TTL)


# --- экран подготовки ------------------------------------------------------------------------------------


def _btn(text: str, a: str, v: int = 0) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, callback_data=ShowCb(a=a, v=v).pack())


def team_lines(st: dict) -> list[str]:
    lines = []
    for i, t in enumerate(st["teams"]):
        title = t["name"] or f"Команда {i + 1}"
        members = ", ".join(escape(st["players"].get(str(u), "?")) for u in t["members"]) or "—"
        lines.append(f"{COLORS[i]} <b>{escape(title)}</b>: {members}")
    return lines


def render(st: dict) -> tuple[str, InlineKeyboardMarkup | None]:
    head = f"🧠 <b>КиноКвиз</b> · ведущий {escape(st['host_name'])}\n\n"
    step = st["step"]
    if step == "mode":
        return head + "Как играем?", InlineKeyboardMarkup(inline_keyboard=[
            [_btn("👤 Каждый сам за себя", "mode", 0)], [_btn("👥 Разделиться на команды", "mode", 1)]])
    if step == "teams_n":
        return head + "Сколько команд?", InlineKeyboardMarkup(inline_keyboard=[
            [_btn(str(n), "n", n) for n in range(2, 6)]])
    if step == "split":
        return head + f"Команд: {st['n']}. Как делимся?", InlineKeyboardMarkup(inline_keyboard=[
            [_btn("🎲 Наугад", "split", 0)], [_btn("🙋 По воле участников", "split", 1)]])
    if step == "lobby":
        names = ", ".join(escape(n) for n in st["players"].values()) or "пока никого"
        return (head + f"Кто играет — жмите «✋ Я в игре». Бот разделит на {st['n']} команды поровну.\n\n"
                f"Играют ({len(st['players'])}): {names}"), InlineKeyboardMarkup(inline_keyboard=[
            [_btn("✋ Я в игре", "join"), _btn("🚪 Выйти", "unjoin")], [_btn("Разделить ▶", "go")]])
    if step == "pick":
        rows = [[_btn(f"{COLORS[i]} Команда {i + 1} ({len(t['members'])})", "pick", i)]
                for i, t in enumerate(st["teams"])]
        rows.append([_btn("Готово ▶", "go")])
        return head + "Выбирайте команду (можно перейти в другую до старта):\n\n" + "\n".join(team_lines(st)), \
            InlineKeyboardMarkup(inline_keyboard=rows)
    if step == "naming":
        return head + "Капитаны придумывают названия — ответьте на сообщение бота для вашей команды.\n\n" + \
            "\n".join(team_lines(st)), None
    if step == "length":
        lines = "\n".join(team_lines(st)) + "\n\n" if st["mode"] == "team" else ""
        return head + lines + "Какую игру устроим?", InlineKeyboardMarkup(inline_keyboard=[
            [_btn("⚡ Короткая — 3 раунда + финал (~8 мин)", "len", 0)],
            [_btn("🎬 Полная — 5 раундов + финал (~15–18 мин)", "len", 1)]])
    return head, None


async def redraw(bot: Bot, chat_id: int, st: dict) -> None:
    text, kb = render(st)
    try:
        await bot.edit_message_text(text, chat_id=chat_id, message_id=st["msg"], reply_markup=kb)
    except TelegramBadRequest as exc:
        if "not modified" not in str(exc):
            raise


async def start_setup(message: Message, bot: Bot, redis: Redis) -> None:
    """/quiz в беседе без числа — мастер подготовки."""
    keys = _keys(message.chat.id)
    if await redis.get(keys["active"]):
        await message.answer("Квиз уже идёт 🙂 Остановить: /stopquiz")
        return
    humans = max(0, await bot.get_chat_member_count(message.chat.id) - 1)
    user = message.from_user
    st = {"host": user.id, "host_name": user.first_name or "Ведущий", "last": time.time(),
          "step": "mode" if humans >= 3 else "length", "mode": "solo", "n": 0, "players": {}, "teams": [],
          "msg": 0}
    text, kb = render(st)
    sent = await message.answer(text, reply_markup=kb)
    st["msg"] = sent.message_id
    await save(redis, message.chat.id, st)


async def is_admin(bot: Bot, chat_id: int, uid: int) -> bool:
    member = await bot.get_chat_member(chat_id, uid)
    return member.status in ("creator", "administrator")


async def can_control(bot: Bot, chat_id: int, st: dict, uid: int) -> bool:
    return uid == st["host"] or time.time() - st["last"] > HOST_IDLE or await is_admin(bot, chat_id, uid)


@router.callback_query(ShowCb.filter(F.a.in_({"mode", "n", "split", "join", "unjoin", "pick", "go", "len"})))
async def on_setup(cb: CallbackQuery, callback_data: ShowCb, bot: Bot, db: DB, tmdb: TMDB, redis: Redis,
                   nlq: QueryParser, http: httpx.AsyncClient) -> None:
    chat_id = cb.message.chat.id
    st = await load(redis, chat_id)
    if not st or st["msg"] != cb.message.message_id:
        await cb.answer("Эта подготовка устарела — начните заново: /quiz", show_alert=True)
        return
    a, v, uid = callback_data.a, callback_data.v, cb.from_user.id
    name = cb.from_user.first_name or "Игрок"

    if a in ("join", "unjoin", "pick"):  # действия игроков — доступны всем
        if a == "join" and st["step"] == "lobby":
            st["players"][str(uid)] = name
        elif a == "unjoin" and st["step"] == "lobby":
            st["players"].pop(str(uid), None)
        elif a == "pick" and st["step"] == "pick" and 0 <= v < len(st["teams"]):
            st["players"][str(uid)] = name
            for t in st["teams"]:
                if uid in t["members"]:
                    t["members"].remove(uid)
            st["teams"][v]["members"].append(uid)
        else:
            await cb.answer()
            return
        await save(redis, chat_id, st)
        await redraw(bot, chat_id, st)
        await cb.answer("Готово")
        return

    if not await can_control(bot, chat_id, st, uid):
        await cb.answer(f"Настройки выбирает ведущий — {st['host_name']} 🙂", show_alert=True)
        return
    st["last"], st["host"], st["host_name"] = time.time(), uid, name if uid != st["host"] else st["host_name"]

    if a == "mode" and st["step"] == "mode":
        st["mode"] = "team" if v else "solo"
        st["step"] = "teams_n" if v else "length"
    elif a == "n" and st["step"] == "teams_n" and 2 <= v <= 5:
        st["n"], st["step"] = v, "split"
    elif a == "split" and st["step"] == "split":
        if v:
            st["teams"] = [{"name": None, "members": [], "ask": None} for _ in range(st["n"])]
            st["step"] = "pick"
        else:
            st["step"] = "lobby"
    elif a == "go" and st["step"] == "lobby":
        players = [int(u) for u in st["players"]]
        if len(players) < st["n"]:
            await cb.answer(f"Нужно хотя бы {st['n']} игроков — по одному на команду", show_alert=True)
            return
        random.shuffle(players)
        st["teams"] = [{"name": None, "members": players[i::st["n"]], "ask": None} for i in range(st["n"])]
        await begin_naming(bot, chat_id, st, redis, nlq)
    elif a == "go" and st["step"] == "pick":
        st["teams"] = [t for t in st["teams"] if t["members"]]
        if len(st["teams"]) < 2:
            await cb.answer("Нужны хотя бы две команды, в каждой — хотя бы один игрок", show_alert=True)
            return
        await begin_naming(bot, chat_id, st, redis, nlq)
    elif a == "len" and st["step"] == "length":
        await cb.answer("Поехали!")
        await launch(bot, chat_id, st, bool(v), db, tmdb, redis, nlq, http)
        return
    else:
        await cb.answer()
        return
    await save(redis, chat_id, st)
    await redraw(bot, chat_id, st)
    await cb.answer()


# --- названия команд --------------------------------------------------------------------------------------


async def begin_naming(bot: Bot, chat_id: int, st: dict, redis: Redis, nlq: QueryParser) -> None:
    st["step"] = "naming"
    await save(redis, chat_id, st)
    await redraw(bot, chat_id, st)
    for i, t in enumerate(st["teams"]):
        captain = t["members"][0]
        members = ", ".join(mention(u, st["players"].get(str(u), "Игрок")) for u in t["members"])
        sent = await bot.send_message(
            chat_id, f"{COLORS[i]} Команда {i + 1}: {members}\n\n"
                     f"Капитан {mention(captain, st['players'].get(str(captain), 'Игрок'))}, "
                     f"<b>ответьте на это сообщение</b> названием команды (до 25 символов). "
                     f"Можно любому игроку команды. Через {NAME_WAIT} секунд предложу варианты.",
            reply_markup=ForceReply(selective=True, input_field_placeholder="Название команды"))
        t["ask"] = sent.message_id
    await save(redis, chat_id, st)
    _spawn(naming_timer(bot, chat_id, redis, nlq, st["msg"]))


async def naming_timer(bot: Bot, chat_id: int, redis: Redis, nlq: QueryParser, setup_msg: int) -> None:
    await asyncio.sleep(NAME_WAIT)
    st = await load(redis, chat_id)
    if not st or st["msg"] != setup_msg or st["step"] != "naming":
        return
    for i, t in enumerate(st["teams"]):
        if t["name"]:
            continue
        t["ideas"] = await team_name_ideas(nlq.llm if nlq else None)
        rows = [[_btn(idea, "nm", i * 10 + j)] for j, idea in enumerate(t["ideas"])]
        await bot.send_message(chat_id, f"{COLORS[i]} Команда {i + 1}, выберите название (или всё ещё можно "
                                        f"ответить своим на сообщение выше). Через {IDEAS_WAIT} секунд выберу сам:",
                               reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await save(redis, chat_id, st)
    await asyncio.sleep(IDEAS_WAIT)
    st = await load(redis, chat_id)
    if not st or st["msg"] != setup_msg or st["step"] != "naming":
        return
    for i, t in enumerate(st["teams"]):
        if not t["name"]:
            t["name"] = (t.get("ideas") or [f"Команда {i + 1}"])[0]
            await bot.send_message(chat_id, f"{COLORS[i]} Назову вас «{escape(t['name'])}» 😉")
    await finish_naming(bot, chat_id, st, redis)


async def finish_naming(bot: Bot, chat_id: int, st: dict, redis: Redis) -> None:
    if all(t["name"] for t in st["teams"]) and st["step"] == "naming":
        st["step"] = "length"
        st["last"] = time.time()
        await save(redis, chat_id, st)
        try:
            await bot.delete_message(chat_id, st["msg"])
        except TelegramBadRequest:
            pass
        text, kb = render(st)
        sent = await bot.send_message(chat_id, "Все команды на месте!\n\n" + text, reply_markup=kb)
        st["msg"] = sent.message_id
        await save(redis, chat_id, st)


def _set_name(st: dict, i: int, name: str) -> bool:
    name = " ".join(name.split())[:25]
    if not name or st["teams"][i]["name"]:
        return False
    st["teams"][i]["name"] = name
    return True


@router.message(F.chat.type.in_({"group", "supergroup"}), F.reply_to_message.from_user.is_bot, F.text)
async def on_team_name(message: Message, bot: Bot, redis: Redis) -> None:
    st = await load(redis, message.chat.id)
    if not st or st["step"] != "naming":
        return
    i = next((k for k, t in enumerate(st["teams"]) if t["ask"] == message.reply_to_message.message_id), None)
    if i is None or message.from_user.id not in st["teams"][i]["members"]:
        return
    if _set_name(st, i, message.text):
        await message.reply(f"{COLORS[i]} Команда «{escape(st['teams'][i]['name'])}» — принято ✅")
        await save(redis, message.chat.id, st)
        await finish_naming(bot, message.chat.id, st, redis)


@router.callback_query(ShowCb.filter(F.a == "nm"))
async def on_name_pick(cb: CallbackQuery, callback_data: ShowCb, bot: Bot, redis: Redis) -> None:
    st = await load(redis, cb.message.chat.id)
    i, j = divmod(callback_data.v, 10)
    if not st or st["step"] != "naming" or i >= len(st["teams"]):
        await cb.answer()
        return
    team = st["teams"][i]
    if cb.from_user.id not in team["members"]:
        await cb.answer("Название выбирает сама команда 🙂", show_alert=True)
        return
    ideas = team.get("ideas") or []
    if j < len(ideas) and _set_name(st, i, ideas[j]):
        await cb.message.edit_text(f"{COLORS[i]} Команда «{escape(team['name'])}» ✅")
        await save(redis, cb.message.chat.id, st)
        await finish_naming(bot, cb.message.chat.id, st, redis)
    await cb.answer()


# --- игра ------------------------------------------------------------------------------------------------------


async def launch(bot: Bot, chat_id: int, st: dict, full: bool, db: DB, tmdb: TMDB, redis: Redis,
                 nlq: QueryParser, http: httpx.AsyncClient) -> None:
    keys = _keys(chat_id)
    if not await redis.set(keys["active"], st["host"], nx=True, ex=3600):
        await bot.send_message(chat_id, "Квиз уже идёт 🙂")
        return
    await redis.delete(keys["setup"], keys["stop"])
    try:
        await bot.edit_message_reply_markup(chat_id=chat_id, message_id=st["msg"], reply_markup=None)
    except TelegramBadRequest:
        pass
    rounds = (MAIN_ROUNDS if full else random.sample(MAIN_ROUNDS, 3)) + ["final"]
    if not (nlq and nlq.llm) and "emoji" in rounds:  # без LLM эмодзи не придумать — заменяем кадром
        rounds[rounds.index("emoji")] = "frame"
    teams = [{"name": t["name"], "color": COLORS[i], "members": t["members"]} for i, t in enumerate(st["teams"])]
    board = Scoreboard(team_mode=st["mode"] == "team", teams=teams,
                       names={int(u): n for u, n in st["players"].items()})
    _spawn(run_show(bot, chat_id, board, rounds, db, tmdb, redis, nlq.llm if nlq else None, http))


async def publish_game(redis: Redis, chat_id: int, board: Scoreboard, game_id: int) -> None:
    """Составы — в Redis, чтобы кнопки ставок и «вступить» знали, кто в какой команде."""
    data = {"game": game_id, "team_mode": board.team_mode, "teams": board.teams, "names": board.names}
    await redis.set(_keys(chat_id)["game"], json.dumps(data, ensure_ascii=False), ex=3600)


async def sync_game(redis: Redis, chat_id: int, board: Scoreboard) -> None:
    raw = await redis.get(_keys(chat_id)["game"])
    if raw:
        data = json.loads(raw)
        board.teams = data["teams"]
        board.names.update({int(k): v for k, v in data["names"].items()})


async def ask(bot: Bot, chat_id: int, q: Question, title: str, open_s: int, redis: Redis, game_id: int,
              http: httpx.AsyncClient, parts: bool = False) -> tuple[str, float]:
    """Отправить вопрос (фото + викторина). → (poll_id, время старта). parts — «кадр по частям» с мозаикой."""
    photo_msg = None
    stages: list[bytes] = []
    if q.image:
        if parts:
            try:
                resp = await http.get(q.image)
                resp.raise_for_status()
                stages = frame_stages(resp.content)
            except (httpx.HTTPError, OSError) as exc:
                log.warning("кадр по частям: %s", exc)
        if stages:
            photo_msg = await bot.send_photo(chat_id, BufferedInputFile(stages[0], "frame.jpg"),
                                             caption=f"{title}: кадр проясняется каждые 10 секунд")
        else:
            photo_msg = await bot.send_photo(chat_id, q.image, caption=title)
    text = f"{title}. " + ("Из какого фильма кадр выше?" if q.kind == "frame" else
                           "Кто на фото выше?" if q.kind == "who" else q.text)
    poll = await bot.send_poll(chat_id, question=text[:300], options=q.options, type="quiz",
                               correct_option_id=q.correct, is_anonymous=False, open_period=open_s,
                               explanation=q.explain[:200])
    started = time.time()
    await redis.set(f"show:poll:{poll.poll.id}", json.dumps({"game": game_id, "start": started}), ex=7200)
    if stages and photo_msg:
        for stage in stages[1:]:
            await asyncio.sleep(10)
            try:
                await bot.edit_message_media(
                    media=InputMediaPhoto(media=BufferedInputFile(stage, "frame.jpg"), caption=title),
                    chat_id=chat_id, message_id=photo_msg.message_id)
            except TelegramBadRequest as exc:
                log.warning("кадр по частям: %s", exc)
        await asyncio.sleep(max(0, open_s - 20))
    else:
        await asyncio.sleep(open_s)
    await asyncio.sleep(2)  # последние ответы долетают
    return poll.poll.id, started


async def collect(redis: Redis, poll_id: str, started: float, board: Scoreboard) -> dict[int, tuple[int, float]]:
    """Ответы на опрос (их складывает обработчик poll_answer в kinoquiz.py). Заодно запоминаем имена игроков."""
    raw = await redis.hgetall(f"show:ans:{poll_id}")
    out = {}
    for uid, value in raw.items():
        item = json.loads(value)
        out[int(uid)] = (item["o"], item["t"] - started)
        board.names.setdefault(int(uid), item.get("n") or "Игрок")
    await redis.delete(f"show:ans:{poll_id}", f"show:poll:{poll_id}")
    return out


async def stakes(bot: Bot, chat_id: int, board: Scoreboard, redis: Redis, game_id: int, n: int) -> dict:
    """Приём ставок перед финальным вопросом. → {команда или uid: %}."""
    key = f"show:bets:{game_id}"
    await redis.delete(key)
    if board.team_mode:
        rows = [[_btn(f"{t['color']} {p}%", "bet", i * 10 + k) for k, p in enumerate(STAKES)]
                for i, t in enumerate(board.teams)]
        hint = "Любой игрок команды жмёт ставку своей команды (последнее нажатие считается)."
    else:
        rows = [[_btn(f"{p}%", "bet", k) for k, p in enumerate(STAKES)]]
        hint = "Каждый ставит за себя."
    lines = "\n".join(f"{name}: {pts}" for name, pts in board.table())
    await bot.send_message(chat_id, f"🎰 <b>Ставки на финальный вопрос {n}/{TASKS}!</b> {BET_WAIT} секунд.\n"
                                    f"Сколько процентов своих очков ставите? {hint}\n\n{lines}",
                           reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await asyncio.sleep(BET_WAIT)
    raw = await redis.hgetall(key)
    return {int(k): int(v) for k, v in raw.items()}


@router.callback_query(ShowCb.filter(F.a.in_({"bet", "late"})))
async def on_game_button(cb: CallbackQuery, callback_data: ShowCb, redis: Redis) -> None:
    raw = await redis.get(_keys(cb.message.chat.id)["game"])
    if not raw:
        await cb.answer("Игра уже закончилась")
        return
    game = json.loads(raw)
    uid = cb.from_user.id
    team = next((i for i, t in enumerate(game["teams"]) if uid in t["members"]), None)
    if callback_data.a == "late":
        if not game["team_mode"] or team is not None or callback_data.v >= len(game["teams"]):
            await cb.answer("Вы уже в игре 🙂" if team is not None else "")
            return
        game["teams"][callback_data.v]["members"].append(uid)
        game["names"][str(uid)] = cb.from_user.first_name or "Игрок"
        await redis.set(_keys(cb.message.chat.id)["game"], json.dumps(game, ensure_ascii=False), ex=3600)
        await cb.answer(f"Вы в команде {game['teams'][callback_data.v]['name']}!", show_alert=True)
        return
    key = f"show:bets:{game['game']}"
    if game["team_mode"]:
        i, k = divmod(callback_data.v, 10)
        if team != i:
            await cb.answer("Ставку делает сама команда 🙂", show_alert=True)
            return
        await redis.hset(key, i, STAKES[k])
    else:
        k = callback_data.v
        await redis.hset(key, uid, STAKES[k])
    await redis.expire(key, 600)
    await cb.answer(f"Ставка {STAKES[k]}% принята")


def board_text(board: Scoreboard, title: str) -> str:
    lines, place, prev = [], 0, None
    for i, (name, pts) in enumerate(board.table()):
        if pts != prev:
            place, prev = i + 1, pts
        mark = MEDALS[place - 1] if place <= 3 else f"{place}."
        lines.append(f"{mark} {escape(name)} — <b>{pts}</b>")
    return f"📊 <b>{title}</b>\n\n" + ("\n".join(lines) or "Пока никто не набрал очков")


def late_kb(board: Scoreboard) -> InlineKeyboardMarkup | None:
    if not board.team_mode:
        return None
    return InlineKeyboardMarkup(inline_keyboard=[[_btn(f"➕ В {t['color']} {t['name']}", "late", i)]
                                                 for i, t in enumerate(board.teams)])


async def run_show(bot: Bot, chat_id: int, board: Scoreboard, rounds: list[str], db: DB, tmdb: TMDB, redis: Redis,
                   llm, http: httpx.AsyncClient) -> None:
    keys = _keys(chat_id)
    game_id = None
    try:
        game_id = await db.quiz_start(chat_id, "group")
        await publish_game(redis, chat_id, board, game_id)
        lineup = "\n".join(f"{t['color']} <b>{escape(t['name'])}</b>: "
                           + ", ".join(escape(board.names.get(u, "?")) for u in t["members"]) for t in board.teams)
        rules = ("Очки команды — средний результат её игроков × 10, самой быстрой верной команде +3."
                 if board.team_mode else "За верный ответ 10 очков, самому быстрому +3.")
        await bot.send_message(chat_id, "🎬 <b>КиноКвиз начинается!</b>\n\n" + (lineup + "\n\n" if lineup else "")
                               + "Раунды: " + " → ".join(ROUNDS[r][0] for r in rounds) + f"\n{rules}")
        await asyncio.sleep(PAUSE)
        used: set[int] = set()
        for r_no, kind in enumerate(rounds, 1):
            title, about, kinds, open_s = ROUNDS[kind]
            await bot.send_message(chat_id, f"<b>Раунд {r_no}/{len(rounds)}: {title}</b>\n{about}")
            await asyncio.sleep(PAUSE)
            plan = [(s, j) for s in range(BLITZ_SERIES) for j in range(BLITZ_LEN)] if kind == "blitz" else \
                [(0, j) for j in range(TASKS)]
            for series, j in plan:
                if await redis.get(keys["stop"]):
                    raise StopShow
                if kind == "blitz" and j == 0:
                    await bot.send_message(chat_id, f"⚡ Серия {series + 1}/{BLITZ_SERIES} — {BLITZ_LEN} вопросов "
                                                    "подряд!")
                    await asyncio.sleep(2)
                q = await make_question(tmdb, redis, used, kinds, llm=llm)
                if not q:
                    continue
                await sync_game(redis, chat_id, board)
                bets = await stakes(bot, chat_id, board, redis, game_id, j + 1) if kind == "final" else {}
                label = f"{title} · {series * BLITZ_LEN + j + 1}" if kind == "blitz" else f"{title} · {j + 1}/{TASKS}"
                poll_id, started = await ask(bot, chat_id, q, label, open_s, redis, game_id, http,
                                             parts=kind == "parts")
                answers = await collect(redis, poll_id, started, board)
                await sync_game(redis, chat_id, board)
                if kind == "final":
                    delta = board.settle_stakes(answers, q.correct, bets)
                    changes = [f"{escape(board.label(k))}: {'+' if d >= 0 else ''}{round(d)}"
                               for k, d in delta.items() if round(d)]
                    await bot.send_message(chat_id, "🎰 Итог ставки: " + ("; ".join(changes) or "без изменений"))
                board.score(answers, q.correct, "parts" if kind == "parts" else kind)  # в финале — ещё и обычные очки
                if kind != "blitz":
                    await asyncio.sleep(PAUSE)
            if kind != "final":
                await bot.send_message(chat_id, board_text(board, f"После раунда {r_no}"), reply_markup=late_kb(board))
                await asyncio.sleep(PAUSE + 2)
        await finish_show(bot, chat_id, board, game_id, db)
    except StopShow:
        await bot.send_message(chat_id, "⏹ Квиз остановлен.\n\n" + board_text(board, "Счёт на момент остановки"))
        if game_id:
            await save_results(db, game_id, board)
    except Exception:  # noqa: BLE001 — игра в фоне: сообщаем в чат и пишем в лог
        log.exception("КиноШоу в чате %s упало", chat_id)
        try:
            await bot.send_message(chat_id, "Квиз прервался из-за ошибки 😿 Попробуйте ещё раз: /quiz")
        except Exception:  # noqa: BLE001
            pass
    finally:
        await redis.delete(keys["active"], keys["stop"], keys["game"])


class StopShow(Exception):
    """Ведущий или админ нажал /stopquiz."""


async def save_results(db: DB, game_id: int, board: Scoreboard) -> None:
    # В личный рейтинг /quiztop — сырые очки игрока (как в быстром квизе: 1 за верный ответ, до 3 за кадр по частям)
    await db.quiz_finish(game_id, [(uid, round(p), round(p)) for uid, p in board.contrib.items()])
    if board.team_mode:
        await db.quiz_team_results(game_id, [(i, t["name"], round(board.totals.get(i, 0)), t["members"])
                                             for i, t in enumerate(board.teams)])


async def finish_show(bot: Bot, chat_id: int, board: Scoreboard, game_id: int, db: DB) -> None:
    await save_results(db, game_id, board)
    table = board.table()
    lines = [board_text(board, "Финальный счёт")]
    if table and table[0][1] > 0:
        winners = [name for name, pts in table if pts == table[0][1]]
        lines.insert(0, "🏆 <b>Победа: " + ", ".join(escape(w) for w in winners) + "!</b>\n")
    mvp = board.mvp()
    if mvp:
        lines.append(f"\n⭐ MVP: {mention(mvp[0], board.names.get(mvp[0], 'Игрок'))} — {mvp[1]} очк. в копилку")
    fastest = board.fastest_label()
    if fastest:
        lines.append(f"⚡ Самые быстрые: {escape(fastest)}")
    lines.append("\nОбщий рейтинг беседы: /quiztop")
    kb = InlineKeyboardMarkup(inline_keyboard=[[_btn("🔁 Реванш тем же составом", "rematch")]]) \
        if board.team_mode else None
    sent = await bot.send_message(chat_id, "\n".join(lines), reply_markup=kb)
    if board.team_mode:  # для реванша запоминаем составы (в памяти: после перезапуска бота — просто новая игра)
        _rematch[chat_id] = {"msg": sent.message_id, "teams": board.teams, "names": board.names}


_rematch: dict[int, dict] = {}


@router.callback_query(ShowCb.filter(F.a == "rematch"))
async def on_rematch(cb: CallbackQuery, bot: Bot, redis: Redis) -> None:
    chat_id = cb.message.chat.id
    prev = _rematch.get(chat_id)
    if not prev or prev["msg"] != cb.message.message_id:
        await cb.answer("Составы уже забылись — начните заново: /quiz", show_alert=True)
        return
    if await redis.get(_keys(chat_id)["active"]):
        await cb.answer("Квиз уже идёт 🙂")
        return
    st = {"host": cb.from_user.id, "host_name": cb.from_user.first_name or "Ведущий", "last": time.time(),
          "step": "length", "mode": "team", "n": len(prev["teams"]),
          "players": {str(u): n for u, n in prev["names"].items()},
          "teams": [{"name": t["name"], "members": t["members"], "ask": None} for t in prev["teams"]], "msg": 0}
    text, kb = render(st)
    sent = await cb.message.answer("🔁 <b>Реванш!</b>\n\n" + text, reply_markup=kb)
    st["msg"] = sent.message_id
    await save(redis, chat_id, st)
    await cb.answer()
