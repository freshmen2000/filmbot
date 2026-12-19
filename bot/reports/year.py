"""Кино-итоги года для приложения: те же слайды, что и месячные итоги бота, плюс «Топ года».

Работает на языке запроса (bot.lang): тексты, жанры и страны — по-русски или по-английски.
"""
from __future__ import annotations

import asyncio
import io
import logging
from datetime import datetime
from typing import Callable
from zoneinfo import ZoneInfo

from PIL import Image

from ..lang import is_en, tr
from . import render

log = logging.getLogger(__name__)
# Копии из service.py: тот модуль тянет aiogram, а итоги года нужны и API без бота (и тестам без зависимостей)
DEFAULT_TZ = "Europe/Moscow"
IMG_BASE = "https://image.tmdb.org/t/p/w500"
MONTHS_NOM = ["январь", "февраль", "март", "апрель", "май", "июнь", "июль", "август", "сентябрь",
              "октябрь", "ноябрь", "декабрь"]
MOOD_LABELS = {"laugh": "Посмеяться", "thrill": "Пощекотать нервы", "touch": "Растрогаться",
               "think": "Подумать", "adv": "Приключения", "relax": "Расслабиться"}

MONTHS_EN = ["January", "February", "March", "April", "May", "June", "July", "August", "September",
             "October", "November", "December"]
MOOD_EN = {"laugh": "Have a laugh", "thrill": "Get thrilled", "touch": "Be moved", "think": "Think",
           "adv": "Adventure", "relax": "Relax"}
COUNTRIES_EN = {
    "US": "USA", "RU": "Russia", "SU": "USSR", "GB": "UK", "FR": "France", "DE": "Germany", "IT": "Italy",
    "ES": "Spain", "JP": "Japan", "KR": "South Korea", "CN": "China", "IN": "India", "CA": "Canada",
    "AU": "Australia", "NZ": "New Zealand", "SE": "Sweden", "DK": "Denmark", "NO": "Norway", "FI": "Finland",
    "IE": "Ireland", "BE": "Belgium", "NL": "Netherlands", "MX": "Mexico", "BR": "Brazil", "AR": "Argentina",
    "HK": "Hong Kong", "TW": "Taiwan", "PL": "Poland", "CZ": "Czechia", "TR": "Turkey", "KZ": "Kazakhstan",
    "BY": "Belarus", "UA": "Ukraine", "AT": "Austria", "CH": "Switzerland", "HU": "Hungary",
}

TOP_SQL = """
    SELECT s.tmdb_id, s.title, s.year, um.rating, s.poster_path
      FROM user_movies um JOIN movie_snapshots s USING (tmdb_id)
     WHERE um.user_id = $1 AND um.status = 'watched' AND um.watched_at >= $2 AND um.watched_at < $3
       AND um.rating IS NOT NULL
     ORDER BY um.rating DESC, um.watched_at DESC LIMIT 5"""

MONTHS_SQL = """
    SELECT extract(month FROM um.watched_at AT TIME ZONE $4)::int AS m, count(*) AS n
      FROM user_movies um
     WHERE um.user_id = $1 AND um.status = 'watched' AND um.watched_at >= $2 AND um.watched_at < $3
     GROUP BY m ORDER BY n DESC, m LIMIT 1"""


def _films(n: int) -> str:
    return render.films_word(n)


def _time_fun(minutes: int) -> str | None:
    days = minutes / 1440
    if days >= 1:
        d = round(days, 1)
        txt = f"{d:g}".replace(".", ",")
        return tr(f"Это {txt} {render.plural(int(d), 'сутки', 'суток', 'суток')} без перерыва",
                  f"That's {d:g} days non-stop")
    if minutes >= 530:
        n = minutes // 530
        return tr(f"Это как {n} {render.plural(n, 'перелёт', 'перелёта', 'перелётов')} Москва — Владивосток",
                  f"Like {n} flight{'s' if n > 1 else ''} from Moscow to Vladivostok")
    return None


def _delta(films: int, prev: int, year: int) -> str | None:
    if not prev:
        return None
    diff = films - prev
    if diff > 0:
        return tr(f"На {diff} больше, чем в {year - 1}", f"{diff} more than in {year - 1}")
    if diff < 0:
        return tr(f"На {-diff} меньше, чем в {year - 1}", f"{-diff} fewer than in {year - 1}")
    return tr(f"Столько же, сколько в {year - 1}", f"Same as in {year - 1}")


def _critic(critic) -> str | None:
    if critic is None:
        return None
    critic = float(critic)
    if abs(critic) < 0.3:
        return tr("совпадает со зрителями TMDB", "in line with TMDB viewers")
    word = tr("щедрее", "more generous") if critic > 0 else tr("строже", "stricter")
    return tr(f"{word} зрителей TMDB на {abs(critic):.1f}".replace(".", ","),
              f"{word} than TMDB viewers by {abs(critic):.1f}")


async def _poster(http, path: str | None) -> Image.Image | None:
    if not path or http is None:
        return None
    try:
        resp = await http.get(IMG_BASE + path)
        resp.raise_for_status()
        return Image.open(io.BytesIO(resp.content))
    except Exception as exc:  # noqa: BLE001 — без постера слайд всё равно рисуется
        log.warning("Постер %s не загрузился: %s", path, exc)
        return None


