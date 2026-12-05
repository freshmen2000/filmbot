"""Запросы обычными словами: текст → фильтры → подборка из TMDB.

LLM (Ollama) только переводит запрос в фильтры по JSON-схеме. Сами фильмы, годы, рейтинги
и факты всегда берутся из TMDB — модель их не придумывает. Если Ollama недоступна,
работает разбор по ключевым словам (parse_rules).
"""
import copy
import hashlib
import json
import logging
import re
from collections import Counter
from datetime import date
from html import escape

from redis.asyncio import Redis

from .llm import LLM, LLMError
from .tmdb import TMDB
from .ui import COUNTRIES, GENRES, compact, fmt_runtime

log = logging.getLogger(__name__)

CACHE_TTL = 7 * 86400
CACHE_VERSION = "v4"  # менять при правке промпта или схемы

GENRE_KEYS = {
    "action": 28, "adventure": 12, "animation": 16, "comedy": 35, "crime": 80,
    "documentary": 99, "drama": 18, "family": 10751, "fantasy": 14, "history": 36,
    "horror": 27, "music": 10402, "mystery": 9648, "romance": 10749, "scifi": 878,
    "thriller": 53, "war": 10752, "western": 37,
}

_STR_OR_NULL = {"type": ["string", "null"]}
_INT_OR_NULL = {"type": ["integer", "null"]}
_STR_LIST = {"type": "array", "items": {"type": "string"}}
_GENRE_LIST = {"type": "array", "items": {"type": "string", "enum": list(GENRE_KEYS)}}

SCHEMA = {
    "type": "object",
    "properties": {
        "intent": {"type": "string", "enum": ["title", "person", "describe"]},
        "title": _STR_OR_NULL,
        "year": _INT_OR_NULL,
        "person": _STR_OR_NULL,
        "person_view": {"type": "string", "enum": ["info", "best", "new", "films"]},
        "similar_to": _STR_LIST,
        "genres": _GENRE_LIST,
        "exclude_genres": _GENRE_LIST,
        "keywords": _STR_LIST,
        "people": _STR_LIST,
        "year_from": _INT_OR_NULL,
        "year_to": _INT_OR_NULL,
        "runtime_min": _INT_OR_NULL,
        "runtime_max": _INT_OR_NULL,
        "countries": _STR_LIST,
        "min_rating": {"type": ["number", "null"]},
        "sort": {"type": "string", "enum": ["popular", "rating", "new"]},
    },
    "required": [
        "intent", "title", "year", "person", "person_view", "similar_to", "genres", "exclude_genres", "keywords",
        "people", "year_from", "year_to", "runtime_min", "runtime_max", "countries", "min_rating", "sort",
    ],
}

SYSTEM_PROMPT = """Ты разбираешь сообщения пользователей бота, который подбирает фильмы. Верни только JSON по схеме.
Сегодня {today}.

intent:
- "title" — назван конкретный фильм (возможно с опечаткой или годом). Заполни title и year.
  В title — только само название, без слов «фильм», «найди», «покажи».
- "person" — назван актёр или режиссёр без других условий: человек хочет узнать о нём или список его фильмов.
  Заполни person (полное имя в именительном падеже) и person_view:
  "info" — кто это; "best" — лучшие, топ фильмов; "new" — новые, что выходит; "films" — фильмография, все фильмы.
  Если кроме человека есть жанр, тема, годы и т. п. («комедии с Нагиевым»), это describe с people.
- "describe" — человек описывает, что хочет посмотреть. Заполни фильтры.

Фильтры для describe:
- similar_to — фильмы, на которые должно быть похоже («как Интерстеллар», «в духе Шерлока»).
  Пиши общеизвестное название, лучше оригинальное.
- genres — только явно запрошенные жанры. exclude_genres — чего не надо («без ужасов», «только не мелодрамы»).
  Мелодрама, романтика, «про любовь» = romance; драма = drama — это разные жанры.
- keywords — 0–4 коротких английских тега темы или сюжета, как ключевые слова TMDB:
  "time travel", "heist", "space", "survival", "revenge", "zombie", "serial killer",
  "based on true story", "road trip", "dystopia". Не дублируй жанры.
- people — актёры или режиссёры, которые должны участвовать.
- year_from / year_to: «новинки», «свежее» = последние 2 года; «90-х» = 1990–1999;
  «после 2010» = 2010 и null; «классика», «старое» = null и 1990.
- runtime_max в минутах: «короткий», «не длинный» = 110; «до двух часов» = 120; «на полтора часа» = 100.
- countries — коды ISO 3166-1: корейский = KR, японский = JP, французский = FR, советский = SU, российский = RU.
- min_rating: «хороший», «с высоким рейтингом» = 7; иначе null.
- sort: "rating" — просят лучшее или шедевры; "new" — просят новинки; иначе "popular".
Чего нет в сообщении — null или пустой список. Ничего не выдумывай."""

