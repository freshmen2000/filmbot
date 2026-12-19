"""Онлайн-квиз: ход игры, очки, таймеры — на фальшивом Redis и ручных часах."""
import asyncio

import pytest

from api.rooms import QUESTION_TIME, REVEAL_TIME, RoomStore, points_for
from bot.auth.service import AuthError


class Redis:
    def __init__(self):
        self.data = {}

    async def set(self, key, value, ex=None, nx=False, px=None):
        if nx and key in self.data:
            return None
        self.data[key] = value
        return True

    async def get(self, key):
        return self.data.get(key)

    async def delete(self, key):
        self.data.pop(key, None)


class Clock:
    t = 1000.0

    def __call__(self):
        return self.t


def make_store():
    n = {"i": 0}

    async def question(used, lang):
        n["i"] += 1
        return {"kind": "year", "text": f"Q{n['i']} {lang}", "options": ["a", "b", "c", "d"], "correct": 1,
                "explain": "e", "mid": 100 + n["i"], "image": None}

    clock = Clock()
    return RoomStore(Redis(), question, now=clock), clock


def run(coro):
    return asyncio.run(coro)


def test_points():
    assert points_for(0) == 15
    assert points_for(QUESTION_TIME) == 10
    assert 10 < points_for(5) < 15


def test_full_game():
    async def go():
        store, clock = make_store()
        room = await store.create(1, "Ваган", 5, "ru")
        code = room["code"]
        assert len(code) == 4 and room["phase"] == "lobby"
        await store.join(code.lower(), 2, "Аня")
        await store.join(code, 3, "аня")  # имя уже занято — получит номер
        view = await store.view(code, 1)
        assert [p["name"] for p in view["players"]].count("Аня") == 1 and len(view["players"]) == 3

        with pytest.raises(AuthError):
            await store.start(code, 2)  # начинает только ведущий
        await store.start(code, 1)
        v = await store.view(code, 2)
        assert v["phase"] == "question" and v["num"] == 1 and "correct" not in v["question"]
        qid = v["question"]["qid"]

        clock.t += 2
        await store.answer(code, 1, qid, 1)   # верно и быстро
        clock.t += 8
        await store.answer(code, 2, qid, 0)   # неверно
        await store.answer(code, 2, qid, 1)   # второй ответ не принимается
        v = await store.view(code, 1)
        assert v["phase"] == "question"       # третий ещё думает
        await store.answer(code, 3, qid, 1)   # все ответили — сразу разбор
        v = await store.view(code, 1)
        assert v["phase"] == "reveal" and v["reveal"]["correct"] == 1
        scores = {p["id"]: p["score"] for p in v["players"]}
        assert scores[1] > scores[3] > 0 and scores[2] == 0

        for num in range(2, 6):
            clock.t += REVEAL_TIME + 0.1
            v = await store.view(code, 1)
            assert v["phase"] == "question" and v["num"] == num
            clock.t += QUESTION_TIME + 0.1     # никто не ответил — время вышло
            v = await store.view(code, 1)
            assert v["phase"] == "reveal"
        clock.t += REVEAL_TIME + 0.1
        v = await store.view(code, 2)
        assert v["phase"] == "end" and v["players"][0]["id"] == 1

        with pytest.raises(AuthError):
            await store.join(code, 9, "Поздно")
        await store.start(code, 1)            # реванш с нулями
        v = await store.view(code, 1)
        assert v["phase"] == "question" and all(p["score"] == 0 for p in v["players"])

    run(go())


def test_inactive_player_does_not_block():
    async def go():
        store, clock = make_store()
        code = (await store.create(1, "A", 5, "en"))["code"]
        await store.join(code, 2, "B")
        await store.start(code, 1)
        clock.t += QUESTION_TIME + 0.1         # B закрыл приложение, первый вопрос ушёл по времени
        assert (await store.view(code, 1))["phase"] == "reveal"
        clock.t += REVEAL_TIME + 0.1
        v = await store.view(code, 1)
        assert v["num"] == 2 and not next(p for p in v["players"] if p["id"] == 2)["active"]
        assert v["question"]["text"].endswith("en")
        await store.answer(code, 1, v["question"]["qid"], 3)
        assert (await store.view(code, 1))["phase"] == "reveal"

    run(go())


def test_host_leaves_and_kick():
    async def go():
        store, _ = make_store()
        code = (await store.create(1, "A", 10, "ru"))["code"]
        await store.join(code, 2, "B")
        await store.join(code, 3, "C")
        await store.leave(code, 1)
        v = await store.view(code, 2)
        assert v["is_host"]
        with pytest.raises(AuthError):
            await store.leave(code, 2, by=3)
        await store.leave(code, 3, by=2)
        assert len((await store.view(code, 2))["players"]) == 1
        with pytest.raises(AuthError):
            await store.view("ZZZZ", 1)

    run(go())