async def build_year(db, user_id: int, year: int, tz: str = DEFAULT_TZ,
                     genre_name: Callable[[str], str] = lambda g: g,
                     country_name: Callable[[str], str] = lambda c: c) -> dict | None:
    zone = ZoneInfo(tz or DEFAULT_TZ)
    start, end = datetime(year, 1, 1, tzinfo=zone), datetime(year + 1, 1, 1, tzinfo=zone)
    raw = await db.report_data(user_id, start, end, datetime(year - 1, 1, 1, tzinfo=zone))
    films = raw["films"]
    if not films:
        return None
    top = [dict(r) for r in await db.pool.fetch(TOP_SQL, user_id, start, end)]
    busiest = await db.pool.fetchrow(MONTHS_SQL, user_id, start, end, tz or DEFAULT_TZ)

    cards = []
    if raw["genre"]:
        n = raw["genre"]["n"]
        cards.append((tr("Любимый жанр", "Favourite genre"), genre_name(raw["genre"]["name"]).capitalize(),
                      tr(f"{n} {render.plural(n, 'фильм', 'фильма', 'фильмов')} из {films}", f"{n} of {films} films")))
    if busiest and busiest["n"] >= 2:
        m, n = busiest["m"], busiest["n"]
        cards.append((tr("Самый киношный месяц", "Busiest month"),
                      tr(MONTHS_NOM[m - 1].capitalize(), MONTHS_EN[m - 1]), f"{n} {_films(n)}"))
    if raw["actor"]:
        n = raw["actor"]["n"]
        cards.append((tr("Актёр года", "Actor of the year"), raw["actor"]["name"],
                      tr(f"в {n} {render.plural(n, 'фильме', 'фильмах', 'фильмах')}", f"in {n} films")))
    if raw["avg_rating"] is not None:
        avg = float(raw["avg_rating"])
        cards.append((tr("Средняя оценка", "Average rating"),
                      tr(f"{avg:.1f} из 10".replace(".", ","), f"{avg:.1f} / 10"), _critic(raw["critic"])))
    if raw["countries"]:
        k = len(raw["countries"])
        names = ", ".join(COUNTRIES_EN.get(c["code"], c["code"]) if is_en() else country_name(c["code"])
                          for c in raw["countries"][:3])
        cards.append((tr("География", "Around the world"),
                      tr(f"{k} {render.plural(k, 'страна', 'страны', 'стран')}",
                         f"{k} countr{'y' if k == 1 else 'ies'}"),
                      names))
    if raw["mood"] in MOOD_LABELS and len(cards) < 6:
        cards.append((tr("Настроение года", "Mood of the year"),
                      tr(MOOD_LABELS[raw["mood"]], MOOD_EN[raw["mood"]]),
                      tr("по твоим опросам", "from your mood quizzes")))
    if raw["min_year"] and raw["max_year"] and raw["min_year"] != raw["max_year"] and len(cards) < 6:
        span = raw["max_year"] - raw["min_year"]
        cards.append((tr("Машина времени", "Time machine"), f"{raw['min_year']} — {raw['max_year']}",
                      tr(f"разброс {span} {render.plural(span, 'год', 'года', 'лет')}", f"a {span}-year span")))

    discovery = raw["discovery"]
    if discovery and raw["best"] and discovery["tmdb_id"] == raw["best"]["tmdb_id"]:
        discovery = None
    best = dict(raw["best"]) if raw["best"] else None
    if best and best.get("genre"):
        best["genre"] = genre_name(best["genre"])

    return {
        "year": year, "period_label": str(year), "films": films, "minutes": int(raw["minutes"]),
        "time_fun": _time_fun(int(raw["minutes"])), "delta_text": _delta(films, raw["prev_films"], year),
        "best": best, "discovery": discovery, "cards": cards[:6], "film_list": raw["film_list"][:2], "top": top,
        # подписи слайдов
        "kicker": tr(f"Кино-итоги · {year}", f"KinoKot recap · {year}"),
        "title_lines": (tr(f"Твой {year}", f"Your {year}"), tr("в кино", "in film")),
        "best_kicker": tr("Фильм года", "Film of the year"),
        "numbers_kicker": tr("Цифры года", "Year in numbers"),
        "discovery_label": tr("ОТКРЫТИЕ ГОДА", "DISCOVERY OF THE YEAR"),
        "top_kicker": tr("Топ года", "Top of the year"),
        "footer": tr("КиноКот · кинокот.рф", "KinoKot · кинокот.рф"),
    }


async def render_year(r: dict, http) -> list[bytes]:
    """Слайды 1080×1920 (JPEG). Мало фильмов — один слайд; иначе обложка, фильм года, топ (от 4), цифры."""
    if r["films"] <= 2 or not r["best"]:
        return [await asyncio.to_thread(render.short, r)]
    poster = await _poster(http, r["best"].get("poster_path"))
    with_top = len(r["top"]) >= 4
    total = 4 if with_top else 3
    slides = [await asyncio.to_thread(render.cover, r, f"1/{total}"),
              await asyncio.to_thread(render.film_of_month, r, poster, f"2/{total}")]
    if with_top:
        posters = await asyncio.gather(*(_poster(http, f.get("poster_path")) for f in r["top"][:5]))
        slides.append(await asyncio.to_thread(render.top_films, r, list(posters), f"3/{total}"))
    slides.append(await asyncio.to_thread(render.numbers, r, f"{total}/{total}"))
    return slides