_DEFAULTS = {
    "intent": "describe", "title": None, "year": None, "person": None, "person_view": "info",
    "similar_to": [], "genres": [],
    "exclude_genres": [], "keywords": [], "people": [], "year_from": None, "year_to": None,
    "runtime_min": None, "runtime_max": None, "countries": [], "min_rating": None, "sort": "popular",
}

_EXAMPLES = [
    ("что-нибудь как Интерстеллар, но покороче и без ужасов, после 2010",
     {"similar_to": ["Interstellar"], "exclude_genres": ["horror"], "year_from": 2010, "runtime_max": 110}),
    ("матрица 1999", {"intent": "title", "title": "Матрица", "year": 1999}),
    ("корейский триллер про месть с высоким рейтингом",
     {"genres": ["thriller"], "keywords": ["revenge"], "countries": ["KR"], "min_rating": 7, "sort": "rating"}),
    ("ди каприо", {"intent": "person", "person": "Леонардо ДиКаприо"}),
    ("покажи топ фильмов с Хоакином Фениксом", {"intent": "person", "person": "Хоакин Феникс", "person_view": "best"}),
    ("комедии с Джимом Керри", {"genres": ["comedy"], "people": ["Джим Керри"]}),
    ("лёгкая комедия на вечер с девушкой, новинки",
     {"genres": ["comedy", "romance"], "year_from": "{y2}", "sort": "new"}),
]


def empty_query() -> dict:
    return copy.deepcopy(_DEFAULTS) | {"source": "rules"}


def build_messages(text: str, today: date | None = None) -> list[dict]:
    today = today or date.today()
    msgs = [{"role": "system", "content": SYSTEM_PROMPT.format(today=today.isoformat())}]
    for user, answer in _EXAMPLES:
        full = copy.deepcopy(_DEFAULTS) | answer
        if full["year_from"] == "{y2}":
            full["year_from"] = today.year - 2
        msgs.append({"role": "user", "content": user})
        msgs.append({"role": "assistant", "content": json.dumps(full, ensure_ascii=False)})
    msgs.append({"role": "user", "content": text})
    return msgs


# --- проверка ответа модели -----------------------------------------------------


def _int(value, lo: int, hi: int) -> int | None:
    try:
        value = int(value)
    except (TypeError, ValueError):
        return None
    return value if lo <= value <= hi else None


def _str(value, limit: int = 100) -> str | None:
    if not isinstance(value, str):
        return None
    value = value.strip()[:limit]
    return value or None


def _strs(value, count: int, limit: int = 60) -> list[str]:
    if not isinstance(value, list):
        return []
    out = []
    for item in value:
        s = _str(item, limit)
        if s and s.lower() not in (o.lower() for o in out):
            out.append(s)
    return out[:count]


