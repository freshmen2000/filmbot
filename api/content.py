"""Контент для приложения: та же логика, что у бота (TMDB, Ollama, pgvector), но в виде JSON.

Картинки TMDB отдаются через наш сервер (/v1/img/...): телефону не нужен доступ к image.tmdb.org,
а повторные запросы берутся из дискового кэша.
"""
import asyncio
import base64
import hashlib
import html
import json
import logging
import random
import re
import secrets
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Annotated, Literal

import httpx
from fastapi import APIRouter, Depends, Query
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field

from bot import carousel
from bot.auth.service import AuthError
from bot.faces import face_hints
from bot.facts import get_facts
from bot.handlers.person import credits_pool
from bot.handlers.quiz import QUESTIONS as MOOD_QUESTIONS
from bot.handlers.quiz import build_params as mood_params
from bot.handlers.search import fallback_search
from bot.lang import is_en, tr
from bot.nlq import QueryParser, build_selection, has_filters, is_descriptive, norm_title
from bot.reports.render import films_word
from bot.reports.year import build_year, render_year
from bot.tmdb import TMDB, TMDBError, snapshot
from bot.trivia import Question, make_question
from bot.ui import COUNTRIES, GENRES, compact, year_of
from bot.vision import MAYBE, SURE, Vision, VisionError, index_stats, search_frames

from .match import MatchStore, build_match_router
from .rooms import RoomStore, build_rooms_router

log = logging.getLogger("kinokot.api.content")

TMDB_IMG = "https://image.tmdb.org/t/p/"
IMG_SIZES = {"w92", "w185", "w342", "w500", "w780", "w1280", "h632"}
PAGE = 20
CURSOR_TTL = 3600
QUIZ_TTL = 3600
FACE_GATE = 0.65
MAX_FRAME_BYTES = 4 * 1024 * 1024


@dataclass
class ContentDeps:
    db: object            # bot.db.DB
    tmdb: TMDB
    redis: object
    nlq: QueryParser
    vision: Vision | None
    http: httpx.AsyncClient   # с прокси: картинки TMDB и Википедия
    repo: object              # bot.auth.repo.AccountRepo
    cache_dir: Path
    llm: object | None = None


EN_GENRES = {
    28: "Action", 12: "Adventure", 16: "Animation", 35: "Comedy", 80: "Crime", 99: "Documentary", 18: "Drama",
    10751: "Family", 14: "Fantasy", 36: "History", 27: "Horror", 10402: "Music", 9648: "Mystery",
    10749: "Romance", 878: "Sci-Fi", 10770: "TV Movie", 53: "Thriller", 10752: "War", 37: "Western",
}
RU_TO_ID = {name: gid for gid, name in GENRES.items()}

MOOD_EN = {
    "mood": ("What's your mood?", {"laugh": "😂 Have a laugh", "thrill": "😱 Get thrilled", "touch": "🥲 Be moved",
                                   "think": "🤯 Think", "adv": "🚀 Adventure", "relax": "😌 Relax"}),
    "company": ("Who are you watching with?", {"alone": "🙋 Alone", "couple": "💕 As a couple",
                                               "friends": "🍻 With friends", "family": "👨‍👩‍👧 With family and kids"}),
    "time": ("How much time do you have?", {"90": "⏱ Up to 1.5 hours", "120": "🕑 Up to 2 hours",
                                            "any": "♾ Doesn't matter"}),
    "era": ("What kind of films?", {"new": "🆕 New releases", "2000s": "📀 2000s–2010s", "classic": "🎞 Classics",
                                    "any": "🤷 Doesn't matter"}),
    "excl": ("Anything you definitely don't want? You can pick several.",
             {"27": "Horror", "16": "Animation", "18": "Heavy dramas"}),
}


def genre_names(names: list[str] | None = None, ids: list[int] | None = None) -> list[str]:
    """Жанры на языке запроса: из id TMDB или из русских названий бота."""
    if ids is None:
        ids = [RU_TO_ID[n] for n in names or [] if n in RU_TO_ID]
        if not is_en():
            return list(names or [])
    table = EN_GENRES if is_en() else GENRES
    return [table[i] for i in ids if i in table]


# --- форматирование ----------------------------------------------------------------

def img(path: str | None, size: str = "w342") -> str | None:
    """Относительный адрес картинки через наш сервер; приложение добавляет к нему адрес API."""
    return f"/v1/img/{size}{path}" if path else None


def proxied(url: str | None) -> str | None:
    if url and url.startswith(TMDB_IMG):
        return "/v1/img/" + url[len(TMDB_IMG):]
    return url


