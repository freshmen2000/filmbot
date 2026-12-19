"""Кино-итоги года: сборка данных и слайды на русском и английском (без сети и базы)."""
import asyncio

from bot.lang import LANG
from bot.reports.year import build_year, render_year

RAW = {
    "films": 42, "minutes": 5230, "avg_rating": 7.6, "critic": 0.8, "min_year": 1972, "max_year": 2026,
    "prev_films": 30, "best": {"tmdb_id": 1, "title": "Интерстеллар", "year": 2014, "genre": "фантастика",
                               "rating": 10, "poster_path": None},
    "discovery": {"tmdb_id": 2, "title": "Паприка", "rating": 9},
    "genre": {"name": "драма", "n": 14}, "actor": {"name": "Мэттью Макконахи", "n": 3},
    "countries": [{"code": "US", "n": 20}, {"code": "RU", "n": 8}, {"code": "JP", "n": 4}],
    "mood": "think", "film_list": [{"title": "Интерстеллар", "rating": 10}],
}
TOP = [{"tmdb_id": i, "title": t, "year": y, "rating": 10 - i, "poster_path": None}
       for i, (t, y) in enumerate([("Интерстеллар", 2014), ("Паприка", 2006), ("Крёстный отец", 1972),
                                   ("Сталкер", 1979), ("Унесённые призраками", 2001)])]


class Pool:
    async def fetch(self, sql, *a):
        return TOP

    async def fetchrow(self, sql, *a):
        return {"m": 3, "n": 7}


class DB:
    pool = Pool()

    async def report_data(self, *a):
        return dict(RAW)


def test_year_recap_ru_and_en(tmp_path=None):
    async def go(lang):
        token = LANG.set(lang)
        try:
            en = {"драма": "drama", "фантастика": "sci-fi"}
            r = await build_year(DB(), 1, 2026, genre_name=lambda g: en.get(g, g) if lang == "en" else g)
            slides = await render_year(r, http=None)
            return r, slides
        finally:
            LANG.reset(token)

    r, slides = asyncio.run(go("ru"))
    assert r["title_lines"][0] == "Твой 2026" and len(slides) == 4
    assert all(s[:2] == b"\xff\xd8" for s in slides)          # JPEG
    assert any(c[0] == "Самый киношный месяц" and c[1] == "Март" for c in r["cards"])
    r, slides = asyncio.run(go("en"))
    assert r["title_lines"][0] == "Your 2026" and r["delta_text"] == "12 more than in 2025"
    assert any(c[1] == "Drama" for c in r["cards"])
    if __name__ == "__main__":
        for i, s in enumerate(slides):
            open(f"/tmp/recap-en-{i}.jpg", "wb").write(s)


def test_no_films():
    class Empty(DB):
        async def report_data(self, *a):
            return {**RAW, "films": 0}
    assert asyncio.run(build_year(Empty(), 1, 2026)) is None


if __name__ == "__main__":
    test_year_recap_ru_and_en()
