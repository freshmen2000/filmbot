"""КиноКвиз онлайн: комната по коду из 4 букв, каждый играет на своём телефоне.

Состояние комнаты — JSON в Redis (живёт 3 часа). Клиенты опрашивают GET /v1/rooms/{code} раз в секунду;
переходы (вопрос → разбор → следующий вопрос → итоги) делает тот запрос, который первым увидел, что время
вышло, — отдельный фоновый процесс не нужен. Изменения под блокировкой (SET NX в Redis).
"""
import asyncio
import json
import random
import secrets
import time
from typing import Annotated, Awaitable, Callable

from bot.auth.service import AuthError
from bot.lang import LANG

CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ"  # без I и O — их путают с 1 и 0
TTL = 3 * 3600
QUESTION_TIME = 20
REVEAL_TIME = 7
ACTIVE_WINDOW = 20      # игрок «в игре», если опрашивал комнату за последние 20 с
MAX_PLAYERS = 10
TOTALS = (5, 10, 15)


def points_for(seconds: float) -> int:
    """10 за верный ответ + до 5 за скорость."""
    return 10 + max(0, round(5 * (1 - seconds / QUESTION_TIME)))


class RoomStore:
    """Комнаты в Redis. make_question(used, lang) → dict вопроса (с правильным ответом) или None."""

    PREFIX = "room"

    def __init__(self, redis, make_question: Callable[[list[int], str], Awaitable[dict | None]],
                 now: Callable[[], float] = time.time):
        self.redis, self.make_question, self.now = redis, make_question, now

    # --- хранение -----------------------------------------------------------------------

    def _key(self, code: str) -> str:
        return f"{self.PREFIX}:{code}"

    async def load(self, code: str) -> dict | None:
        raw = await self.redis.get(self._key(code))
        return json.loads(raw) if raw else None

    async def save(self, room: dict) -> None:
        await self.redis.set(self._key(room["code"]), json.dumps(room, ensure_ascii=False), ex=TTL)

    async def _lock(self, code: str, wait: bool = True) -> str | None:
        token = secrets.token_hex(8)
        for _ in range(60 if wait else 1):
            if await self.redis.set(f"{self.PREFIX}:lock:{code}", token, nx=True, px=15000):
                return token
            if wait:
                await asyncio.sleep(0.05)
        return None

    async def _unlock(self, code: str, token: str) -> None:
        if await self.redis.get(f"{self.PREFIX}:lock:{code}") == token:
            await self.redis.delete(f"{self.PREFIX}:lock:{code}")

    async def _mutate(self, code: str, fn, wait: bool = True):
        """Загрузить комнату под блокировкой, применить fn(room) (может быть async), сохранить."""
        code = code.upper()
        token = await self._lock(code, wait)
        if not token:
            if wait:
                raise AuthError("room_busy", 503)
            return None
        try:
            room = await self.load(code)
            if not room:
                raise AuthError("room_not_found", 404)
            result = fn(room)
            if asyncio.iscoroutine(result):
                result = await result
            await self.save(room)
            return room if result is None else result
        finally:
            await self._unlock(code, token)

    # --- действия ---------------------------------------------------------------------

    async def create(self, host: int, name: str, total: int, lang: str) -> dict:
        if total not in TOTALS:
            raise AuthError("bad_total")
        for _ in range(20):
            code = "".join(random.choice(CODE_ALPHABET) for _ in range(4))
            if not await self.redis.get(self._key(code)):
                break
        else:
            raise AuthError("room_busy", 503)
        room = {
            "code": code, "host": host, "lang": lang, "total": total, "phase": "lobby", "num": 0,
            "players": {str(host): self._player(name)}, "order": [host],
            "q": None, "next_q": None, "used": [], "deadline": 0, "reveal": None, "created": self.now(),
        }
        await self.save(room)
        return room

    def _player(self, name: str) -> dict:
        return {"name": name[:24] or "?", "score": 0, "right": 0, "seen": self.now(), "answer": None, "last": 0}

    async def join(self, code: str, aid: int, name: str) -> dict:
        def fn(room):
            p = room["players"].get(str(aid))
            if p:
                p["seen"] = self.now()
                return
            if len(room["players"]) >= MAX_PLAYERS:
                raise AuthError("room_full", 409)
            if room["phase"] == "end":
                raise AuthError("room_finished", 409)
            names = {x["name"].lower() for x in room["players"].values()}
            clean = name.strip()[:24] or "Игрок"
            if clean.lower() in names:
                clean = f"{clean[:21]} {len(room['players']) + 1}"
            room["players"][str(aid)] = self._player(clean)
            room["order"].append(aid)
        return await self._mutate(code, fn)

    async def leave(self, code: str, aid: int, by: int | None = None) -> dict:
        """Выйти самому (by=None) или выгнать (by = id ведущего)."""
        def fn(room):
            if by is not None and by != room["host"]:
                raise AuthError("not_host", 403)
            room["players"].pop(str(aid), None)
            room["order"] = [x for x in room["order"] if x != aid]
            if room["host"] == aid and room["order"]:
                room["host"] = room["order"][0]  # ведущим становится следующий
        return await self._mutate(code, fn)

    async def start(self, code: str, aid: int) -> dict:
        async def fn(room):
            if aid != room["host"]:
                raise AuthError("not_host", 403)
            if room["phase"] not in ("lobby", "end"):
                return
            for p in room["players"].values():
                p.update(score=0, right=0, answer=None, last=0)
            room.update(num=0, used=[], q=None, next_q=None, reveal=None)
            await self._next_question(room)
        return await self._mutate(code, fn)

    async def answer(self, code: str, aid: int, qid: str, choice: int) -> dict:
        def fn(room):
            p = room["players"].get(str(aid))
            if not p:
                raise AuthError("not_in_room", 403)
            q = room["q"]
            if room["phase"] != "question" or not q or q["qid"] != qid:
                raise AuthError("question_closed", 409)
            if p["answer"] is None and self.now() <= room["deadline"]:
                p["answer"] = {"choice": choice, "t": max(0.0, self.now() - room["q_started"])}
            p["seen"] = self.now()
        return await self._mutate(code, fn)

    async def view(self, code: str, aid: int) -> dict:
        """Состояние для игрока. Попутно двигает игру, если пора (без ожидания блокировки)."""
        code = code.upper()

        async def fn(room):
            p = room["players"].get(str(aid))
            if p:
                p["seen"] = self.now()
            await self._advance(room)

        room = await self._mutate(code, fn, wait=False)
        if room is None:  # блокировку держит другой запрос — отдаём как есть
            room = await self.load(code)
            if not room:
                raise AuthError("room_not_found", 404)
        return self.render(room, aid)

    # --- ход игры -----------------------------------------------------------------------

    def _active(self, room: dict) -> list[dict]:
        return [p for p in room["players"].values() if self.now() - p["seen"] <= ACTIVE_WINDOW]

    async def _generate(self, room: dict) -> dict | None:
        token = LANG.set(room.get("lang", "ru"))  # вопросы — на языке создателя комнаты
        try:
            q = await self.make_question(room["used"], room.get("lang", "ru"))
        finally:
            LANG.reset(token)
        if q:
            q["qid"] = secrets.token_hex(6)
            room["used"].append(q["mid"])
        return q

    async def _next_question(self, room: dict) -> None:
        q = room.get("next_q") or await self._generate(room)
        room["next_q"] = None
        if not q:
            raise AuthError("quiz_unavailable", 503)
        for p in room["players"].values():
            p["answer"], p["last"] = None, 0
        room.update(phase="question", q=q, num=room["num"] + 1, reveal=None,
                    q_started=self.now(), deadline=self.now() + QUESTION_TIME)

    async def _advance(self, room: dict) -> None:
        now = self.now()
        if room["phase"] == "question":
            active = self._active(room)
            everyone = bool(active) and all(p["answer"] is not None for p in active)
            if now >= room["deadline"] or everyone:
                self._score(room)
                room.update(phase="reveal", reveal_until=now + REVEAL_TIME)
                if room["num"] < room["total"] and not room.get("next_q"):
                    room["next_q"] = await self._generate(room)  # готовим следующий, пока все смотрят разбор
        elif room["phase"] == "reveal" and now >= room["reveal_until"]:
            if room["num"] >= room["total"]:
                room["phase"] = "end"
            else:
                try:
                    await self._next_question(room)
                except AuthError:
                    room["reveal_until"] = now + 2  # вопрос не придумался — попробуем через пару секунд

    def _score(self, room: dict) -> None:
        q = room["q"]
        for p in room["players"].values():
            a = p["answer"]
            if a and a["choice"] == q["correct"]:
                p["last"] = points_for(a["t"])
                p["score"] += p["last"]
                p["right"] += 1

    # --- что видит игрок ------------------------------------------------------------------

    def render(self, room: dict, aid: int) -> dict:
        now = self.now()
        phase, q = room["phase"], room.get("q")
        players = []
        for pid, p in room["players"].items():
            players.append({
                "id": int(pid), "name": p["name"], "score": p["score"], "right": p["right"],
                "host": int(pid) == room["host"], "active": now - p["seen"] <= ACTIVE_WINDOW,
                "answered": p["answer"] is not None,
                "result": ({"choice": (p["answer"] or {}).get("choice"), "points": p["last"]}
                           if phase in ("reveal", "end") else None),
            })
        players.sort(key=lambda x: (-x["score"], x["name"]))
        me = room["players"].get(str(aid))
        out = {
            "code": room["code"], "phase": phase, "num": room["num"], "total": room["total"],
            "is_host": aid == room["host"], "joined": me is not None, "players": players,
            "my_choice": (me["answer"] or {}).get("choice") if me else None,
            "question": None, "reveal": None,
        }
        if q and phase in ("question", "reveal"):
            out["question"] = {"qid": q["qid"], "text": q["text"], "options": q["options"], "image": q.get("image"),
                               "kind": q["kind"], "time_left": max(0, round(room["deadline"] - now))
                               if phase == "question" else 0}
        if q and phase == "reveal":
            out["reveal"] = {"correct": q["correct"], "explain": q["explain"], "movie_id": q["mid"],
                             "next_in": max(0, round(room["reveal_until"] - now))}
        return out