def normalize(raw: dict, today: date | None = None) -> dict:
    """Приводит ответ модели к безопасному виду: типы, диапазоны, известные жанры и страны."""
    year_max = (today or date.today()).year + 1
    q = empty_query()
    q["intent"] = raw.get("intent") if raw.get("intent") in ("title", "person", "describe") else "describe"
    q["title"] = _str(raw.get("title"))
    q["year"] = _int(raw.get("year"), 1888, year_max)
    q["person"] = _str(raw.get("person"))
    view = raw.get("person_view")
    q["person_view"] = view if view in ("info", "best", "new", "films") else "info"
    q["similar_to"] = _strs(raw.get("similar_to"), 2, 100)
    q["genres"] = [g for g in _strs(raw.get("genres"), 3) if g in GENRE_KEYS]
    q["exclude_genres"] = [g for g in _strs(raw.get("exclude_genres"), 5)
                           if g in GENRE_KEYS and g not in q["genres"]]
    q["keywords"] = _strs(raw.get("keywords"), 4, 40)
    q["people"] = _strs(raw.get("people"), 2)
    q["year_from"] = _int(raw.get("year_from"), 1888, year_max)
    q["year_to"] = _int(raw.get("year_to"), 1888, year_max)
    if q["year_from"] and q["year_to"] and q["year_from"] > q["year_to"]:
        q["year_from"], q["year_to"] = q["year_to"], q["year_from"]
    q["runtime_min"] = _int(raw.get("runtime_min"), 30, 400)
    q["runtime_max"] = _int(raw.get("runtime_max"), 30, 400)
    q["countries"] = [c.upper() for c in _strs(raw.get("countries"), 3, 2) if re.fullmatch(r"[A-Za-z]{2}", c)]
    rating = raw.get("min_rating")
    q["min_rating"] = float(rating) if isinstance(rating, (int, float)) and 0 < rating <= 9.5 else None
    q["sort"] = raw.get("sort") if raw.get("sort") in ("popular", "rating", "new") else "popular"
    # Модель сказала «title», но названия нет — считаем описанием.
    if q["intent"] == "title" and not q["title"]:
        q["intent"] = "describe"
    if q["intent"] == "person" and not q["person"]:
        q["intent"] = "describe"
    return q


_TITLE_PREFIX = re.compile(r"^(?:найди\s+|покажи\s+|ищу\s+)?(?:фильм|кино|мультфильм|мультик|сериал)\s+", re.I)


def clean_title(title: str | None) -> str | None:
    """«Фильм увидеть всё» → «увидеть всё»: служебные слова в начале мешают поиску TMDB."""
    if not title:
        return title
    return _TITLE_PREFIX.sub("", title).strip(" «»\"'") or title


def norm_title(text: str) -> str:
    """Для сравнения названий: без регистра, ё = е, без знаков препинания."""
    text = text.lower().replace("ё", "е")
    return " ".join(re.sub(r"[^\w ]+", " ", text).split())


# --- разбор по ключевым словам (без LLM) -------------------------------------------

