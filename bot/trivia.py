"""КиноКвиз: генератор вопросов.

Все вопросы и правильные ответы строятся из данных TMDB, без LLM — поэтому ответы гарантированно верные.
Неправильные варианты подбираются «похожими» (общий жанр, близкие годы), чтобы было не слишком легко.
"""
import asyncio
import json
import logging
import random
import re
from dataclasses import asdict, dataclass
from datetime import date

from redis.asyncio import Redis

from .tmdb import TMDB, TMDBError

log = logging.getLogger(__name__)

POOL_KEY = "trivia:pool:v1"
POOL_TTL = 86400
FRAME_BASE = "https://image.tmdb.org/t/p/w780"
OPTIONS = 4

# Тип вопроса → вес (как часто встречается)
WEIGHTS = {"frame": 3, "overview": 2, "actor": 2, "director": 1, "year": 1, "tagline": 1, "rating": 1}


@dataclass
class Question:
    kind: str
    text: str            # текст вопроса без разметки (подходит и для викторины Telegram)
    options: list[str]   # 4 варианта, каждый ≤ 100 символов
    correct: int         # индекс правильного
    explain: str         # пояснение после ответа, ≤ 200 символов
    mid: int             # фильм, о котором вопрос
    image: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Question":
        return cls(**d)


# --- пул известных фильмов ---------------------------------------------------------


def _year(m: dict) -> int | None:
    y = (m.get("release_date") or "")[:4]
    return int(y) if y.isdigit() else None


def _slim(m: dict) -> dict:
    return {
        "id": m["id"],
        "title": m.get("title") or m.get("original_title") or "",
        "original_title": m.get("original_title") or "",
        "year": _year(m),
        "genres": m.get("genre_ids", []),
        "rating": round(m.get("vote_average") or 0, 1),
        "votes": m.get("vote_count") or 0,
        "backdrop": m.get("backdrop_path"),
    }


async def film_pool(tmdb: TMDB, redis: Redis) -> list[dict]:
    """~350 самых известных фильмов: мировые хиты по числу оценок + отечественное кино. Кэш на сутки."""
    cached = await redis.get(POOL_KEY)
    if cached:
        return json.loads(cached)
    films: dict[int, dict] = {}
    queries = [({"sort_by": "vote_count.desc", "vote_count.gte": 3000}, range(1, 16)),
               ({"sort_by": "vote_count.desc", "vote_count.gte": 150, "with_origin_country": "RU|SU"}, range(1, 4))]
    for params, pages in queries:
        for page in pages:
            data = await tmdb.discover({**params, "include_adult": "false"}, page)
            for m in data.get("results", []):
                if m.get("title") and _year(m) and m["id"] not in films:
                    films[m["id"]] = _slim(m)
    pool = list(films.values())
    if len(pool) >= 40:
        await redis.set(POOL_KEY, json.dumps(pool, ensure_ascii=False), ex=POOL_TTL)
    return pool


# --- вспомогательное ------------------------------------------------------------------


def _label(f: dict, with_year: bool = False) -> str:
    text = f["title"] + (f" ({f['year']})" if with_year and f.get("year") else "")
    return text if len(text) <= 100 else text[:99] + "…"


def similar(film: dict, pool: list[dict], k: int = OPTIONS - 1) -> list[dict]:
    """Правдоподобные неправильные варианты: общий жанр и разница в годах не больше 15 лет."""
    others = [f for f in pool if f["id"] != film["id"] and f["title"].lower() != film["title"].lower()]
    close = [f for f in others if set(f["genres"]) & set(film["genres"])
             and abs((f["year"] or 0) - (film["year"] or 0)) <= 15]
    picked = random.sample(close, min(k, len(close)))
    if len(picked) < k:
        rest = [f for f in others if f not in picked]
        picked += random.sample(rest, k - len(picked))
    return picked


def _shuffle(correct: str, wrong: list[str]) -> tuple[list[str], int]:
    options = [correct, *wrong]
    random.shuffle(options)
    return options, options.index(correct)


def _title_options(film: dict, pool: list[dict]) -> tuple[list[str], int]:
    wrong = similar(film, pool)
    # Одинаковые названия у разных фильмов (ремейки) — различаем годом.
    labels = [film["title"].lower(), *(w["title"].lower() for w in wrong)]
    with_year = len(set(labels)) < len(labels)
    return _shuffle(_label(film, with_year), [_label(w, with_year) for w in wrong])


def _mask(text: str, *titles: str) -> str:
    for title in sorted({t for t in titles if t and len(t) >= 3}, key=len, reverse=True):
        text = re.sub(re.escape(title), "«…»", text, flags=re.I)
    return text


def _cut(text: str, limit: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1].rsplit(" ", 1)[0] + "…"


def _explain(film: dict, d: dict | None = None) -> str:
    director = None
    if d:
        director = next((c["name"] for c in d.get("credits", {}).get("crew", []) if c.get("job") == "Director"), None)
    text = f"«{film['title']}» ({film['year']})" + (f", реж. {director}" if director else "")
    return _cut(text, 200)


def _director(d: dict) -> str | None:
    return next((c["name"] for c in d.get("credits", {}).get("crew", []) if c.get("job") == "Director"), None)


# --- типы вопросов -----------------------------------------------------------------------


async def q_frame(film: dict, pool: list[dict], tmdb: TMDB) -> Question | None:
    images = (await tmdb.images(film["id"])).get("backdrops", [])
    # Только кадры без надписей (язык не указан) — иначе на картинке может быть название фильма.
    paths = [i["file_path"] for i in images if i.get("file_path") and not i.get("iso_639_1")][:12]
    if film.get("backdrop") and film["backdrop"] not in paths:
        paths.append(film["backdrop"])
    if not paths:
        return None
    options, correct = _title_options(film, pool)
    return Question("frame", "Из какого фильма этот кадр?", options, correct, _explain(film), film["id"],
                    FRAME_BASE + random.choice(paths))


