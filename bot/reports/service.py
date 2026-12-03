"""Сбор данных, отрисовка и отправка «Кино-итогов»."""
from __future__ import annotations

import io
import logging
from datetime import datetime
from zoneinfo import ZoneInfo

import httpx
from aiogram import Bot
from aiogram.types import BufferedInputFile, InlineKeyboardButton, InlineKeyboardMarkup, InputMediaPhoto
from PIL import Image

from ..db import DB
from ..tmdb import IMG_BASE
from ..ui import COUNTRIES, QuizCb
from . import render

log = logging.getLogger(__name__)

MONTHS_NOM = ["январь", "февраль", "март", "апрель", "май", "июнь", "июль", "август", "сентябрь",
              "октябрь", "ноябрь", "декабрь"]
MONTHS_PREP = ["январе", "феврале", "марте", "апреле", "мае", "июне", "июле", "августе", "сентябре",
               "октябре", "ноябре", "декабре"]
MOOD_LABELS = {"laugh": "Посмеяться", "thrill": "Пощекотать нервы", "touch": "Растрогаться",
               "think": "Подумать", "adv": "Приключения", "relax": "Расслабиться"}

DEFAULT_TZ = "Europe/Moscow"


def month_bounds(year: int, month: int, tz: str) -> tuple[datetime, datetime, datetime]:
    """Начало месяца, начало следующего и начало предыдущего — в часовом поясе пользователя."""
    zone = ZoneInfo(tz or DEFAULT_TZ)
    start = datetime(year, month, 1, tzinfo=zone)
    end = datetime(year + (month == 12), month % 12 + 1, 1, tzinfo=zone)
    prev = datetime(year - (month == 1), (month - 2) % 12 + 1, 1, tzinfo=zone)
    return start, end, prev


def period_key(year: int, month: int) -> str:
    return f"{year}-{month:02d}"


def _time_fun(minutes: int) -> str | None:
    if minutes >= 530:
        n = minutes // 530
        return f"Это как {n} {render.plural(n, 'перелёт', 'перелёта', 'перелётов')} Москва — Владивосток"
    if minutes >= 150:
        n = minutes // 150
        return f"Это как {n} {render.plural(n, 'перелёт', 'перелёта', 'перелётов')} Москва — Сочи"
    return None


def _delta(films: int, prev: int, month: int) -> str | None:
    if not prev:
        return None
    prev_name = MONTHS_PREP[(month - 2) % 12]
    diff = films - prev
    if diff > 0:
        return f"На {diff} больше, чем в {prev_name}"
    if diff < 0:
        return f"На {-diff} меньше, чем в {prev_name}"
    return f"Столько же, сколько в {prev_name}"


def _span(years: int) -> str:
    return f"разброс {years} {render.plural(years, 'год', 'года', 'лет')}"


def _critic_note(critic: float | None) -> str | None:
    if critic is None:
        return None
    critic = float(critic)
    if abs(critic) < 0.3:
        return "совпадает со зрителями TMDB"
    word = "щедрее" if critic > 0 else "строже"
    return f"{word} зрителей TMDB на {abs(critic):.1f}".replace(".", ",")


async def build(db: DB, user_id: int, year: int, month: int, tz: str = DEFAULT_TZ) -> dict | None:
    start, end, prev = month_bounds(year, month, tz)
    raw = await db.report_data(user_id, start, end, prev)
    films = raw["films"]
    if not films:
        return None

    cards = []
    if raw["genre"]:
        n = raw["genre"]["n"]
        cards.append(("Любимый жанр", raw["genre"]["name"].capitalize(),
                      f"{n} {render.plural(n, 'фильм', 'фильма', 'фильмов')} из {films}"))
    if raw["mood"] in MOOD_LABELS:
        cards.append(("Настроение месяца", MOOD_LABELS[raw["mood"]], "по твоим опросам"))
    if raw["actor"]:
        n = raw["actor"]["n"]
        films_word = render.plural(n, "фильме", "фильмах", "фильмах")
        cards.append(("Актёр месяца", raw["actor"]["name"], f"в {n} {films_word}"))
    if raw["avg_rating"] is not None:
        cards.append(("Средняя оценка", f"{float(raw['avg_rating']):.1f} из 10".replace(".", ","),
                      _critic_note(raw["critic"])))
    if raw["countries"]:
        k = len(raw["countries"])
        names = ", ".join(COUNTRIES.get(c["code"], c["code"]) for c in raw["countries"][:3])
        cards.append(("География", f"{k} {render.plural(k, 'страна', 'страны', 'стран')}", names))
    if raw["min_year"] and raw["max_year"] and raw["min_year"] != raw["max_year"]:
        cards.append(("Машина времени", f"{raw['min_year']} — {raw['max_year']}",
                      _span(raw["max_year"] - raw["min_year"])))

    discovery = raw["discovery"]
    if discovery and raw["best"] and discovery["tmdb_id"] == raw["best"]["tmdb_id"]:
        discovery = None

    return {
        "year": year, "month": month,
        "month_nom": MONTHS_NOM[month - 1],
        "period_label": f"{MONTHS_NOM[month - 1]} {year}",
        "films": films,
        "minutes": int(raw["minutes"]),
        "time_fun": _time_fun(int(raw["minutes"])),
        "delta_text": _delta(films, raw["prev_films"], month),
        "best": raw["best"],
        "discovery": discovery,
        "cards": cards[:6],
        "film_list": raw["film_list"][:2],
    }


async def _poster(http: httpx.AsyncClient, path: str | None) -> Image.Image | None:
    if not path:
        return None
    try:
        resp = await http.get(IMG_BASE + path)
        resp.raise_for_status()
        return Image.open(io.BytesIO(resp.content))
    except (httpx.HTTPError, OSError) as exc:
        log.warning("Постер %s не загрузился: %s", path, exc)
        return None


async def render_report(r: dict, http: httpx.AsyncClient) -> list[bytes]:
    if r["films"] <= 2 or not r["best"]:
        return [render.short(r)]
    poster = await _poster(http, r["best"].get("poster_path"))
    return [
        render.cover(r, "1/3"),
        render.film_of_month(r, poster, "2/3"),
        render.numbers(r, "3/3"),
    ]


def follow_up_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="🎲 Подборка под настроение", callback_data=QuizCb(step=-1, value="new").pack()),
    ]])


async def send(bot: Bot, chat_id: int, r: dict, images: list[bytes], preview: bool = False) -> list[str]:
    """Отправляет альбом и сообщение под ним. Возвращает file_id картинок."""
    period = f"{r['period_label']}"
    media = [InputMediaPhoto(media=BufferedInputFile(img, filename=f"kinokot-{i + 1}.jpg"))
             for i, img in enumerate(images)]
    media[0].caption = f"🎬 Кино-итоги · {period}" + (" (на сегодня)" if preview else "")
    sent = await bot.send_media_group(chat_id, media)
    next_month = MONTHS_NOM[r["month"] % 12]
    text = ("Перешли альбом друзьям — пусть знают, какой ты киноман 🍿"
            if not preview else "Итоги ещё не окончательные: месяц продолжается.")
    text += f"\n\nПодобрать что-нибудь на {next_month}?" if not preview else ""
    await bot.send_message(chat_id, text, reply_markup=follow_up_kb() if not preview else None)
    return [m.photo[-1].file_id for m in sent if m.photo]