def plain(text: str) -> str | None:
    """Строка «как понял запрос» из бота — без HTML-разметки Telegram. Она только по-русски: на en не показываем."""
    if is_en():
        return None
    return html.unescape(re.sub(r"<[^>]+>", "", text)).strip()


def item(m: dict) -> dict:
    """Фильм в списке (из compact бота)."""
    raw = "genre_ids" in m or "genres" in m and m["genres"] and isinstance(m["genres"][0], dict)
    c = m if "poster" in m and not raw else compact(m)
    if "genre_ids" in m:
        genres = genre_names(ids=m["genre_ids"])[:2]
    elif raw:
        genres = [g["name"] for g in m["genres"]][:2]
    else:
        genres = genre_names(c.get("genres", []))
    return {"id": c["id"], "title": c["title"], "year": c.get("year") or None, "rating": c.get("rating"),
            "genres": genres, "overview": c.get("overview", ""), "poster": img(c.get("poster"))}


def person_item(p: dict) -> dict:
    return {"id": p["id"], "name": p.get("name"), "photo": img(p.get("profile_path"), "w185"),
            "known_for": [x.get("title") or x.get("name") for x in p.get("known_for", [])[:3] if x]}


def role(character: str | None) -> str | None:
    """Роль из TMDB: «Miles Morales (voice)» → «Miles Morales (озвучка)»."""
    if not character:
        return None
    return (character.replace("(voice)", "(озвучка)").replace("(uncredited)", "").strip() or None)


def trailer(d: dict) -> dict | None:
    videos = [v for v in d.get("videos", {}).get("results", []) if v.get("site") == "YouTube"]
    videos.sort(key=lambda v: (v.get("type") != "Trailer", v.get("iso_639_1") != "ru"))
    if not videos:
        return None
    key = videos[0]["key"]
    return {"key": key, "url": f"https://www.youtube.com/watch?v={key}", "name": videos[0].get("name")}


def _stems(text: str) -> list[str]:
    """Начала слов для нечёткого сравнения: «двумя» и «двух» → «дву», «соснами» и «сосен» → «сос»."""
    return [w[:3] for w in norm_title(text).split() if len(w) >= 3]


async def fuzzy_movies(tmdb: TMDB, query: str, limit: int = PAGE) -> list[dict]:
    """Когда TMDB не нашёл фразу целиком (другая форма слова, опечатка в окончании): ищем по самым длинным
    словам и оставляем фильмы, в названии которых есть почти все основы слов запроса."""
    stems = _stems(query)
    if not stems:
        return []
    words = [w for w in sorted(set(norm_title(query).split()), key=len, reverse=True) if len(w) >= 4][:3]
    found: dict[int, dict] = {}
    for word in words:
        for m in (await tmdb.search(word)).get("results", []):
            found.setdefault(m["id"], m)
    need = max(1, len(stems) - 1)
    scored = []
    for m in found.values():
        title_words = norm_title(f"{m.get('title') or ''} {m.get('original_title') or ''}").split()
        hits = sum(1 for st in stems if any(w.startswith(st) for w in title_words))
        if hits >= need:
            scored.append((hits, m.get("popularity") or 0, m))
    scored.sort(key=lambda x: (-x[0], -x[1]))
    return [{**m, "media_type": "movie"} for _, _, m in scored[:limit]]


# --- модели запросов ------------------------------------------------------------------

class MoodIn(BaseModel):
    mood: str | None = None
    company: str | None = None
    time: str | None = None
    era: str | None = None
    excl: list[str] = Field(default_factory=list, max_length=5)


class LibraryIn(BaseModel):
    status: Literal["want", "watched"] = "want"
    rating: int | None = Field(default=None, ge=1, le=10)


class FramesIn(BaseModel):
    images: list[str] = Field(min_length=1, max_length=3)   # JPEG/PNG в base64


class QuizAnswerIn(BaseModel):
    qid: str = Field(max_length=64)
    choice: int = Field(ge=0, le=9)


