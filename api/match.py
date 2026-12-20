"""«Что смотрим вместе»: комната по коду, каждый свайпает одну и ту же колоду фильмов на своём телефоне.

Совпадение — фильм, который лайкнули все участники (от двух человек). Когда колода кончилась у всех,
показываем рейтинг по числу лайков — даже если полного совпадения нет, видно, что понравилось большинству.
Хранение и блокировки — как у онлайн-квиза (RoomStore), только префикс ключей свой.
"""
import random
import time
from typing import Annotated, Awaitable, Callable

from bot.auth.service import AuthError
from bot.lang import LANG

from .rooms import ACTIVE_WINDOW, CODE_ALPHABET, MAX_PLAYERS, RoomStore

SOURCES = ("popular", "watchlist")
DECK_SIZE = 30

# make_deck(source, genre, account_ids, lang) → карточки фильмов (id, title, year, rating, genres, overview, poster)
DeckMaker = Callable[[str, int | None, list[int], str], Awaitable[list[dict]]]


class MatchStore(RoomStore):
    PREFIX = "match"

    def __init__(self, redis, make_deck: DeckMaker, now: Callable[[], float] = time.time):
        super().__init__(redis, make_question=None, now=now)  # type: ignore[arg-type]
        self.make_deck = make_deck

    async def create(self, host: int, name: str, source: str, genre: int | None, lang: str) -> dict:
        if source not in SOURCES:
            raise AuthError("bad_source")
        for _ in range(20):
            code = "".join(random.choice(CODE_ALPHABET) for _ in range(4))
            if not await self.redis.get(self._key(code)):
                break
        else:
            raise AuthError("room_busy", 503)
        room = {"code": code, "host": host, "lang": lang, "source": source, "genre": genre, "phase": "lobby",
                "players": {str(host): self._member(name)}, "order": [host], "deck": [], "created": self.now()}
        await self.save(room)
        return room

    def _member(self, name: str) -> dict:
        return {"name": name[:24] or "?", "seen": self.now(), "pos": 0, "likes": []}

    async def join(self, code: str, aid: int, name: str) -> dict:
        def fn(room):
            p = room["players"].get(str(aid))
            if p:
                p["seen"] = self.now()
                return
            if len(room["players"]) >= MAX_PLAYERS:
                raise AuthError("room_full", 409)
            names = {x["name"].lower() for x in room["players"].values()}
            clean = name.strip()[:24] or "?"
            if clean.lower() in names:
                clean = f"{clean[:21]} {len(room['players']) + 1}"
            room["players"][str(aid)] = self._member(clean)
            room["order"].append(aid)
        return await self._mutate(code, fn)

    async def start(self, code: str, aid: int) -> dict:
        async def fn(room):
            if aid != room["host"]:
                raise AuthError("not_host", 403)
            if room["phase"] == "swiping":
                return
            token = LANG.set(room.get("lang", "ru"))
            try:
                deck = await self.make_deck(room["source"], room.get("genre"),
                                            [int(x) for x in room["players"]], room.get("lang", "ru"))
            finally:
                LANG.reset(token)
            if len(deck) < 3:
                raise AuthError("nothing_found", 404)
            room["deck"] = deck[:DECK_SIZE]
            room["phase"] = "swiping"
            for p in room["players"].values():
                p.update(pos=0, likes=[])
        return await self._mutate(code, fn)

    async def swipe(self, code: str, aid: int, movie_id: int, like: bool) -> dict:
        def fn(room):
            p = room["players"].get(str(aid))
            if not p:
                raise AuthError("not_in_room", 403)
            if room["phase"] != "swiping":
                raise AuthError("question_closed", 409)
            ids = [m["id"] for m in room["deck"]]
            if movie_id not in ids:
                raise AuthError("bad_movie")
            idx = ids.index(movie_id)
            if like and movie_id not in p["likes"]:
                p["likes"].append(movie_id)
            p["pos"] = max(p["pos"], idx + 1)
            p["seen"] = self.now()
        return await self._mutate(code, fn)

    async def view(self, code: str, aid: int) -> dict:
        code = code.upper()

        def fn(room):
            p = room["players"].get(str(aid))
            if p:
                p["seen"] = self.now()

        room = await self._mutate(code, fn, wait=False)
        if room is None:
            room = await self.load(code)
            if not room:
                raise AuthError("room_not_found", 404)
        return self.render(room, aid)

    # leave(code, aid, by) наследуется из RoomStore

    def render(self, room: dict, aid: int) -> dict:
        now = self.now()
        deck = room["deck"]
        total = len(deck)
        players = room["players"]
        likes: dict[int, int] = {}
        for p in players.values():
            for mid in p["likes"]:
                likes[mid] = likes.get(mid, 0) + 1
        everyone = len(players)
        by_id = {m["id"]: m for m in deck}
        matches = [by_id[m["id"]] for m in deck if everyone >= 2 and likes.get(m["id"], 0) == everyone]
        all_done = total > 0 and all(p["pos"] >= total for p in players.values())
        ranking = sorted(((n, i, by_id[mid]) for i, (mid, n) in enumerate(likes.items()) if mid in by_id),
                         key=lambda x: (-x[0], x[1]))
        me = players.get(str(aid))
        return {
            "code": room["code"], "phase": room["phase"], "source": room["source"], "genre": room.get("genre"),
            "is_host": aid == room["host"], "joined": me is not None, "total": total,
            "players": [{"id": int(pid), "name": p["name"], "host": int(pid) == room["host"],
                         "active": now - p["seen"] <= ACTIVE_WINDOW, "progress": min(p["pos"], total),
                         "done": total > 0 and p["pos"] >= total} for pid, p in players.items()],
            "deck": deck if room["phase"] == "swiping" else [],
            "my_pos": me["pos"] if me else 0,
            "my_likes": me["likes"] if me else [],
            "matches": matches,
            "all_done": all_done,
            "ranking": [{"movie": m, "likes": n, "of": everyone} for n, _, m in ranking[:5]] if all_done else [],
        }


