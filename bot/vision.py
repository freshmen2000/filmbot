"""Клиент сервиса vision (SigLIP в LXC 120) и поиск фильма по кадрам в pgvector."""
import logging
from collections import defaultdict

import httpx

from .db import DB

log = logging.getLogger(__name__)

NEIGHBOURS = 60      # ближайших кадров на каждый присланный кадр
SURE = 0.85          # лучший кадр ≥ этого — почти наверняка тот же фильм (по оценкам 06.12: верные 0.875–0.954,
                     # уверенный промах — 0.823)
MAYBE = 0.70         # ниже — уже скорее похожая картинка, чем тот же фильм


class VisionError(Exception):
    """Сервис vision недоступен или ответил ошибкой."""


class Vision:
    def __init__(self, url: str, timeout: float = 60):
        # Сервис в домашней сети — напрямую, без прокси.
        self.client = httpx.AsyncClient(base_url=url, timeout=timeout, trust_env=False)

    async def close(self) -> None:
        await self.client.aclose()

    async def embed(self, images: list[bytes]) -> list[list[float]]:
        files = [("files", (f"{i}.jpg", data, "image/jpeg")) for i, data in enumerate(images)]
        try:
            resp = await self.client.post("/embed", files=files)
            resp.raise_for_status()
            return resp.json()["vectors"]
        except (httpx.HTTPError, KeyError, ValueError) as exc:
            log.warning("vision: %s", exc)
            raise VisionError(str(exc)) from exc


    async def faces(self, images: list[bytes]) -> list[list[dict]]:
        """Лица на каждой картинке: [{"embedding", "score", "area"}], крупные первыми. Нет модели — VisionError."""
        files = [("files", (f"{i}.jpg", data, "image/jpeg")) for i, data in enumerate(images)]
        try:
            resp = await self.client.post("/faces", files=files)
            resp.raise_for_status()
            return resp.json()["faces"]
        except (httpx.HTTPError, KeyError, ValueError) as exc:
            log.warning("vision/faces: %s", exc)
            raise VisionError(str(exc)) from exc


def to_pg(vec: list[float]) -> str:
    return "[" + ",".join(f"{x:.5f}" for x in vec) + "]"


FACE_BONUS = 0.04    # прибавка к сходству кадра для фильмов с похожим актёром (не влияет на «уверен»)


async def search_frames(db: DB, vectors: list[list[float]], limit: int = 5,
                        hints: dict[int, float] | None = None) -> list[dict]:
    """Голосование по фильмам: для каждого кадра берём лучшее совпадение с каждым фильмом, сходства суммируем.

    hints — фильмы с похожим актёром (tmdb_id → вес 0..1): их кадры сравниваются с присланным напрямую,
    даже если не попали в общие ближайшие, и получают небольшую прибавку.
    → [{"tmdb_id", "title", "year", "score" (средняя по кадрам), "best", "hits"}], лучшие первыми.
    """
    hints = hints or {}
    total: dict[int, float] = defaultdict(float)
    best: dict[int, float] = defaultdict(float)
    hits: dict[int, int] = defaultdict(int)
    async with db.pool.acquire() as conn, conn.transaction():
        await conn.execute(f"SET LOCAL hnsw.ef_search = {NEIGHBOURS * 2}")
        for vec in vectors:
            rows = await conn.fetch(
                """SELECT tmdb_id, 1 - (embedding <=> $1::text::halfvec) AS sim
                     FROM frames ORDER BY embedding <=> $1::text::halfvec LIMIT $2""",
                to_pg(vec), NEIGHBOURS)
            if hints:
                rows += await conn.fetch(
                    """SELECT tmdb_id, max(1 - (embedding <=> $1::text::halfvec)) AS sim
                         FROM frames WHERE tmdb_id = ANY($2::int[]) GROUP BY tmdb_id""",
                    to_pg(vec), list(hints))
            per_movie: dict[int, float] = {}
            for r in rows:
                per_movie[r["tmdb_id"]] = max(per_movie.get(r["tmdb_id"], 0.0), float(r["sim"]))
            for mid, sim in per_movie.items():
                total[mid] += sim + FACE_BONUS * hints.get(mid, 0.0)
                best[mid] = max(best[mid], sim)
                hits[mid] += 1
        ranked = sorted(total, key=lambda m: total[m], reverse=True)[:limit]
        if not ranked:
            return []
        meta = {r["tmdb_id"]: r for r in await conn.fetch(
            "SELECT tmdb_id, title, year FROM frame_movies WHERE tmdb_id = ANY($1::int[])", ranked)}
    n = len(vectors)
    result = [{"tmdb_id": m, "title": meta[m]["title"], "year": meta[m]["year"],
               "score": total[m] / n, "best": best[m], "hits": hits[m]} for m in ranked if m in meta]
    log.info("frames: %d кадр(ов)%s → %s", n, f", подсказка по лицам: {len(hints)} фильмов" if hints else "",
             [(r["title"], round(r["score"], 3), round(r["best"], 3), r["hits"]) for r in result])
    return result


async def index_stats(db: DB) -> tuple[int, int]:
    row = await db.pool.fetchrow("SELECT (SELECT count(*) FROM frame_movies), (SELECT count(*) FROM frames)")
    return row[0], row[1]
