"""Индекс лиц актёров для подсказки в поиске по кадру.

Запуск (на devbox, в фоне):
    docker compose run -d --name filmbot-faces bot python -m bot.faces_indexer
    docker logs -f filmbot-faces

1) Для каждого фильма из индекса кадров записывает главных актёров (movie_cast).
2) Для каждого актёра берёт до 2 портретов из TMDB, находит лицо и сохраняет его отпечаток (actor_faces).
Только публичные портреты актёров из TMDB. Можно прерывать — обработанное пропускается.
"""
import argparse
import asyncio
import logging
import time

import httpx
from redis.asyncio import Redis

from .config import load_config
from .db import DB
from .tmdb import TMDB, TMDBError
from .vision import Vision, VisionError, to_pg

PORTRAIT_BASE = "https://image.tmdb.org/t/p/h632"
log = logging.getLogger("faces")


async def fill_cast(db: DB, tmdb: TMDB, top_cast: int, concurrency: int) -> None:
    todo = [r["tmdb_id"] for r in await db.pool.fetch(
        """SELECT m.tmdb_id FROM frame_movies m
            WHERE NOT EXISTS (SELECT 1 FROM movie_cast c WHERE c.tmdb_id = m.tmdb_id)""")]
    log.info("Актёрский состав: фильмов без данных — %d", len(todo))
    sem = asyncio.Semaphore(concurrency)
    done = 0

    async def one(mid: int) -> None:
        nonlocal done
        async with sem:
            try:
                cast = (await tmdb.movie(mid)).get("credits", {}).get("cast", [])
            except TMDBError as exc:
                log.warning("фильм %s: %s", mid, exc)
                return
            rows = [(mid, c["id"], i) for i, c in enumerate(cast[:top_cast])]
            if rows:
                await db.pool.executemany(
                    "INSERT INTO movie_cast (tmdb_id, person_id, ord) VALUES ($1, $2, $3) ON CONFLICT DO NOTHING", rows)
            done += 1
            if done % 500 == 0:
                log.info("состав: %d/%d", done, len(todo))

    await asyncio.gather(*(one(m) for m in todo))


async def fill_faces(db: DB, tmdb: TMDB, http: httpx.AsyncClient, vision: Vision, photos: int,
                     concurrency: int) -> None:
    people = [r["person_id"] for r in await db.pool.fetch(
        """SELECT DISTINCT c.person_id FROM movie_cast c
            WHERE NOT EXISTS (SELECT 1 FROM actor_runs r WHERE r.person_id = c.person_id)""")]
    log.info("Портреты: актёров к обработке — %d", len(people))
    sem = asyncio.Semaphore(concurrency)
    started, done, saved, failed = time.monotonic(), 0, 0, 0

    async def one(pid: int) -> None:
        nonlocal done, saved, failed
        async with sem:
            try:
                profiles = (await tmdb.person_images(pid)).get("profiles", [])
                profiles.sort(key=lambda p: (p.get("vote_count") or 0, p.get("vote_average") or 0), reverse=True)
                paths, images = [], []
                for p in profiles[:photos]:
                    try:
                        resp = await http.get(PORTRAIT_BASE + p["file_path"])
                        resp.raise_for_status()
                        paths.append(p["file_path"])
                        images.append(resp.content)
                    except httpx.HTTPError:
                        continue
                rows = []
                if images:
                    for path, faces in zip(paths, await vision.faces(images), strict=True):
                        if faces and faces[0]["score"] >= 0.7:  # на портрете — одно крупное лицо
                            rows.append((pid, path, to_pg(faces[0]["embedding"])))
                async with db.pool.acquire() as conn, conn.transaction():
                    if rows:
                        await conn.executemany(
                            """INSERT INTO actor_faces (person_id, path, embedding) VALUES ($1, $2, $3::text::halfvec)
                               ON CONFLICT (path) DO NOTHING""", rows)
                    await conn.execute(
                        "INSERT INTO actor_runs (person_id, faces) VALUES ($1, $2) ON CONFLICT (person_id) DO NOTHING",
                        pid, len(rows))
                saved += len(rows)
            except (TMDBError, VisionError) as exc:
                failed += 1
                log.warning("актёр %s: %s", pid, exc)
            done += 1
            if done % 200 == 0 or done == len(people):
                rate = done / max(time.monotonic() - started, 1)
                log.info("портреты: %d/%d · лиц %d · ошибок %d · осталось ~%.0f мин", done, len(people), saved,
                         failed, (len(people) - done) / rate / 60 if rate else 0)

    await asyncio.gather(*(one(p) for p in people))


async def main() -> None:
    parser = argparse.ArgumentParser(description="Индекс лиц актёров (портреты TMDB) для поиска по кадру")
    parser.add_argument("--top-cast", type=int, default=6, help="сколько первых актёров фильма брать")
    parser.add_argument("--photos", type=int, default=2, help="портретов на актёра")
    parser.add_argument("--concurrency", type=int, default=6)
    args = parser.parse_args()

    cfg = load_config()
    logging.basicConfig(level=cfg.log_level, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    if not cfg.vision_url:
        raise SystemExit("Не задан VISION_URL")
    try:
        health = httpx.get(cfg.vision_url.rstrip("/") + "/health", timeout=10, trust_env=False).json()
    except (httpx.HTTPError, ValueError) as exc:
        raise SystemExit(f"Сервис vision не отвечает: {exc}") from exc
    if not health.get("faces"):
        raise SystemExit("В сервисе vision не загружена модель лиц: pct exec 120 -- journalctl -u vision -n 30")

    redis = Redis.from_url(cfg.redis_url, decode_responses=True)
    db = await DB.connect(cfg.database_url)
    tmdb = TMDB(cfg.tmdb_token, cfg.proxy_url, redis)
    http = httpx.AsyncClient(proxy=cfg.proxy_url, timeout=30)
    vision = Vision(cfg.vision_url)
    try:
        await fill_cast(db, tmdb, args.top_cast, args.concurrency)
        await fill_faces(db, tmdb, http, vision, args.photos, args.concurrency)
        row = await db.pool.fetchrow("SELECT count(DISTINCT person_id), count(*) FROM actor_faces")
        log.info("Готово: актёров с лицом %d, отпечатков %d", row[0], row[1])
    finally:
        await vision.close()
        await http.aclose()
        await tmdb.close()
        await db.close()
        await redis.aclose()


if __name__ == "__main__":
    asyncio.run(main())