def build_match_router(store: MatchStore, name_of, account_required, proxied):
    from fastapi import APIRouter, Depends
    from pydantic import BaseModel, Field

    class CreateIn(BaseModel):
        source: str = "popular"
        genre: int | None = None
        name: str | None = Field(default=None, max_length=24)

    class JoinIn(BaseModel):
        name: str | None = Field(default=None, max_length=24)

    class SwipeIn(BaseModel):
        movie_id: int
        like: bool

    r = APIRouter(prefix="/match")
    Account = Annotated[int, Depends(account_required)]

    async def my_name(aid: int, given: str | None) -> str:
        if given and given.strip():
            return given.strip()
        return (await name_of(aid)) or ("Player" if LANG.get() == "en" else "Игрок")

    def out(view: dict) -> dict:
        for m in view["deck"] + view["matches"] + [x["movie"] for x in view["ranking"]]:
            if m.get("poster") and not m["poster"].startswith("http") and not m["poster"].startswith("/v1/"):
                m["poster"] = proxied(m["poster"])
        return view

    @r.post("")
    async def create(body: CreateIn, aid: Account):
        room = await store.create(aid, await my_name(aid, body.name), body.source, body.genre, LANG.get())
        return out(store.render(room, aid))

    @r.get("/{code}")
    async def state(code: str, aid: Account):
        return out(await store.view(code, aid))

    @r.post("/{code}/join")
    async def join(code: str, body: JoinIn, aid: Account):
        return out(store.render(await store.join(code, aid, await my_name(aid, body.name)), aid))

    @r.post("/{code}/start")
    async def start(code: str, aid: Account):
        return out(store.render(await store.start(code, aid), aid))

    @r.post("/{code}/swipe")
    async def swipe(code: str, body: SwipeIn, aid: Account):
        return out(store.render(await store.swipe(code, aid, body.movie_id, body.like), aid))

    @r.post("/{code}/leave")
    async def leave(code: str, aid: Account):
        await store.leave(code, aid)
        return {"ok": True}

    return r
