"""Индексатор кадров для поиска по кадру.

Запуск (на devbox, в фоне):
    docker compose run -d --name filmbot-indexer bot python -m bot.indexer --films 5000 --per-film 10
    docker logs -f filmbot-indexer

Берёт самые известные фильмы TMDB (по числу оценок) и отечественное кино, скачивает кадры без надписей
(через xray, как и весь трафик к TMDB), считает отпечатки в сервисе vision и складывает в pgvector.
Можно прерывать и запускать снова: уже проиндексированные фильмы пропускаются.
"""
import argparse
import asyncio
import logging
import time
from datetime import date, timedelta

import httpx
from redis.asyncio import Redis

from .config import load_config
from .db import DB
from .tmdb import TMDB, TMDBError
from .vision import Vision, VisionError, to_pg

FRAME_BASE = "https://image.tmdb.org/t/p/w780"
log = logging.getLogger("indexer")


async def collect_films(tmdb: TMDB, total: int) -> list[dict]:
    """Список фильмов для индекса: ~90% мировые по числу оценок, ~10% российские и советские."""
    films: dict[int, dict] = {}
    plans = [
        ({"sort_by": "vote_count.desc", "vote_count.gte": 30, "with_origin_country": "RU|SU"}, total // 10),
        ({"sort_by": "vote_count.desc", "vote_count.gte": 100}, total),
    ]
    for params, want in plans:
        added, page = 0, 1
        while added < want and len(films) < total and page <= 500:
            data = await tmdb.discover({**params, "include_adult": "false"}, page)
            results = data.get("results", [])
            if not results:
                break
            for m in results:
                if m["id"] not in films and m.get("title"):
                    year = (m.get("release_date") or "")[:4]
                    films[m["id"]] = {"id": m["id"], "title": m["title"],
                                      "year": int(year) if year.isdigit() else None}
                    added += 1
            page += 1
    return list(films.values())[:total]


async def collect_fresh(tmdb: TMDB, total: int, days: int = 730) -> list[dict]:
    """Новинки за последние ~2 года по популярности: у них ещё мало оценок, и в общий список они не попадают."""
    today = date.today()
    params = {"sort_by": "popularity.desc", "vote_count.gte": 5, "include_adult": "false",
              "primary_release_date.gte": (today - timedelta(days=days)).isoformat(),
              "primary_release_date.lte": today.isoformat()}
    films: dict[int, dict] = {}
    page = 1
    while len(films) < total and page <= 500:
        results = (await tmdb.discover(params, page)).get("results", [])
        if not results:
            break
        for m in results:
            if m.get("title") and m["id"] not in films:
                year = (m.get("release_date") or "")[:4]
                films[m["id"]] = {"id": m["id"], "title": m["title"], "year": int(year) if year.isdigit() else None}
        page += 1
    return list(films.values())[:total]


async def frame_paths(tmdb: TMDB, movie_id: int, per_film: int) -> list[str]:
    backdrops = (await tmdb.images(movie_id)).get("backdrops", [])
    textless = [b for b in backdrops if not b.get("iso_639_1") and b.get("file_path")]
    textless.sort(key=lambda b: (b.get("vote_count") or 0, b.get("vote_average") or 0), reverse=True)
    return [b["file_path"] for b in textless[:per_film]]


async def index_film(film: dict, per_film: int, tmdb: TMDB, http: httpx.AsyncClient, vision: Vision,
                     db: DB) -> int:
    paths = await frame_paths(tmdb, film["id"], per_film)
    images: list[tuple[str, bytes]] = []
    for path in paths:
        try:
            resp = await http.get(FRAME_BASE + path)
            resp.raise_for_status()
            images.append((path, resp.content))
        except httpx.HTTPError as exc:
            log.debug("кадр %s: %s", path, exc)
    vectors = await vision.embed([data for _, data in images]) if images else []
    async with db.pool.acquire() as conn, conn.transaction():
        await conn.execute(
            """INSERT INTO frame_movies (tmdb_id, title, year, frames) VALUES ($1, $2, $3, $4)
               ON CONFLICT (tmdb_id) DO UPDATE SET frames = EXCLUDED.frames, indexed_at = now()""",
            film["id"], film["title"], film["year"], len(vectors))
        await conn.executemany(
            """INSERT INTO frames (tmdb_id, path, embedding) VALUES ($1, $2, $3::text::halfvec)
               ON CONFLICT (path) DO NOTHING""",
            [(film["id"], path, to_pg(vec)) for (path, _), vec in zip(images, vectors, strict=True)])
    return len(vectors)


async def main() -> None:
    parser = argparse.ArgumentParser(description="Индексация кадров TMDB для поиска по кадру")
    parser.add_argument("--films", type=int, default=5000, help="сколько фильмов в индексе (всего)")
    parser.add_argument("--fresh", type=int, default=0,
                        help="вместо общего списка — столько новинок за 2 года (для еженедельного обновления)")
    parser.add_argument("--per-film", type=int, default=10, help="кадров на фильм")
    parser.add_argument("--concurrency", type=int, default=6, help="фильмов одновременно")
    args = parser.parse_args()

    cfg = load_config()
    logging.basicConfig(level=cfg.log_level, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # не писать строку на каждый скачанный кадр
    if not cfg.vision_url:
        raise SystemExit("Не задан VISION_URL")
    try:  # без сервиса vision индексировать бессмысленно — проверяем до старта
        health = httpx.get(cfg.vision_url.rstrip("/") + "/health", timeout=10, trust_env=False).json()
        log.info("vision: %s, размерность %s, %s", health["model"], health["dim"], health["device"])
    except (httpx.HTTPError, ValueError, KeyError) as exc:
        raise SystemExit(f"Сервис vision ({cfg.vision_url}) не отвечает: {exc}. "
                         "Проверьте: pct exec 120 -- journalctl -u vision -n 20") from exc
    redis = Redis.from_url(cfg.redis_url, decode_responses=True)
    db = await DB.connect(cfg.database_url)
    tmdb = TMDB(cfg.tmdb_token, cfg.proxy_url, redis)
    http = httpx.AsyncClient(proxy=cfg.proxy_url, timeout=30)
    vision = Vision(cfg.vision_url)
    try:
        films = await collect_fresh(tmdb, args.fresh) if args.fresh else await collect_films(tmdb, args.films)
        done_ids = {r["tmdb_id"] for r in await db.pool.fetch("SELECT tmdb_id FROM frame_movies")}
        todo = [f for f in films if f["id"] not in done_ids]
        log.info("Фильмов в списке: %d, уже в индексе: %d, осталось: %d", len(films), len(films) - len(todo),
                 len(todo))
        sem = asyncio.Semaphore(args.concurrency)
        started, done, frames, failed = time.monotonic(), 0, 0, 0

        async def worker(film: dict) -> None:
            nonlocal done, frames, failed
            async with sem:
                try:
                    frames += await index_film(film, args.per_film, tmdb, http, vision, db)
                except (TMDBError, VisionError) as exc:
                    failed += 1
                    log.warning("%s (%s): %s", film["title"], film["id"], exc)
                done += 1
                if done % 50 == 0 or done == len(todo):
                    rate = done / max(time.monotonic() - started, 1)
                    eta = (len(todo) - done) / rate / 60 if rate else 0
                    log.info("%d/%d фильмов · кадров %d · ошибок %d · %.1f фильм/с · осталось ~%.0f мин",
                             done, len(todo), frames, failed, rate, eta)

        await asyncio.gather(*(worker(f) for f in todo))
        log.info("Готово: +%d кадров за %.0f мин", frames, (time.monotonic() - started) / 60)
    finally:
        await vision.close()
        await http.aclose()
        await tmdb.close()
        await db.close()
        await redis.aclose()


if __name__ == "__main__":
    asyncio.run(main())
