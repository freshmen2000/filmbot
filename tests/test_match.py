"""«Что смотрим вместе»: колода, свайпы, совпадения и рейтинг."""
import asyncio

import pytest

from api.match import MatchStore
from bot.auth.service import AuthError
from tests.test_rooms import Clock, Redis


def make():
    async def deck(source, genre, members, lang):
        return [{"id": i, "title": f"M{i}", "poster": None} for i in range(1, 6)]
    clock = Clock()
    return MatchStore(Redis(), deck, now=clock), clock


def test_match_flow():
    async def go():
        st, _ = make()
        code = (await st.create(1, "A", "popular", None, "ru"))["code"]
        await st.join(code, 2, "B")
        with pytest.raises(AuthError):
            await st.start(code, 2)
        v = st.render(await st.start(code, 1), 1)
        assert v["phase"] == "swiping" and v["total"] == 5 and len(v["deck"]) == 5
        for mid in range(1, 6):
            await st.swipe(code, 1, mid, mid in (2, 3))
        v = await st.view(code, 1)
        assert v["matches"] == [] and not v["all_done"]          # B ещё не свайпал
        for mid in range(1, 6):
            await st.swipe(code, 2, mid, mid in (3, 4))
        v = await st.view(code, 2)
        assert [m["id"] for m in v["matches"]] == [3]
        assert v["all_done"] and v["ranking"][0]["movie"]["id"] == 3 and v["ranking"][0]["likes"] == 2
        with pytest.raises(AuthError):
            await st.swipe(code, 2, 99, True)

    asyncio.run(go())


def test_alone_no_match():
    async def go():
        st, _ = make()
        code = (await st.create(1, "A", "watchlist", 35, "en"))["code"]
        await st.start(code, 1)
        await st.swipe(code, 1, 1, True)
        assert (await st.view(code, 1))["matches"] == []         # совпадение — только от двух человек

    asyncio.run(go())
