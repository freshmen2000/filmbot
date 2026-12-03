"""Опрос «Фильм под настроение»: 5 вопросов → параметры /discover → карусель."""
import random
from datetime import date

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from .. import carousel
from ..db import DB
from ..tmdb import TMDB
from ..ui import BTN_MOOD, QuizCb

router = Router(name="quiz")

QUESTIONS = [
    ("mood", "Какое у тебя настроение?", [
        ("laugh", "😂 Посмеяться"), ("thrill", "😱 Пощекотать нервы"),
        ("touch", "🥲 Растрогаться"), ("think", "🤯 Подумать"),
        ("adv", "🚀 Приключения"), ("relax", "😌 Расслабиться"),
    ]),
    ("company", "С кем смотришь?", [
        ("alone", "🙋 Один"), ("couple", "💕 Вдвоём"),
        ("friends", "🍻 С друзьями"), ("family", "👨‍👩‍👧 С семьёй и детьми"),
    ]),
    ("time", "Сколько есть времени?", [
        ("90", "⏱ До 1,5 часа"), ("120", "🕑 До 2 часов"), ("any", "♾ Неважно"),
    ]),
    ("era", "Какое кино хочется?", [
        ("new", "🆕 Новинки"), ("2000s", "📀 2000–2010-е"),
        ("classic", "🎞 Классика"), ("any", "🤷 Неважно"),
    ]),
    ("excl", "Чего точно не надо? Можно выбрать несколько.", [
        ("27", "Ужасы"), ("16", "Мультфильмы"), ("18", "Тяжёлые драмы"),
    ]),
]
LAST = len(QUESTIONS) - 1

MOOD_GENRES = {
    "laugh": "35",
    "thrill": "53|27|9648",
    "touch": "18|10749",
    "think": "878|9648",
    "adv": "12|28|14",
    "relax": "35|10751|10749",
}

INTRO = "Хочешь классный фильм под настроение? Ответь на 5 вопросов — и я соберу подборку!"


def build_params(answers: dict, excl: list[str]) -> dict:
    params: dict = {
        "sort_by": "popularity.desc",
        "vote_average.gte": 6.5,
        "vote_count.gte": 300,
        "with_runtime.gte": 60,
        "include_adult": "false",
    }
    without = set(excl)
    if "18" in without:
        without.add("10752")  # «тяжёлые драмы» — заодно и военные
    if answers.get("mood") in MOOD_GENRES:
        params["with_genres"] = MOOD_GENRES[answers["mood"]]
    if answers.get("company") == "family":
        params["certification_country"] = "US"
        params["certification.lte"] = "PG-13"
        without.add("27")
    if answers.get("time") == "90":
        params["with_runtime.lte"] = 100
    elif answers.get("time") == "120":
        params["with_runtime.lte"] = 130
    era = answers.get("era")
    if era == "new":
        params["primary_release_date.gte"] = f"{date.today().year - 3}-01-01"
        params["vote_count.gte"] = 100
    elif era == "2000s":
        params["primary_release_date.gte"] = "2000-01-01"
        params["primary_release_date.lte"] = "2019-12-31"
    elif era == "classic":
        params["primary_release_date.lte"] = "1999-12-31"
    if without:
        params["without_genres"] = ",".join(sorted(without))
    return params