_GENRE_STEMS = [
    (r"комеди|смешн|поржать", "comedy"), (r"боевик|экшн|экшен", "action"), (r"ужас|хоррор|страшн", "horror"),
    (r"триллер", "thriller"), (r"(?<!мело)драм", "drama"), (r"фантастик|sci-?fi|научн\w* фантаст", "scifi"),
    (r"фэнтез|фентез", "fantasy"), (r"мульт|анимац|аниме", "animation"), (r"детектив", "mystery"),
    (r"мелодрам|романтич|про любовь", "romance"), (r"приключ", "adventure"), (r"военн|про войну", "war"),
    (r"криминал|гангстер|мафи", "crime"), (r"документ", "documentary"), (r"семейн|для детей", "family"),
    (r"историческ", "history"), (r"вестерн", "western"), (r"мюзикл|музыкальн", "music"),
]
_COUNTRY_STEMS = [
    (r"корейск", "KR"), (r"японск", "JP"), (r"французск", "FR"), (r"советск", "SU"), (r"российск|русск", "RU"),
    (r"итальянск", "IT"), (r"испанск", "ES"), (r"британск|английск", "GB"), (r"американск|голливуд", "US"),
    (r"индийск|болливуд", "IN"), (r"китайск", "CN"), (r"немецк", "DE"),
]
_HOURS = {"полутора": 100, "двух": 120, "трёх": 180, "трех": 180}
_SIMILAR = re.compile(r"(?:похож\w*\s+на|в\s+духе|типа|вроде|как)\s+[«\"“]?([^«»\"“”,.!?;:]+)", re.I)
_DESCRIPTIVE = re.compile(
    r"\b(как|типа|вроде|похож\w*|в духе|про|без|посоветуй|подскажи|порекомендуй|хочу|хочется|что[- ]нибудь|"
    r"что[- ]то|посмотреть|фильм\w*|кино|киношк\w*|после|лет|годов|год\w*|минут|час\w*|новинк\w*|новое|свеж\w*|"
    r"классик\w*|весел\w*|грустн\w*|добр\w*|л[её]гк\w*|на вечер)\b", re.I)


def parse_rules(text: str, today: date | None = None) -> dict:
    today = today or date.today()
    low = text.lower().replace("ё", "е")
    q = empty_query()

    def stems_to_genres(fragment: str) -> list[str]:
        return [g for pat, g in _GENRE_STEMS if re.search(pat, fragment)]

    excluded: list[str] = []
    for m in re.finditer(r"(?:без|только не|не надо|не хочу)\s+([а-яa-z\- ]{3,30})", low):
        excluded += stems_to_genres(m.group(1)[:20])
    rest = re.sub(r"(?:без|только не|не надо|не хочу)\s+[а-яa-z\- ]{3,20}", " ", low)
    q["genres"] = [g for g in stems_to_genres(rest) if g not in excluded][:3]
    q["exclude_genres"] = list(dict.fromkeys(excluded))
    q["countries"] = [c for pat, c in _COUNTRY_STEMS if re.search(pat, low)][:3]

    if m := re.search(r"после\s+(\d{4})", low):
        q["year_from"] = _int(m.group(1), 1888, today.year + 1)
    if m := re.search(r"(?:до|раньше)\s+(\d{4})", low):
        q["year_to"] = _int(m.group(1), 1888, today.year + 1)
    if m := re.search(r"\b(\d{4})-?х\b", low):
        start = _int(m.group(1), 1900, today.year)
        if start:
            q["year_from"], q["year_to"] = start, start + 9
    elif m := re.search(r"\b([2-9]0)-?х\b", low):
        start = 1900 + int(m.group(1))
        q["year_from"], q["year_to"] = start, start + 9
    if re.search(r"новинк|новое|свеж|последн\w* (?:год|лет)", low):
        q["year_from"], q["sort"] = today.year - 2, "new"
    if re.search(r"классик|старое|старые|старый", low):
        q["year_to"] = q["year_to"] or 1990

    if m := re.search(r"до\s+(\d{2,3})\s*мин", low):
        q["runtime_max"] = _int(m.group(1), 30, 400)
    elif m := re.search(r"до\s+(полутора|двух|трех|трёх)\s+час", low):
        q["runtime_max"] = _HOURS[m.group(1)]
    elif re.search(r"коротк|недолг|не длинн|покороче", low):
        q["runtime_max"] = 110

    if re.search(r"лучш|шедевр|высок\w* рейтинг|с хорошим рейтингом", low):
        q["min_rating"], q["sort"] = 7.0, ("new" if q["sort"] == "new" else "rating")

    m = _SIMILAR.search(text)
    if m and m.start() == 0 and m.group(0).lower().startswith("как"):
        m = None  # «Как приручить дракона» — это название, а не «похоже на»
    if m:
        title = re.split(r"\s+(?:но|только|и|без|после|до)\s+", m.group(1).strip(), maxsplit=1)[0].strip()
        if 2 <= len(title) <= 60 and not re.fullmatch(r"(?:раз|всегда|обычно|можно|нибудь)", title, re.I):
            q["similar_to"] = [title]

    if not has_filters(q) and not _DESCRIPTIVE.search(text):
        q["intent"], q["title"] = "title", text.strip()[:100]
    return q