# --- HTTP ---------------------------------------------------------------------------------

def build_rooms_router(store: RoomStore, name_of, account_required, proxied):
    # FastAPI импортируем здесь: логику комнат (RoomStore) тесты проверяют без веб-зависимостей
    from fastapi import APIRouter, Depends
    from pydantic import BaseModel, Field

    class CreateIn(BaseModel):
        total: int = 10
        name: str | None = Field(default=None, max_length=24)


    class JoinIn(BaseModel):
        name: str | None = Field(default=None, max_length=24)


    class AnswerIn(BaseModel):
        qid: str = Field(max_length=32)
        choice: int = Field(ge=0, le=9)


    class KickIn(BaseModel):
        player: int

    r = APIRouter(prefix="/rooms")
    Account = Annotated[int, Depends(account_required)]

    async def my_name(aid: int, given: str | None) -> str:
        if given and given.strip():
            return given.strip()
        return (await name_of(aid)) or ("Player" if LANG.get() == "en" else "Игрок")

    def out(view: dict) -> dict:
        if view.get("question") and view["question"].get("image"):
            view["question"]["image"] = proxied(view["question"]["image"])
        return view

    @r.post("")
    async def create(body: CreateIn, aid: Account):
        room = await store.create(aid, await my_name(aid, body.name), body.total, LANG.get())
        return out(store.render(room, aid))

    @r.get("/{code}")
    async def state(code: str, aid: Account):
        return out(await store.view(code, aid))

    @r.post("/{code}/join")
    async def join(code: str, body: JoinIn, aid: Account):
        room = await store.join(code, aid, await my_name(aid, body.name))
        return out(store.render(room, aid))

    @r.post("/{code}/start")
    async def start(code: str, aid: Account):
        return out(store.render(await store.start(code, aid), aid))

    @r.post("/{code}/answer")
    async def answer(code: str, body: AnswerIn, aid: Account):
        return out(store.render(await store.answer(code, aid, body.qid, body.choice), aid))

    @r.post("/{code}/leave")
    async def leave(code: str, aid: Account):
        await store.leave(code, aid)
        return {"ok": True}

    @r.post("/{code}/kick")
    async def kick(code: str, body: KickIn, aid: Account):
        return out(store.render(await store.leave(code, body.player, by=aid), aid))

    return r
