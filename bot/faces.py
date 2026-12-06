"""Подсказка по лицам для поиска по кадру.

Лицо в присланном кадре сравнивается с портретами актёров из TMDB. Результат — не имя (пользователю его
не показываем), а список фильмов с похожим актёром, которые поиск по кадру проверит внимательнее.
Лица пользователей нигде не сохраняются.
"""
import logging

from .db import DB
from .vision import to_pg

log = logging.getLogger(__name__)

FACE_MATCH = 0.42      # косинусное сходство ArcFace, начиная с которого считаем «похож на этого актёра»
FACE_STRONG = 0.65     # с этого сходства — полный вес подсказки
MAX_FILMS = 40


async def face_hints(db: DB, faces_per_image: list[list[dict]]) -> dict[int, float]:
    """→ {tmdb_id: вес 0..1} фильмов, где играет актёр, похожий на лицо в кадре."""
    persons: dict[int, float] = {}
    async with db.pool.acquire() as conn:
        for faces in faces_per_image:
            for face in faces[:2]:  # два крупнейших лица кадра
                rows = await conn.fetch(
                    """SELECT person_id, 1 - (embedding <=> $1::text::halfvec) AS sim
                         FROM actor_faces ORDER BY embedding <=> $1::text::halfvec LIMIT 8""",
                    to_pg(face["embedding"]))
                best: dict[int, float] = {}
                for r in rows:
                    best[r["person_id"]] = max(best.get(r["person_id"], 0.0), float(r["sim"]))
                for pid, sim in sorted(best.items(), key=lambda x: -x[1])[:2]:
                    if sim >= FACE_MATCH:
                        persons[pid] = max(persons.get(pid, 0.0), sim)
        if not persons:
            return {}
        rows = await conn.fetch(
            "SELECT tmdb_id, person_id FROM movie_cast WHERE person_id = ANY($1::int[])", list(persons))
    films: dict[int, float] = {}
    for r in rows:
        sim = persons[r["person_id"]]
        weight = min(1.0, max(0.3, (sim - FACE_MATCH) / (FACE_STRONG - FACE_MATCH)))
        films[r["tmdb_id"]] = max(films.get(r["tmdb_id"], 0.0), weight)
    top = dict(sorted(films.items(), key=lambda x: -x[1])[:MAX_FILMS])
    log.info("faces: %d лиц → %d актёров (%s) → %d фильмов", sum(len(f[:2]) for f in faces_per_image),
             len(persons), ", ".join(f"{p}:{s:.2f}" for p, s in persons.items()), len(top))
    return top