_VIEW_HINTS = [
    (r"фильмограф|все фильмы|всех фильм|где снимал|снимался|снималась|в каких фильмах", "films"),
    (r"\bтоп\b|лучш|самые известн|популярн", "best"),
    (r"новинк|новые|новых|скоро|выход|последн\w* фильм", "new"),
]


def person_view(q: dict, text: str) -> str:
    """Что показать о человеке. Если модель сказала «info», а в тексте явно просят фильмы — поправляем."""
    if q.get("person_view") not in (None, "info"):
        return q["person_view"]
    low = text.lower().replace("ё", "е")
    return next((view for pat, view in _VIEW_HINTS if re.search(pat, low)), "info")


def has_filters(q: dict) -> bool:
    keys = ("similar_to", "genres", "exclude_genres", "keywords", "people", "countries",
            "year_from", "year_to", "runtime_min", "runtime_max", "min_rating")
    return any(q[k] for k in keys)


def is_descriptive(text: str) -> bool:
    """Похоже ли сообщение на описание, а не на название (дешёвая проверка до LLM)."""
    if len(text.split()) >= 6:
        return True
    return parse_rules(text)["intent"] == "describe"


# --- разбор с кэшем ---------------------------------------------------------------


class QueryParser:
    def __init__(self, llm: LLM | None, redis: Redis):
        self.llm = llm
        self.redis = redis

    @staticmethod
    def _key(text: str) -> str:
        norm = re.sub(r"\s+", " ", text.lower().replace("ё", "е")).strip()
        return f"nlq:{CACHE_VERSION}:" + hashlib.sha1(norm.encode()).hexdigest()

    async def warmup(self) -> None:
        """При старте бота: загрузить модель в видеопамять и закэшировать общий префикс промпта."""
        if not self.llm:
            return
        try:
            await self.llm.chat_json(build_messages("Матрица"), SCHEMA)
            log.info("LLM прогрета")
        except LLMError:
            log.warning("LLM не ответила при прогреве — запросы пойдут через правила, пока она не оживёт")

    async def parse(self, text: str) -> dict:
        key = self._key(text)
        cached = await self.redis.get(key)
        if cached:
            return json.loads(cached)
        q = None
        if self.llm:
            try:
                q = normalize(await self.llm.chat_json(build_messages(text), SCHEMA))
                q["source"] = "llm"
            except LLMError:
                q = None
        if q is None:
            return parse_rules(text)  # не кэшируем: в следующий раз попробуем LLM
        await self.redis.set(key, json.dumps(q, ensure_ascii=False), ex=CACHE_TTL)
        log.info("nlq: %r → %s", text, {k: v for k, v in q.items() if v not in (None, [], "popular")})
        return q


# --- фильтры → подборка TMDB ---------------------------------------------------------


def _year(m: dict) -> int | None:
    y = (m.get("release_date") or "")[:4]
    return int(y) if y.isdigit() else None


def _genre_param(ids: list[int]) -> str:
    # Два жанра — «и то и другое» (комедийный боевик), больше — «любой из».
    return ",".join(map(str, ids)) if len(ids) <= 2 else "|".join(map(str, ids))


