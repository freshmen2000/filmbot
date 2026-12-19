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

from .lang import is_en, tr
from .tmdb import TMDB, TMDBError

log = logging.getLogger(__name__)

POOL_KEY = "trivia:pool:v2"  # v2: язык оригинала (для вариантов ответа к отечественному кино); + ":en" для английского
POOL_TTL = 86400
FRAME_BASE = "https://image.tmdb.org/t/p/w780"
OPTIONS = 4

# Тип вопроса → вес (как часто встречается)
WEIGHTS = {"frame": 3, "overview": 2, "actor": 2, "director": 1, "year": 1, "tagline": 1, "rating": 1, "who": 1,
           "emoji": 1}  # emoji — только если передана LLM
PORTRAIT_BASE = "https://image.tmdb.org/t/p/h632"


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
        "lang": m.get("original_language") or "",
    }


# Кино России и СНГ: к нему варианты ответа (режиссёры, актёры, названия) берём из такого же кино.
CIS_LANGS = {"ru", "uk", "be", "kk", "ky", "uz", "tg", "hy", "ka", "az"}
ANIMATION = 16


def is_cis(f: dict) -> bool:
    return f.get("lang") in CIS_LANGS


def is_animation(f: dict) -> bool:
    return ANIMATION in (f.get("genres") or [])


def kind_word(f: dict, case: str = "nom") -> str:
    """«фильм» / «мультфильм» в нужном падеже: nom — фильм, gen — фильма, prep — фильме."""
    if is_en():
        return "animated film" if is_animation(f) else "film"
    base = "мультфильм" if is_animation(f) else "фильм"
    return base + {"nom": "", "gen": "а", "prep": "е"}[case]


async def film_pool(tmdb: TMDB, redis: Redis) -> list[dict]:
    """~350 самых известных фильмов: мировые хиты по числу оценок + отечественное кино. Кэш на сутки."""
    key = POOL_KEY + (":en" if is_en() else "")
    cached = await redis.get(key)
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
        await redis.set(key, json.dumps(pool, ensure_ascii=False), ex=POOL_TTL)
    return pool


# --- вспомогательное ------------------------------------------------------------------


def _label(f: dict, with_year: bool = False) -> str:
    text = f["title"] + (f" ({f['year']})" if with_year and f.get("year") else "")
    return text if len(text) <= 100 else text[:99] + "…"


def similar(film: dict, pool: list[dict], k: int = OPTIONS - 1) -> list[dict]:
    """Правдоподобные неправильные варианты: общий жанр и разница в годах не больше 15 лет."""
    others = [f for f in pool if f["id"] != film["id"] and f["title"].lower() != film["title"].lower()]
    if is_cis(film):
        # Отечественному фильму — варианты из отечественного кино, иначе ответ угадывается по фамилиям.
        cis = [f for f in others if is_cis(f)]
        if len(cis) >= k:
            others = cis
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


_STOP = {"фильм", "часть", "глава", "история", "новый", "новая", "the", "and", "part", "chapter", "movie"}
_WORD = re.compile(r"[0-9A-Za-zА-Яа-яЁё]+")


def _stems(*texts: str) -> set[str]:
    """Начала значимых слов (5 букв): «Человек-паук» → {«челов», «паук»} — ловят «Человека-паука»."""
    out = set()
    for t in texts:
        for w in _WORD.findall((t or "").lower().replace("ё", "е")):
            if len(w) >= 4 and w not in _STOP:
                out.add(w[:5])
    return out


def _mask(text: str, *titles: str, names: tuple[str, ...] = ()) -> str:
    """Прячем название целиком и любые слова, начинающиеся как слова названия или имена героев."""
    for title in sorted({t for t in titles if t and len(t) >= 3}, key=len, reverse=True):
        text = re.sub(re.escape(title), "«…»", text, flags=re.I)
    stems = _stems(*titles, *names)
    if not stems:
        return text

    def hide(m: re.Match) -> str:
        w = m.group(0).lower().replace("ё", "е")
        return "…" if len(w) >= 4 and any(w.startswith(st) for st in stems) else m.group(0)

    return _WORD.sub(hide, text)


def _leaks(text: str, *titles: str) -> bool:
    words = [w.lower().replace("ё", "е") for w in _WORD.findall(text)]
    return any(w.startswith(st) for st in _stems(*titles) for w in words if len(w) >= 4)


def _characters(d: dict, n: int = 5) -> tuple[str, ...]:
    """Имена главных героев («Питер Паркер / Человек-паук») — тоже подсказка, их прячем в описании."""
    return tuple(c.get("character") or "" for c in d.get("credits", {}).get("cast", [])[:n])