def build_router(deps: ContentDeps, account_required, account_optional) -> APIRouter:
    r = APIRouter(prefix="/v1")
    Account = Annotated[int, Depends(account_required)]
    MaybeAccount = Annotated[int | None, Depends(account_optional)]

    async def library_uid(account_id: int) -> int:
        """Библиотека: у аккаунта с Telegram — общая с ботом (users.id = Telegram id), иначе users.id = -id аккаунта."""
        acc = await deps.repo.get_account(account_id)
        if not acc:
            raise AuthError("account_gone", 401)
        uid = acc["telegram_id"] or -account_id
        await deps.repo.ensure_library_user(uid, acc.get("display_name"))
        return uid

    async def library_ids(account_id: int | None) -> set[int]:
        if account_id is None:
            return set()
        return await deps.db.library_ids(await library_uid(account_id))

    async def tmdb_call(coro):
        try:
            return await coro
        except TMDBError as exc:
            raise AuthError("tmdb_unavailable", 503) from exc

    # --- выдача пачками (курсор в Redis) --------------------------------------------

    async def page_of(car: dict, exclude: set[int]) -> dict:
        items: list[dict] = []
        for _ in range(PAGE // carousel.BATCH):
            batch = await carousel.next_batch(car, deps.tmdb, exclude)
            if not batch:
                break
            items += batch
        more = bool(items) and (car["source"] != "list" or car.get("pos", 0) < len(car.get("pool", [])))
        cursor = None
        if more:
            cursor = secrets.token_urlsafe(12)
            await deps.redis.set(f"api:cur:{cursor}", json.dumps({"car": car, "ex": list(exclude)}), ex=CURSOR_TTL)
        return {"items": [item(i) for i in items], "cursor": cursor}

    @r.get("/more")
    async def more(cursor: Annotated[str, Query(max_length=40)]):
        raw = await deps.redis.get(f"api:cur:{cursor}")
        if not raw:
            return {"items": [], "cursor": None}
        data = json.loads(raw)
        return await tmdb_call(page_of(data["car"], set(data["ex"])))

    # --- главная ----------------------------------------------------------------------

    @r.get("/feed")
    async def feed():
        year = date.today().year
        base = {"include_adult": "false", "with_runtime.gte": 60}
        pop = {**base, "sort_by": "popularity.desc"}
        sections = [
            ("popular", tr("🔥 Популярное сейчас", "🔥 Trending now"), {**pop, "vote_count.gte": 200}),
            ("new", tr("🆕 Новинки", "🆕 New releases"),
             {**pop, "vote_count.gte": 50, "primary_release_date.gte": f"{year - 1}-01-01"}),
            ("top", tr("🏆 Лучшие всех времён", "🏆 All-time best"),
             {**base, "sort_by": "vote_average.desc", "vote_count.gte": 5000}),
            ("ru", tr("🇷🇺 Отечественное", "🇷🇺 Russian cinema"),
             {**pop, "vote_count.gte": 100, "with_origin_country": "RU|SU"}),
        ]
        out = []
        for key, title, params in sections:
            data = await tmdb_call(deps.tmdb.discover(params))
            out.append({"key": key, "title": title,
                        "items": [item(m) for m in data.get("results", []) if m.get("poster_path")][:20]})
        return {"sections": out}

    @r.get("/random")
    async def random_movie(account: MaybeAccount):
        picked = await tmdb_call(deps.tmdb.random_movie(await library_ids(account)))
        if not picked:
            raise AuthError("not_found", 404)
        return item(picked)

    # --- поиск ------------------------------------------------------------------------

    async def title_results(query: str, year: int | None = None) -> dict | None:
        if year:
            results = [{**m, "media_type": "movie"} for m in (await deps.tmdb.search(query, year)).get("results", [])]
        else:
            data = await deps.tmdb.search_multi(query)
            results = [x for x in data.get("results", []) if x.get("media_type") in ("movie", "person")]
        if not results:
            results = await fallback_search(deps.tmdb, query)
        if not results:
            results = await fuzzy_movies(deps.tmdb, query)
        if not results:
            return None
        results.sort(key=lambda x: x.get("popularity", 0), reverse=True)
        movies = [item(m) for m in results if m["media_type"] == "movie"][:PAGE]
        people = [person_item(p) for p in results if p["media_type"] == "person"][:6]
        return {"kind": "results", "summary": None, "items": movies, "people": people, "cursor": None}

    @r.get("/suggest")
    async def suggest(q: Annotated[str, Query(min_length=2, max_length=100)]):
        """Подсказки по мере ввода: до 6 фильмов и людей. Быстро: только поиск TMDB (с кэшем), без LLM."""
        query = q.strip()
        data = await tmdb_call(deps.tmdb.search_multi(query))
        results = [x for x in data.get("results", []) if x.get("media_type") in ("movie", "person")]
        results.sort(key=lambda x: x.get("popularity", 0), reverse=True)
        if len(results) < 2 and len(query.split()) >= 2:
            seen = {x["id"] for x in results}
            results += [m for m in await tmdb_call(fuzzy_movies(deps.tmdb, query, 6)) if m["id"] not in seen]
        out = []
        for x in results[:6]:
            if x["media_type"] == "person":
                known = [k.get("title") or k.get("name") for k in x.get("known_for", [])[:2] if k]
                out.append({"type": "person", "id": x["id"], "title": x.get("name"),
                            "subtitle": ", ".join(filter(None, known)) or tr("Актёр / режиссёр", "Actor / director"),
                            "image": img(x.get("profile_path"), "w92")})
            else:
                stars = f"★ {x['vote_average']:.1f}" if x.get("vote_count") else ""
                sub = " · ".join(filter(None, [year_of(x), stars]))
                out.append({"type": "movie", "id": x["id"], "title": x.get("title") or x.get("original_title"),
                            "subtitle": sub, "image": img(x.get("poster_path"), "w92")})
        return {"items": out}

    @r.get("/search")
    async def search(q: Annotated[str, Query(min_length=1, max_length=300)], account: MaybeAccount):
        query = q.strip()
        if not is_descriptive(query):
            found = await tmdb_call(title_results(query[:100]))
            if found:
                return found
        parsed = await deps.nlq.parse(query)
        if parsed["intent"] == "title":
            found = await tmdb_call(title_results(parsed["title"] or query, parsed["year"]))
            return found or {"kind": "empty", "summary": None, "items": [], "people": [], "cursor": None}
        if parsed["intent"] == "person":
            res = (await tmdb_call(deps.tmdb.search_person(parsed["person"] or query))).get("results", [])
            return {"kind": "people", "summary": None, "items": [], "people": [person_item(p) for p in res[:8]],
                    "cursor": None}
        if not has_filters(parsed):
            found = await tmdb_call(title_results(query[:100]))
            if found:
                return found
        car, summary = await tmdb_call(build_selection(parsed, deps.tmdb))
        if not car:
            return {"kind": "empty", "summary": plain(summary), "items": [], "people": [], "cursor": None}
        page = await tmdb_call(page_of(car, await library_ids(account)))
        return {"kind": "selection", "summary": plain(summary), "people": [], **page}

    # --- под настроение ---------------------------------------------------------------

    @r.get("/mood")
    async def mood_questions():
        out = []
        for k, text, opts in MOOD_QUESTIONS:
            en_text, en_opts = MOOD_EN.get(k, (text, {}))
            out.append({"key": k, "text": en_text if is_en() else text, "multi": k == "excl",
                        "options": [{"value": v, "label": en_opts.get(v, lbl) if is_en() else lbl}
                                    for v, lbl in opts]})
        return {"questions": out}

    @r.post("/mood")
    async def mood(body: MoodIn, account: MaybeAccount):
        answers = body.model_dump(exclude={"excl"})
        car = {"source": "quiz", "params": mood_params(answers, body.excl), "page": 1, "total_pages": 1,
               "shown": [], "items": [], "idx": 0}
        if account is not None:
            uid = await library_uid(account)
            await deps.db.save_mood_answers(uid, {**answers, "excl": body.excl})
        return await tmdb_call(page_of(car, await library_ids(account)))

    # --- карточка фильма и актёр --------------------------------------------------------

    @r.get("/movies/{movie_id}")
    async def movie(movie_id: int, account: MaybeAccount):
        d = await tmdb_call(deps.tmdb.movie(movie_id))
        credits = d.get("credits", {})
        director = next((c for c in credits.get("crew", []) if c.get("job") == "Director"), None)
        facts = {} if is_en() else await get_facts(d, deps.http, deps.redis)  # факты пока только по-русски
        status = None
        if account is not None:
            status = await deps.db.get_status(await library_uid(account), movie_id)
        countries = d.get("origin_country") or [c["iso_3166_1"] for c in d.get("production_countries", [])]
        return {
            "id": d["id"],
            "title": d.get("title") or d.get("original_title"),
            "original_title": d.get("original_title"),
            "year": year_of(d) or None,
            "runtime": d.get("runtime") or None,
            "genres": [g["name"] for g in d.get("genres", [])],
            "countries": ([c["name"] for c in d.get("production_countries", [])] if is_en()
                          else [COUNTRIES.get(c, c) for c in countries]),
            "rating": round(d.get("vote_average") or 0, 1),
            "votes": d.get("vote_count") or 0,
            "tagline": d.get("tagline") or None,
            "overview": d.get("overview") or "",
            "poster": img(d.get("poster_path"), "w500"),
            "backdrop": img(d.get("backdrop_path"), "w780"),
            "director": {"id": director["id"], "name": director["name"]} if director else None,
            "cast": [{"id": c["id"], "name": c["name"], "character": role(c.get("character")),
                      "photo": img(c.get("profile_path"), "w185")} for c in credits.get("cast", [])[:12]],
            "trailer": trailer(d),
            "facts": (facts.get("tmdb") or []) + (facts.get("wiki") or []),
            "wiki_url": facts.get("wiki_url"),
            "status": {"status": status["status"], "rating": status["rating"]} if status else None,
        }

    @r.get("/movies/{movie_id}/similar")
    async def similar(movie_id: int):
        data = await tmdb_call(deps.tmdb.recommendations(movie_id))
        return {"items": [item(m) for m in data.get("results", []) if m.get("poster_path")][:PAGE]}

    @r.get("/people/{person_id}")
    async def person(person_id: int, view: Literal["best", "new", "films"] = "best"):
        p = await tmdb_call(deps.tmdb.person(person_id))
        films = credits_pool(p, view)
        return {"id": p["id"], "name": p.get("name"), "photo": img(p.get("profile_path"), "h632"),
                "bio": (p.get("biography") or "")[:1500], "birthday": p.get("birthday"),
                "place": p.get("place_of_birth"), "view": view, "items": [item(f) for f in films[:40]]}

    # --- библиотека -----------------------------------------------------------------

    @r.get("/library")
    async def library(account: Account, status: Literal["want", "watched"] = "want",
                      page: Annotated[int, Query(ge=0, le=500)] = 0):
        uid = await library_uid(account)
        order = "um.watched_at DESC NULLS LAST, um.added_at DESC" if status == "watched" else "um.added_at DESC"
        rows = await deps.db.pool.fetch(
            f"""SELECT um.tmdb_id, um.rating, s.title, s.year, s.poster_path, s.vote_average, s.genre_names
                  FROM user_movies um JOIN movie_snapshots s USING (tmdb_id)
                 WHERE um.user_id = $1 AND um.status = $2
                 ORDER BY {order} LIMIT $3 OFFSET $4""",
            uid, status, PAGE + 1, page * PAGE)
        items = [{"id": x["tmdb_id"], "title": x["title"], "year": x["year"],
                  "rating": round(x["vote_average"] or 0, 1), "my_rating": x["rating"],
                  "genres": genre_names(list(x["genre_names"] or []))[:2], "overview": "",
                  "poster": img(x["poster_path"])}
                 for x in rows[:PAGE]]
        return {"items": items, "next_page": page + 1 if len(rows) > PAGE else None,
                "counts": await deps.db.library_counts(uid), "shared_with_bot": uid > 0}

    # --- кино-итоги года -----------------------------------------------------------------

    @r.get("/recap/{year}")
    async def recap(year: int, account: Account):
        """Слайды «Кино-итоги года» (JPEG 1080×1920 в base64). Без просмотренных фильмов — пустой список."""
        if not 2020 <= year <= datetime.now().year:
            raise AuthError("bad_year")
        uid = await library_uid(account)
        tz = await deps.db.pool.fetchval("SELECT timezone FROM users WHERE id = $1", uid) or "Europe/Moscow"
        r = await build_year(deps.db, uid, year, tz,
                             genre_name=lambda g: (genre_names([g]) or [g])[0],
                             country_name=lambda c: COUNTRIES.get(c, c))
        if r is None:
            return {"year": year, "films": 0, "slides": []}
        if is_en():  # названия в библиотеке сохранены по-русски — для английских слайдов берём из TMDB
            async def en_title(item: dict | None) -> None:
                if item:
                    try:
                        item["title"] = (await deps.tmdb.movie(item["tmdb_id"])).get("title") or item["title"]
                    except TMDBError:
                        pass
            await asyncio.gather(*(en_title(x) for x in [r["best"], r["discovery"], *r["top"]]))
        key = "recap:v1:" + hashlib.sha1(json.dumps(r, sort_keys=True, default=str).encode()).hexdigest()
        cached = await deps.redis.get(key)
        if cached:
            return json.loads(cached)
        slides = await render_year(r, deps.http)
        out = {"year": year, "films": r["films"],
               "slides": [base64.b64encode(x).decode() for x in slides]}
        await deps.redis.set(key, json.dumps(out), ex=6 * 3600)
        return out

    @r.get("/library/stats")
    async def library_stats(account: Account):
        uid = await library_uid(account)
        st = await deps.db.stats(uid)
        return {"films": st["films"], "minutes": st["minutes"],
                "avg_rating": round(float(st["avg_rating"]), 1) if st["avg_rating"] else None,
                "top_genre": st["top_genre"], "best": st["best"], "counts": await deps.db.library_counts(uid)}

    @r.put("/library/{movie_id}")
    async def library_put(movie_id: int, body: LibraryIn, account: Account):
        uid = await library_uid(account)
        d = await tmdb_call(deps.tmdb.movie(movie_id))
        await deps.db.upsert_snapshot(snapshot(d))
        if body.rating is not None:
            await deps.db.set_rating(uid, movie_id, body.rating)
        elif body.status == "want":
            await deps.db.add_want(uid, movie_id)
        else:
            await deps.db.pool.execute(
                """INSERT INTO user_movies (user_id, tmdb_id, status, watched_at) VALUES ($1, $2, 'watched', now())
                   ON CONFLICT (user_id, tmdb_id) DO UPDATE SET status = 'watched',
                          watched_at = COALESCE(user_movies.watched_at, now())""", uid, movie_id)
        status = await deps.db.get_status(uid, movie_id)
        return {"status": status["status"], "rating": status["rating"]}

    @r.delete("/library/{movie_id}", status_code=204)
    async def library_delete(movie_id: int, account: Account):
        await deps.db.remove(await library_uid(account), movie_id)
        return Response(status_code=204)

    # --- поиск по кадру ---------------------------------------------------------------

    @r.post("/frames")
    async def frames(body: FramesIn):
        if deps.vision is None:
            raise AuthError("frames_disabled", 503)
        images: list[bytes] = []
        for b64 in body.images:
            try:
                data = base64.b64decode(b64.split(",")[-1], validate=False)
            except ValueError as exc:
                raise AuthError("bad_image") from exc
            if not data or len(data) > MAX_FRAME_BYTES:
                raise AuthError("bad_image")
            images.append(data)
        movies, total = await index_stats(deps.db)
        if not total:
            raise AuthError("frames_index_empty", 503)
        try:
            vectors = await deps.vision.embed(images)
            found = await search_frames(deps.db, vectors)
            if found and found[0]["best"] >= FACE_GATE:
                try:
                    hints = await face_hints(deps.db, await deps.vision.faces(images))
                    if hints:
                        found = await search_frames(deps.db, vectors, hints=hints)
                except VisionError:
                    pass
        except VisionError as exc:
            raise AuthError("vision_unavailable", 503) from exc
        if not found or found[0]["best"] < MAYBE:
            return {"found": False, "indexed_movies": movies, "items": []}
        top = found[0]
        sure = top["best"] >= SURE and (len(found) == 1 or top["score"] - found[1]["score"] >= 0.03)
        cands = [top] + [o for o in found[1:4] if o["best"] >= MAYBE]
        details = await asyncio.gather(*(deps.tmdb.movie(c["tmdb_id"]) for c in cands), return_exceptions=True)
        items = []
        for c, d in zip(cands, details, strict=True):
            entry = {"id": c["tmdb_id"], "title": c["title"], "year": c["year"], "score": round(c["best"], 3),
                     "poster": None, "rating": None, "genres": [], "overview": ""}
            if isinstance(d, dict):
                entry.update(item(d) | {"score": round(c["best"], 3)})
            items.append(entry)
        return {"found": True, "sure": sure, "frames": len(images), "indexed_movies": movies, "items": items}

    # --- КиноКвиз (соло) ------------------------------------------------------------

    @r.get("/quiz/question")
    async def quiz_question(exclude: Annotated[str, Query(max_length=400)] = ""):
        used = {int(x) for x in exclude.split(",") if x.isdigit()}
        q: Question | None = await tmdb_call(make_question(deps.tmdb, deps.redis, used, llm=deps.llm))
        if not q:
            raise AuthError("quiz_unavailable", 503)
        qid = secrets.token_urlsafe(12)
        await deps.redis.set(f"api:quiz:{qid}", json.dumps(q.to_dict(), ensure_ascii=False), ex=QUIZ_TTL)
        return {"qid": qid, "kind": q.kind, "text": q.text, "options": q.options, "image": proxied(q.image),
                "movie_id": q.mid}

    @r.post("/quiz/answer")
    async def quiz_answer(body: QuizAnswerIn):
        raw = await deps.redis.get(f"api:quiz:{body.qid}")
        if not raw:
            raise AuthError("question_expired", 410)
        await deps.redis.delete(f"api:quiz:{body.qid}")  # ответ принимаем один раз
        q = Question.from_dict(json.loads(raw))
        return {"right": body.choice == q.correct, "correct": q.correct, "explain": q.explain, "movie_id": q.mid}

    # --- картинки TMDB через наш сервер -----------------------------------------------

    @r.get("/img/{size}/{name}")
    async def image(size: str, name: str):
        if size not in IMG_SIZES or not re.fullmatch(r"[A-Za-z0-9_\-]+\.(jpg|png|svg|webp)", name):
            raise AuthError("not_found", 404)
        path = deps.cache_dir / size / name
        headers = {"Cache-Control": "public, max-age=2592000, immutable"}
        if path.exists():
            return FileResponse(path, headers=headers)
        try:
            resp = await deps.http.get(f"{TMDB_IMG}{size}/{name}")
            resp.raise_for_status()
        except httpx.HTTPError as exc:
            log.warning("Картинка %s/%s не загрузилась: %s", size, name, exc)
            raise AuthError("image_unavailable", 502) from exc
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + f".{random.randint(0, 1 << 30)}.tmp")
        await asyncio.to_thread(tmp.write_bytes, resp.content)
        await asyncio.to_thread(tmp.replace, path)
        return Response(resp.content, media_type=resp.headers.get("content-type", "image/jpeg"), headers=headers)

    # --- уведомления: что показать в ближайшие дни ---------------------------------------

    async def tonight_pick(account: int | None, seen: set[int]) -> dict | None:
        """Фильм на вечер: «похожие» на один из любимых (оценка 8+), иначе просто хороший популярный."""
        pool: list[dict] = []
        if account is not None:
            uid = await library_uid(account)
            loved = await deps.db.pool.fetch(
                "SELECT tmdb_id FROM user_movies WHERE user_id = $1 AND rating >= 8 ORDER BY random() LIMIT 3", uid)
            for row in loved:
                pool += (await deps.tmdb.recommendations(row["tmdb_id"])).get("results", [])
        if len(pool) < 5:
            data = await deps.tmdb.discover({"sort_by": "popularity.desc", "vote_average.gte": 7,
                                             "vote_count.gte": 1000, "include_adult": "false"},
                                            random.randint(1, 5))
            pool += data.get("results", [])
        pool = [m for m in pool if m.get("poster_path") and m["id"] not in seen and (m.get("vote_average") or 0) >= 6.5]
        if not pool:
            return None
        m = random.choice(pool[:20])
        seen.add(m["id"])
        it = item(m)
        teaser = (it["overview"][:90].rsplit(" ", 1)[0] + "…") if len(it["overview"]) > 90 else it["overview"]
        return {"kind": "pick", "movie_id": m["id"], "title": tr("🍿 Фильм на вечер", "🍿 Tonight's pick"),
                "body": f"«{it['title']}»" + (f" ({it['year']})" if it["year"] else "")
                        + (f" · ★ {it['rating']}" if it["rating"] else "") + (f" — {teaser}" if teaser else "")}

    async def anniversary(day: date, seen: set[int]) -> dict | None:
        """«Ровно N лет назад вышел …» — для конкретной даты уведомления."""
        for n in random.sample([10, 20, 25, 30, 40, 50], 3):
            try:
                when = day.replace(year=day.year - n).isoformat()
            except ValueError:  # 29 февраля
                continue
            data = await deps.tmdb.discover({"primary_release_date.gte": when, "primary_release_date.lte": when,
                                             "sort_by": "popularity.desc", "vote_count.gte": 1500,
                                             "include_adult": "false"})
            m = next((x for x in data.get("results", []) if x["id"] not in seen), None)
            if m:
                seen.add(m["id"])
                title = m.get("title") or m.get("original_title")
                return {"kind": "anniversary", "movie_id": m["id"],
                        "title": tr(f"🎂 {n} лет назад вышел «{title}»", f"🎂 “{title}” came out {n} years ago"),
                        "body": tr("Отличный повод пересмотреть — или посмотреть впервые.",
                                   "A great excuse to rewatch it — or see it for the first time.")}
        return None

    QUIZ_TEASERS = [
        ("🧠 Сыграем в КиноКвиз?", "Узнаете фильм по одному кадру? 10 вопросов — проверьте себя.",
         "🧠 Fancy a KinoQuiz?", "Can you name a film from a single frame? 10 questions to find out."),
        ("🎉 Вечер с друзьями?", "Позовите их в онлайн-квиз по коду комнаты — каждый со своего телефона.",
         "🎉 Evening with friends?", "Invite them to an online quiz with a room code — everyone on their own phone."),
        ("🤔 Кто это сказал?", "В КиноКвизе новые вопросы: кадры, слоганы, актёры. Побьёте свой рекорд?",
         "🤔 Know your movies?", "Fresh KinoQuiz questions: frames, taglines, actors. Can you beat your record?"),
    ]

    @r.get("/digest")
    async def digest(account: MaybeAccount, dates: Annotated[str, Query(max_length=200)] = ""):
        """Тексты локальных уведомлений на указанные даты (YYYY-MM-DD через запятую, до 8)."""
        days = []
        for raw in dates.split(",")[:8]:
            try:
                days.append(date.fromisoformat(raw.strip()))
            except ValueError:
                continue
        seen: set[int] = set(await library_ids(account))
        out = []
        recap_done = False
        for i, day in enumerate(days):
            entry = None
            try:
                # С 20 декабря по 15 января первое уведомление — «Кино-итоги готовы» (если в году есть просмотры)
                ry = day.year if day.month == 12 else day.year - 1
                if not recap_done and account is not None and (
                        (day.month == 12 and day.day >= 20) or (day.month == 1 and day.day <= 15)):
                    recap_done = True
                    watched = await deps.db.pool.fetchval(
                        """SELECT count(*) FROM user_movies WHERE user_id = $1 AND status = 'watched'
                              AND extract(year FROM watched_at) = $2""", await library_uid(account), ry)
                    if watched:
                        entry = {"kind": "recap", "movie_id": None,
                                 "title": tr(f"🎬 Ваш {ry} в кино готов", f"🎬 Your {ry} in film is ready"),
                                 "body": f"{watched} {films_word(watched)}"
                                         + tr(", фильм года и топ — откройте и поделитесь",
                                              ", film of the year and top picks — open it")}
                if entry:
                    pass
                elif i % 3 == 1:
                    entry = await anniversary(day, seen)
                elif i % 3 == 2:
                    t = random.choice(QUIZ_TEASERS)
                    entry = {"kind": "quiz", "movie_id": None, "title": tr(t[0], t[2]), "body": tr(t[1], t[3])}
                entry = entry or await tonight_pick(account, seen)
            except TMDBError:
                entry = None
            if entry:
                out.append({"date": day.isoformat(), **entry})
        return {"items": out}

    # --- онлайн-квиз по коду комнаты --------------------------------------------------

    async def room_question(used: list[int], lang: str) -> dict | None:
        q = await make_question(deps.tmdb, deps.redis, set(used), llm=deps.llm)
        return q.to_dict() if q else None

    async def name_of(aid: int) -> str | None:
        return await deps.db.pool.fetchval("SELECT display_name FROM app_accounts WHERE id = $1", aid)

    r.include_router(build_rooms_router(RoomStore(deps.redis, room_question), name_of, account_required, proxied))

    # --- «Что смотрим вместе» ----------------------------------------------------------

    async def match_deck(source: str, genre: int | None, members: list[int], lang: str) -> list[dict]:
        """Колода для свайпов: из «Хочу посмотреть» всех участников или из популярного (по жанру)."""
        deck: list[dict] = []
        seen: set[int] = set()
        if source == "watchlist":
            ids: list[int] = []
            for aid in members:
                rows = await deps.db.pool.fetch(
                    "SELECT tmdb_id FROM user_movies WHERE user_id = $1 AND status = 'want'", await library_uid(aid))
                ids += [x["tmdb_id"] for x in rows]
            random.shuffle(ids)
            for mid in dict.fromkeys(ids):
                if len(deck) >= 30:
                    break
                try:
                    m = await deps.tmdb.movie(mid)
                except TMDBError:
                    continue
                if genre and genre not in [g["id"] for g in m.get("genres", [])]:
                    continue
                deck.append(item(m))
                seen.add(mid)
        filler: list[dict] = []
        if len(deck) < 10:  # мало общих «хочу посмотреть» — добираем хорошими популярными
            params = {"sort_by": "popularity.desc", "vote_count.gte": 500, "vote_average.gte": 6.5,
                      "include_adult": "false"}
            if genre:
                params["with_genres"] = str(genre)
            pages = random.sample(range(1, 8), 3)
            for page in pages:
                try:
                    data = await deps.tmdb.discover(params, page)
                except TMDBError:
                    continue
                for m in data.get("results", []):
                    if m["id"] not in seen and m.get("poster_path"):
                        filler.append(item(m))
                        seen.add(m["id"])
        random.shuffle(filler)
        return (deck + filler)[:30]

    r.include_router(build_match_router(MatchStore(deps.redis, match_deck), name_of, account_required, proxied))

    @r.get("/meta")
    async def meta():
        movies, frames_total = await index_stats(deps.db)
        return {"genres": sorted(set(GENRES.values())), "frames": {"movies": movies, "frames": frames_total,
                                                                    "enabled": deps.vision is not None}}

    return r