def base_params(q: dict, today: date | None = None) -> dict:
    today = today or date.today()
    p: dict = {"include_adult": "false", "vote_count.gte": 150, "vote_average.gte": q["min_rating"] or 5.5}
    if q["sort"] == "rating":
        p["sort_by"] = "vote_average.desc"
        p["vote_count.gte"] = 800
    elif q["sort"] == "new":
        p["sort_by"] = "primary_release_date.desc"
        p["vote_count.gte"] = 30
        p["primary_release_date.lte"] = today.isoformat()
    else:
        p["sort_by"] = "popularity.desc"
    if q["genres"]:
        p["with_genres"] = _genre_param([GENRE_KEYS[g] for g in q["genres"]])
    if q["exclude_genres"]:
        p["without_genres"] = ",".join(str(GENRE_KEYS[g]) for g in q["exclude_genres"])
    if q["year_from"]:
        p["primary_release_date.gte"] = f"{q['year_from']}-01-01"
    if q["year_to"]:
        p["primary_release_date.lte"] = min(f"{q['year_to']}-12-31", p.get("primary_release_date.lte", "9999"))
    p["with_runtime.gte"] = q["runtime_min"] or 60
    if q["runtime_max"]:
        p["with_runtime.lte"] = q["runtime_max"]
    if q["countries"]:
        p["with_origin_country"] = "|".join(q["countries"])
    return p


def _passes(m: dict, q: dict) -> bool:
    gids = set(m.get("genre_ids", []))
    if q["genres"] and not gids & {GENRE_KEYS[g] for g in q["genres"]}:
        return False
    if gids & {GENRE_KEYS[g] for g in q["exclude_genres"]}:
        return False
    y = _year(m)
    if (q["year_from"] and (not y or y < q["year_from"])) or (q["year_to"] and (not y or y > q["year_to"])):
        return False
    if (m.get("vote_count") or 0) < 50 or (m.get("vote_average") or 0) < (q["min_rating"] or 5.5):
        return False
    return bool(m.get("poster_path"))


_RELAX_STEPS = [
    lambda p: p.pop("with_keywords", None),
    lambda p: p.update({"vote_count.gte": 30}) if p.get("vote_count.gte", 0) > 30 else None,
    lambda p: (p.update({"with_genres": p["with_genres"].replace(",", "|")})
               if "," in p.get("with_genres", "") else None),
    lambda p: p.pop("vote_average.gte", None),
]


async def _discover_relaxed(tmdb: TMDB, params: dict) -> tuple[dict, int, bool]:
    """Ищет; если пусто — по шагам ослабляет условия. → (params, total_pages, ослабляли ли)."""
    p = copy.deepcopy(params)
    relaxed = False
    for step in [None, *_RELAX_STEPS]:
        if step is not None:
            before = dict(p)
            step(p)
            if p == before:
                continue
            relaxed = True
        data = await tmdb.discover(p, 1)
        if data.get("total_results"):
            return p, data.get("total_pages") or 1, relaxed
    return p, 0, relaxed


def _first(results: list[dict], title: str) -> dict | None:
    """Лучший кандидат из поиска: точное совпадение названия, иначе самый обсуждаемый из первых трёх."""
    if not results:
        return None
    t = title.lower()
    exact = [r for r in results[:5] if t in ((r.get("title") or "").lower(), (r.get("original_title") or "").lower())]
    pool = exact or results[:3]
    return max(pool, key=lambda r: r.get("vote_count") or 0)