def question_view(step: int, quiz: dict) -> tuple[str, InlineKeyboardMarkup]:
    key, question, options = QUESTIONS[step]
    progress = "●" * (step + 1) + "○" * (LAST - step)
    text = (f"{INTRO}\n\n" if step == 0 else "") + f"<i>{progress}  {step + 1}/{LAST + 1}</i>\n\n<b>{question}</b>"

    rows: list[list[InlineKeyboardButton]] = []
    row: list[InlineKeyboardButton] = []
    for value, label in options:
        if key == "excl":
            label = ("✅ " if value in quiz["excl"] else "▫️ ") + label
        row.append(InlineKeyboardButton(text=label, callback_data=QuizCb(step=step, value=value).pack()))
        if len(row) == 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)

    nav: list[InlineKeyboardButton] = []
    if step > 0:
        nav.append(InlineKeyboardButton(text="← Назад", callback_data=QuizCb(step=step, value="back").pack()))
    if key == "excl":
        nav.append(InlineKeyboardButton(text="🎬 Готово", callback_data=QuizCb(step=step, value="done").pack()))
    else:
        nav.append(InlineKeyboardButton(text="Пропустить", callback_data=QuizCb(step=step, value="skip").pack()))
    rows.append(nav)
    return text, InlineKeyboardMarkup(inline_keyboard=rows)


async def start_quiz(message: Message, state: FSMContext, edit: bool = False) -> None:
    await state.set_state(None)
    quiz = {"step": 0, "answers": {}, "excl": []}
    await state.update_data(quiz=quiz)
    text, kb = question_view(0, quiz)
    if edit and not message.photo:
        await message.edit_text(text, reply_markup=kb)
    else:
        await message.answer(text, reply_markup=kb)


@router.message(Command("mood"))
@router.message(F.text == BTN_MOOD)
async def cmd_mood(message: Message, state: FSMContext) -> None:
    await start_quiz(message, state)


@router.callback_query(QuizCb.filter())
async def on_quiz(cb: CallbackQuery, callback_data: QuizCb, state: FSMContext, db: DB, tmdb: TMDB) -> None:
    data = await state.get_data()
    quiz = data.get("quiz")
    value, step = callback_data.value, callback_data.step

    if value == "new":
        # Кнопка «Подборка под настроение» из итогов или поиска — опрос новым сообщением.
        await start_quiz(cb.message, state)
        await cb.answer()
        return

    if value == "restart" or not quiz or quiz.get("step") != step:
        # Нажали кнопку в старом опросе — начинаем заново в этом же сообщении.
        await start_quiz(cb.message, state, edit=True)
        await cb.answer()
        return

    key = QUESTIONS[step][0]
    if value == "back":
        step -= 1
    elif key == "excl" and value != "done":
        excl = quiz["excl"]
        if value in excl:
            excl.remove(value)
        else:
            excl.append(value)
    elif value == "done":
        await cb.answer("Подбираю фильмы…")
        await finish(cb, state, db, tmdb, quiz)
        return
    else:
        quiz["answers"][key] = None if value == "skip" else value
        step += 1

    quiz["step"] = step
    await state.update_data(quiz=quiz)
    text, kb = question_view(step, quiz)
    await cb.message.edit_text(text, reply_markup=kb)
    await cb.answer()


async def finish(cb: CallbackQuery, state: FSMContext, db: DB, tmdb: TMDB, quiz: dict) -> None:
    await db.save_mood_answers(cb.from_user.id, {**quiz["answers"], "excl": quiz["excl"]})
    params = build_params(quiz["answers"], quiz["excl"])

    first = await tmdb.discover(params, 1)
    total = first.get("total_pages") or 0
    car = {"source": "quiz", "params": params, "page": random.randint(1, max(min(total, 5), 1)),
           "total_pages": total, "shown": [], "items": [], "idx": 0}
    if total:
        exclude = await db.library_ids(cb.from_user.id)
        if not await carousel.next_batch(car, tmdb, exclude):
            car["page"] = 1
            await carousel.next_batch(car, tmdb, set())

    if not car["items"]:
        kb = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="🔁 Пройти заново", callback_data=QuizCb(step=0, value="restart").pack()),
        ]])
        await cb.message.edit_text("Под такие условия ничего не нашлось 😿 Попробуй ослабить фильтры.",
                                   reply_markup=kb)
        await state.update_data(quiz=None)
        return

    await cb.message.delete()
    sent = await carousel.show(cb.message, car)
    car["msg_id"] = sent.message_id
    await state.update_data(car=car, quiz=None)