async def q_overview(film: dict, pool: list[dict], tmdb: TMDB) -> Question | None:
    d = await tmdb.movie(film["id"])
    overview = d.get("overview") or ""
    if len(overview) < 80:
        return None
    text = _cut(_mask(overview, film["title"], film["original_title"]), 230)
    options, correct = _title_options(film, pool)
    return Question("overview", f"Угадай фильм по описанию: {text}", options, correct, _explain(film, d), film["id"])


async def q_tagline(film: dict, pool: list[dict], tmdb: TMDB) -> Question | None:
    d = await tmdb.movie(film["id"])
    tagline = (d.get("tagline") or "").strip()
    if len(tagline) < 8 or film["title"].lower() in tagline.lower():
        return None
    options, correct = _title_options(film, pool)
    return Question("tagline", f"У какого фильма слоган «{_cut(tagline, 200)}»?", options, correct,
                    _explain(film, d), film["id"])


async def q_year(film: dict, pool: list[dict], tmdb: TMDB) -> Question | None:
    year = film["year"]
    if not year:
        return None
    shifts = random.sample([-6, -4, -3, -2, -1, 1, 2, 3, 4, 6], 3)
    wrong = [str(year + s) for s in shifts if year + s <= date.today().year]
    while len(wrong) < 3:
        wrong.append(str(year - 7 - len(wrong)))
    options, correct = _shuffle(str(year), wrong)
    return Question("year", f"В каком году вышел фильм «{film['title']}»?", options, correct,
                    _explain(film), film["id"])


async def _details(films: list[dict], tmdb: TMDB) -> list[dict]:
    return list(await asyncio.gather(*(tmdb.movie(f["id"]) for f in films)))


async def q_director(film: dict, pool: list[dict], tmdb: TMDB) -> Question | None:
    d = await tmdb.movie(film["id"])
    director = _director(d)
    if not director:
        return None
    wrong: list[str] = []
    for od in await _details(similar(film, pool, 6), tmdb):
        name = _director(od)
        if name and name != director and name not in wrong:
            wrong.append(name)
    if len(wrong) < 3:
        return None
    options, correct = _shuffle(director, wrong[:3])
    return Question("director", f"Кто режиссёр фильма «{film['title']}» ({film['year']})?", options, correct,
                    _explain(film, d), film["id"])


async def q_actor(film: dict, pool: list[dict], tmdb: TMDB) -> Question | None:
    d = await tmdb.movie(film["id"])
    cast = [c["name"] for c in d.get("credits", {}).get("cast", [])[:3] if c.get("name")]
    if not cast:
        return None
    everyone = {c["name"] for c in d.get("credits", {}).get("cast", [])}
    right = random.choice(cast)
    wrong: list[str] = []
    for od in await _details(similar(film, pool, 6), tmdb):
        for c in od.get("credits", {}).get("cast", [])[:3]:
            if c.get("name") and c["name"] not in everyone and c["name"] not in wrong:
                wrong.append(c["name"])
                break
    if len(wrong) < 3:
        return None
    options, correct = _shuffle(right, wrong[:3])
    return Question("actor", f"Кто из этих актёров снимался в фильме «{film['title']}»?", options, correct,
                    _explain(film, d) + f". В главных ролях: {', '.join(cast)}"[:200], film["id"])


async def q_rating(film: dict, pool: list[dict], tmdb: TMDB) -> Question | None:
    films = [film, *similar(film, pool)]
    ratings = sorted((f["rating"] for f in films), reverse=True)
    if ratings[0] - ratings[1] < 0.3:
        return None
    best = max(films, key=lambda f: f["rating"])
    labels = [_label(f, with_year=True) for f in films]
    random.shuffle(labels)
    explain = _cut(" · ".join(f"{f['title']} — {f['rating']}" for f in sorted(films, key=lambda f: -f["rating"])),
                   200)
    return Question("rating", "У какого фильма рейтинг TMDB выше?", labels, labels.index(_label(best, True)),
                    explain, best["id"])


BUILDERS = {"frame": q_frame, "overview": q_overview, "tagline": q_tagline, "year": q_year,
            "director": q_director, "actor": q_actor, "rating": q_rating}


async def make_question(tmdb: TMDB, redis: Redis, used: set[int] | None = None,
                        kinds: list[str] | None = None) -> Question | None:
    """Один случайный вопрос о фильме, которого ещё не было в этой игре."""
    used = used if used is not None else set()
    pool = await film_pool(tmdb, redis)
    kinds = kinds or list(WEIGHTS)
    weights = [WEIGHTS[k] for k in kinds]
    for _ in range(8):
        film = random.choice([f for f in pool if f["id"] not in used] or pool)
        kind = random.choices(kinds, weights)[0]
        try:
            q = await BUILDERS[kind](film, pool, tmdb)
        except TMDBError as exc:
            log.warning("КиноКвиз: %s для %s: %s", kind, film["id"], exc)
            q = None
        if q:
            used.add(film["id"])
            return q
    return None


async def make_round(tmdb: TMDB, redis: Redis, count: int, kinds: list[str] | None = None) -> list[Question]:
    used: set[int] = set()
    questions = []
    for _ in range(count):
        q = await make_question(tmdb, redis, used, kinds)
        if q:
            questions.append(q)
    return questions