async def build_selection(q: dict, tmdb: TMDB) -> tuple[dict | None, str]:
    """→ (состояние карусели или None, строка «как понял запрос»)."""
    refs: list[dict] = []
    for title in q["similar_to"]:
        ref = _first((await tmdb.search(title)).get("results", []), title)
        if ref and ref["id"] not in {r["id"] for r in refs}:
            refs.append(ref)

    people: list[tuple[int, str]] = []
    for name in q["people"]:
        res = (await tmdb.search_person(name)).get("results", [])
        if res:
            people.append((res[0]["id"], res[0].get("name") or name))

    keywords: list[tuple[int, str]] = []
    for word in q["keywords"]:
        res = (await tmdb.search_keyword(word)).get("results", [])
        hit = next((r for r in res if r.get("name", "").lower() == word.lower()), res[0] if res else None)
        if hit:
            keywords.append((hit["id"], hit["name"]))

    ref_ids = [r["id"] for r in refs]
    relaxed = False
    car: dict | None = None
    # Рекомендации TMDB умеют фильтровать только по жанрам, годам и рейтингу.
    uncheckable = q["runtime_max"] or q["runtime_min"] or q["countries"] or people or keywords

    if refs and not uncheckable:
        votes: Counter = Counter()
        found: dict[int, dict] = {}
        for ref in refs:
            for page in (1, 2):
                for m in (await tmdb.recommendations(ref["id"], page)).get("results", []):
                    if m["id"] in ref_ids or not _passes(m, q):
                        continue
                    votes[m["id"]] += 1
                    found.setdefault(m["id"], m)
        if len(found) >= 3:
            order = sorted(found, key=lambda i: (-votes[i], -(found[i].get("vote_count") or 0)))
            car = {"source": "list", "pool": [compact(found[i]) for i in order], "pos": 0}

    if car is None:
        params = base_params(q)
        if refs and not q["genres"]:
            ref_genres = list(dict.fromkeys(g for r in refs for g in r.get("genre_ids", [])))[:3]
            if ref_genres:
                params["with_genres"] = "|".join(map(str, ref_genres))
        kw_ids = [k for k, _ in keywords]
        for ref in refs:
            kw_ids += [k["id"] for k in (await tmdb.keywords(ref["id"])).get("keywords", [])[:6]]
        if kw_ids:
            params["with_keywords"] = "|".join(map(str, dict.fromkeys(kw_ids)))
        if people:
            params["with_people"] = ",".join(str(i) for i, _ in people)
        params, total, relaxed = await _discover_relaxed(tmdb, params)
        if total:
            car = {"source": "nlq", "params": params, "page": 1, "total_pages": total}

    if car is not None:
        car.update({"shown": ref_ids, "items": [], "idx": 0})
    return car, summary(q, refs, people, keywords, relaxed)


def summary(q: dict, refs: list[dict], people: list, keywords: list, relaxed: bool) -> str:
    parts: list[str] = []
    if refs:
        parts.append("похоже на " + ", ".join(f"«{escape(r.get('title') or r.get('original_title') or '')}»"
                                              for r in refs))
    if q["genres"]:
        parts.append(", ".join(GENRES[GENRE_KEYS[g]] for g in q["genres"]))
    if q["exclude_genres"]:
        parts.append("без: " + ", ".join(GENRES[GENRE_KEYS[g]] for g in q["exclude_genres"]))
    if q["year_from"] and q["year_to"]:
        parts.append(f"{q['year_from']}–{q['year_to']}")
    elif q["year_from"]:
        parts.append(f"с {q['year_from']} года")
    elif q["year_to"]:
        parts.append(f"до {q['year_to']} года")
    if q["runtime_max"]:
        parts.append(f"до {fmt_runtime(q['runtime_max'])}")
    if q["countries"]:
        parts.append(", ".join(COUNTRIES.get(c, c) for c in q["countries"]))
    if people:
        parts.append("с участием " + ", ".join(escape(n) for _, n in people))
    if keywords:
        parts.append("темы: " + ", ".join(escape(n) for _, n in keywords))
    if q["min_rating"]:
        parts.append(f"рейтинг от {q['min_rating']:g}")
    if q["sort"] == "rating":
        parts.append("сначала лучшие")
    elif q["sort"] == "new":
        parts.append("сначала новые")

    text = "🧠 Понял так: " + " · ".join(parts) if parts else "🧠 Понял запрос широко — вот популярное"
    if relaxed:
        text += "\n<i>Точных совпадений мало, поэтому я немного ослабил условия.</i>"
    if q.get("source") == "rules":
        text += "\n<i>Умный разбор сейчас недоступен — понял по ключевым словам.</i>"
    return text