def _cut(text: str, limit: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1].rsplit(" ", 1)[0] + "…"


def _explain(film: dict, d: dict | None = None) -> str:
    director = None
    if d:
        director = next((c["name"] for c in d.get("credits", {}).get("crew", []) if c.get("job") == "Director"), None)
    text = f"«{film['title']}» ({film['year']})" + (tr(f", реж. {director}", f", dir. {director}") if director else "")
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
    return Question("frame", tr("Из какого фильма этот кадр?", "Which film is this frame from?"),
                    options, correct, _explain(film), film["id"],
                    FRAME_BASE + random.choice(paths))


async def q_overview(film: dict, pool: list[dict], tmdb: TMDB) -> Question | None:
    d = await tmdb.movie(film["id"])
    overview = d.get("overview") or ""
    if len(overview) < 80:
        return None
    text = _cut(_mask(overview, film["title"], film["original_title"], names=_characters(d)), 230)
    options, correct = _title_options(film, pool)
    return Question("overview", tr(f"Угадай фильм по описанию: {text}", f"Guess the film from the plot: {text}"),
                    options, correct, _explain(film, d), film["id"])


async def q_tagline(film: dict, pool: list[dict], tmdb: TMDB) -> Question | None:
    d = await tmdb.movie(film["id"])
    tagline = (d.get("tagline") or "").strip()
    if len(tagline) < 8 or _leaks(tagline, film["title"], film["original_title"]):
        return None
    options, correct = _title_options(film, pool)
    return Question("tagline", tr(f"У какого фильма слоган «{_cut(tagline, 200)}»?",
                                       f"Which film has the tagline “{_cut(tagline, 200)}”?"), options, correct,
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
    return Question("year", tr(f"В каком году вышел {kind_word(film)} «{film['title']}»?",
                               f"What year was the {kind_word(film)} “{film['title']}” released?"), options, correct,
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
    return Question("director", tr(f"Кто режиссёр {kind_word(film, 'gen')} «{film['title']}» ({film['year']})?",
                                   f"Who directed the {kind_word(film)} “{film['title']}” ({film['year']})?"),
                    options, correct,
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
    if is_animation(film):
        # В мультфильмах актёры не снимаются, а озвучивают героев.
        text = tr(f"Кто из этих актёров озвучивал героя мультфильма «{film['title']}»?",
                  f"Which of these actors voiced a character in “{film['title']}”?")
        explain = _explain(film, d) + tr(". Роли озвучивали: ", ". Voice cast: ") + ", ".join(cast)
    else:
        text = tr(f"Кто из этих актёров снимался в фильме «{film['title']}»?",
                  f"Which of these actors starred in “{film['title']}”?")
        explain = _explain(film, d) + tr(". В главных ролях: ", ". Starring: ") + ", ".join(cast)
    return Question("actor", text, options, correct, _cut(explain, 200), film["id"])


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
    return Question("rating", tr("У какого фильма рейтинг TMDB выше?", "Which film has the higher TMDB rating?"),
                    labels, labels.index(_label(best, True)),
                    explain, best["id"])


async def q_who(film: dict, pool: list[dict], tmdb: TMDB) -> Question | None:
    """«Кто это?» — официальный портрет актёра из TMDB и 4 имени (того же пола)."""
    if is_animation(film):
        return None  # у мультфильма в титрах — актёры озвучки, их лица в кадре не появляются
    d = await tmdb.movie(film["id"])
    cast = [c for c in d.get("credits", {}).get("cast", [])[:4] if c.get("profile_path") and c.get("name")]
    if not cast:
        return None
    star = random.choice(cast)
    everyone = {c["name"] for c in d.get("credits", {}).get("cast", [])}
    wrong: list[str] = []
    for od in await _details(similar(film, pool, 8), tmdb):
        for c in od.get("credits", {}).get("cast", [])[:5]:
            if (c.get("name") and c["name"] not in everyone and c["name"] not in wrong
                    and c.get("gender") == star.get("gender")):
                wrong.append(c["name"])
                break
    if len(wrong) < 3:
        return None
    options, correct = _shuffle(star["name"], wrong[:3])
    return Question("who", tr("Кто это?", "Who is this?"), options, correct,
                    _cut(f"{star['name']} — «{film['title']}» ({film['year']})", 200), film["id"],
                    PORTRAIT_BASE + star["profile_path"])


EMOJI_SCHEMA = {"type": "object", "properties": {"emoji": {"type": "string"}}, "required": ["emoji"]}
_LETTERS = re.compile(r"[0-9A-Za-zА-Яа-яЁё]")


async def q_emoji(film: dict, pool: list[dict], tmdb: TMDB, llm, redis: Redis) -> Question | None:
    """«Фильм в эмодзи»: загадку придумывает LLM по описанию из TMDB, ответ и варианты — из TMDB."""
    key = f"trivia:emoji:v1:{film['id']}"
    emoji = await redis.get(key)
    if not emoji:
        d = await tmdb.movie(film["id"])
        overview = (d.get("overview") or "")[:700]
        if len(overview) < 60:
            return None
        messages = [
            {"role": "system", "content": "Ты придумываешь загадки для кино-викторины. Перескажи сюжет фильма "
                                          "4–6 эмодзи так, чтобы знающий человек узнал фильм. Только эмодзи: без "
                                          "букв, цифр и флагов. Не изображай название буквально. Верни JSON."},
            {"role": "user", "content": f"Фильм: {film['title']} ({film['year']}). Сюжет: {overview}"},
        ]
        try:
            raw = (await llm.chat_json(messages, EMOJI_SCHEMA)).get("emoji", "")
        except Exception as exc:  # noqa: BLE001 — LLM недоступна: раунд заменится другим вопросом
            log.warning("эмодзи для %s: %s", film["id"], exc)
            return None
        emoji = "".join(raw.split())
        if _LETTERS.search(emoji) or not 3 <= len(emoji) <= 30:
            return None
        await redis.set(key, emoji, ex=30 * 86400)
    options, correct = _title_options(film, pool)
    return Question("emoji", tr(f"Угадай фильм по эмодзи: {emoji}", f"Guess the film from emoji: {emoji}"),
                    options, correct, _explain(film), film["id"])


TEAM_NAMES_SCHEMA = {"type": "object", "properties": {"names": {"type": "array", "items": {"type": "string"}}},
                     "required": ["names"]}
FALLBACK_NAMES = ["Крёстные котики", "Терминаторы на пенсии", "Попкорн-мафия", "Форсаж на самокатах",
                  "Властелины пульта", "Джедаи с дивана", "Бригада 2.0", "Титаник уже тонет", "Матрица с котом",
                  "Неуловимые зрители", "Охотники за трейлерами", "Звёздные бармаглоты"]


async def team_name_ideas(llm, count: int = 3) -> list[str]:
    """Смешные названия команд от LLM; если её нет — из запасного списка."""
    if llm:
        try:
            raw = await llm.chat_json([
                {"role": "system", "content": "Придумай смешные короткие названия команд для кино-викторины "
                                              "на русском: с отсылками к известным фильмам, до 25 символов, "
                                              "без грубостей. Верни JSON."},
                {"role": "user", "content": f"Нужно {count + 2} названий."},
            ], TEAM_NAMES_SCHEMA)
            names = [n.strip()[:25] for n in raw.get("names", []) if isinstance(n, str) and 3 <= len(n.strip()) <= 30]
            if len(names) >= count:
                return random.sample(names, count)
        except Exception as exc:  # noqa: BLE001
            log.warning("названия команд: %s", exc)
    return random.sample(FALLBACK_NAMES, count)


def frame_stages(data: bytes) -> list[bytes]:
    """«Кадр по частям»: крупная мозаика → помельче → чёткий кадр (JPEG)."""
    import io

    from PIL import Image

    img = Image.open(io.BytesIO(data)).convert("RGB")
    img.thumbnail((780, 780))
    stages = []
    for blocks in (14, 40, 0):
        if blocks:
            small = img.resize((blocks, max(1, round(blocks * img.height / img.width))), Image.BILINEAR)
            stage = small.resize(img.size, Image.NEAREST)
        else:
            stage = img
        buf = io.BytesIO()
        stage.save(buf, "JPEG", quality=85)
        stages.append(buf.getvalue())
    return stages


BUILDERS = {"frame": q_frame, "who": q_who, "overview": q_overview, "tagline": q_tagline, "year": q_year,
            "director": q_director, "actor": q_actor, "rating": q_rating}


async def make_question(tmdb: TMDB, redis: Redis, used: set[int] | None = None,
                        kinds: list[str] | None = None, llm=None) -> Question | None:
    """Один случайный вопрос о фильме, которого ещё не было в этой игре. emoji — только с llm."""
    used = used if used is not None else set()
    pool = await film_pool(tmdb, redis)
    kinds = [k for k in (kinds or list(WEIGHTS)) if k != "emoji" or llm] or ["frame"]
    weights = [WEIGHTS[k] for k in kinds]
    for _ in range(8):
        film = random.choice([f for f in pool if f["id"] not in used] or pool)
        kind = random.choices(kinds, weights)[0]
        try:
            if kind == "emoji":
                q = await q_emoji(film, pool, tmdb, llm, redis)
            else:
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
