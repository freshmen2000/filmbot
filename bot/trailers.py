"""Кадры из трейлеров: добирает индекс поиска по кадру сценами, которых нет среди картинок TMDB.

Запуск (на devbox, отдельный образ с yt-dlp и ffmpeg, профиль compose «tools»):
    docker compose --profile tools run --rm -d --name filmbot-trailers trailers --limit 300
    docker logs -f filmbot-trailers

Для каждого фильма: официальный трейлер и отрывок (Clip) с YouTube из данных TMDB → только видео до 480p
(без звука, ~5–10 МБ) → кадр каждые 2 секунды без заставок в начале и конце → отбрасываем тёмные и почти
одинаковые → до 30 кадров в индекс.
Видео сразу удаляется, хранятся только отпечатки кадров. Трафик идёт через xray (VPS).
Сначала обрабатываются фильмы с наименьшим числом кадров (отечественное и старое кино).
Можно прерывать: обработанные фильмы записываются в trailer_runs и пропускаются.
"""
import argparse
import asyncio
import logging
import os
import random
import shlex
import shutil
import tempfile
import time
from pathlib import Path

import httpx
from PIL import Image, ImageStat
from redis.asyncio import Redis

from .config import load_config
from .db import DB
from .tmdb import TMDB, TMDBError
from .vision import Vision, VisionError, to_pg

log = logging.getLogger("trailers")

STEP = 2.0           # секунд между кадрами
SKIP_HEAD = 4.0      # заставки студий в начале
SKIP_TAIL = 10.0     # титры и дата выхода в конце
DARK = 28            # средняя яркость ниже — тёмный кадр/затемнение, пропускаем
DUPLICATE = 0.93     # сходство выше — почти тот же кадр, пропускаем
MAX_FAILS = 6        # столько ошибок yt-dlp подряд — скорее всего, YouTube начал ограничивать, останавливаемся


def _ranked(videos: list[dict], types: tuple[str, ...], original_language: str | None) -> list[str]:
    pool = [v for v in videos if v.get("site") == "YouTube" and v.get("type") in types]
    pool.sort(key=lambda v: (v.get("type") == types[0], v.get("official", False),
                             v.get("iso_639_1") == original_language, v.get("iso_639_1") == "ru",
                             v.get("size") or 0), reverse=True)
    return [v["key"] for v in pool[:3]]


def pick_videos(videos: list[dict], original_language: str | None) -> list[list[str]]:
    """Официальные видео из TMDB: [трейлеры по убыванию качества, отрывки (Clip)]. Из каждой группы берём первое,
    которое удалось скачать (ссылки в TMDB иногда ведут на удалённые или закрытые видео)."""
    groups = [_ranked(videos, ("Trailer", "Teaser"), original_language), _ranked(videos, ("Clip",), original_language)]
    return [g for g in groups if g]


async def run(cmd: list[str], timeout: float) -> tuple[int, str]:
    proc = await asyncio.create_subprocess_exec(*cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout)
    except TimeoutError:
        proc.kill()
        return -1, "timeout"
    return proc.returncode, out.decode(errors="replace")[-500:]


UNAVAILABLE = ("private video", "video unavailable", "has been removed", "is not available", "account associated",
               "copyright", "members-only", "age-restricted", "confirm your age")
BLOCKED = ("not a bot", "http error 429", "too many requests")


async def download(key: str, workdir: Path, proxy: str | None) -> tuple[Path | None, str]:
    """→ (файл, причина): ok / unavailable (видео удалено или закрыто) / blocked (YouTube ограничивает) / error."""
    cmd = ["yt-dlp", "--no-playlist", "--quiet", "--no-warnings", "--retries", "3", "--sleep-requests", "1",
           "-f", "bv*[height<=480][ext=mp4]/bv*[height<=480]/b[height<=480]", "-o", str(workdir / "v.%(ext)s")]
    if proxy:
        cmd += ["--proxy", proxy]
    cmd += shlex.split(os.getenv("YTDLP_EXTRA_ARGS", ""))  # например, провайдер PO-токенов
    cmd.append(f"https://www.youtube.com/watch?v={key}")
    code, out = await run(cmd, 240)
    files = list(workdir.glob("v.*"))
    if code == 0 and files:
        return files[0], "ok"
    low = out.lower()
    reason = ("blocked" if any(b in low for b in BLOCKED)
              else "unavailable" if any(u in low for u in UNAVAILABLE) else "error")
    log.warning("yt-dlp %s (%s): %s", key, reason, out.strip().splitlines()[-1:] or code)
    return None, reason


async def extract(video: Path, outdir: Path) -> list[Path]:
    code, out = await run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                           str(video)], 30)
    try:
        duration = float(out.strip())
    except ValueError:
        return []
    length = duration - SKIP_HEAD - SKIP_TAIL
    if length < 10:
        return []
    await run(["ffmpeg", "-v", "error", "-ss", str(SKIP_HEAD), "-t", f"{length:.1f}", "-i", str(video),
               "-vf", f"fps=1/{STEP},scale=780:-2", "-q:v", "3", str(outdir / "f%03d.jpg")], 180)
    frames = []
    for path in sorted(outdir.glob("f*.jpg")):
        with Image.open(path) as img:
            if ImageStat.Stat(img.convert("L")).mean[0] >= DARK:
                frames.append(path)
    return frames


def dedupe(paths: list[Path], vectors: list[list[float]], limit: int) -> list[tuple[Path, list[float]]]:
    """Оставляем непохожие друг на друга кадры, равномерно по трейлеру, не больше limit."""
    kept: list[tuple[Path, list[float]]] = []
    for path, vec in zip(paths, vectors, strict=True):
        if all(sum(a * b for a, b in zip(vec, k, strict=True)) < DUPLICATE for _, k in kept):
            kept.append((path, vec))
    if len(kept) > limit:
        step = len(kept) / limit
        kept = [kept[int(i * step)] for i in range(limit)]
    return kept


async def process(film: dict, args, tmdb: TMDB, vision: Vision, db: DB, proxy: str | None) -> tuple[str, int]:
    """→ (статус, добавлено кадров). Статус: ok / no_trailer / unavailable / no_frames / download_failed / blocked."""
    videos = (await tmdb.videos(film["tmdb_id"])).get("results", [])
    details = await tmdb.movie(film["tmdb_id"])
    groups = pick_videos(videos, details.get("original_language"))
    if not groups:
        return "no_trailer", 0
    workdir = Path(tempfile.mkdtemp(prefix="trl-"))
    try:
        frames: list[Path] = []
        reasons: list[str] = []
        for keys in groups:
            for key in keys:
                sub = workdir / key
                sub.mkdir()
                video, reason = await download(key, sub, proxy)
                reasons.append(reason)
                if reason == "blocked":
                    return "blocked", 0
                if video:
                    frames += await extract(video, sub)
                    video.unlink(missing_ok=True)
                    break
        if "ok" not in reasons:
            return ("unavailable" if all(r == "unavailable" for r in reasons) else "download_failed"), 0
        if not frames:
            return "no_frames", 0
        vectors: list[list[float]] = []
        for i in range(0, len(frames), 32):
            vectors += await vision.embed([p.read_bytes() for p in frames[i:i + 32]])
        kept = dedupe(frames, vectors, args.per_film)
        async with db.pool.acquire() as conn, conn.transaction():
            await conn.executemany(
                """INSERT INTO frames (tmdb_id, path, embedding) VALUES ($1, $2, $3::text::halfvec)
                   ON CONFLICT (path) DO NOTHING""",
                [(film["tmdb_id"], f"yt:{p.parent.name}:{p.stem}", to_pg(v)) for p, v in kept])
            await conn.execute(
                "UPDATE frame_movies SET frames = (SELECT count(*) FROM frames WHERE tmdb_id = $1) WHERE tmdb_id = $1",
                film["tmdb_id"])
        return "ok", len(kept)
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


async def main() -> None:
    parser = argparse.ArgumentParser(description="Кадры из трейлеров YouTube для поиска по кадру")
    parser.add_argument("--limit", type=int, default=300, help="сколько фильмов обработать за запуск")
    parser.add_argument("--per-film", type=int, default=30, help="максимум новых кадров на фильм")
    parser.add_argument("--pause", type=float, nargs=2, default=(15, 30), metavar=("ОТ", "ДО"),
                        help="пауза между фильмами, секунд (YouTube не любит частые запросы)")
    parser.add_argument("--max-frames", type=int, default=12,
                        help="брать фильмы, у которых сейчас не больше стольких кадров")
    args = parser.parse_args()

    cfg = load_config()
    logging.basicConfig(level=cfg.log_level, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    if not cfg.vision_url:
        raise SystemExit("Не задан VISION_URL")
    try:
        httpx.get(cfg.vision_url.rstrip("/") + "/health", timeout=10, trust_env=False).raise_for_status()
    except httpx.HTTPError as exc:
        raise SystemExit(f"Сервис vision не отвечает: {exc}") from exc

    redis = Redis.from_url(cfg.redis_url, decode_responses=True)
    db = await DB.connect(cfg.database_url)
    tmdb = TMDB(cfg.tmdb_token, cfg.proxy_url, redis)
    vision = Vision(cfg.vision_url)
    try:
        films = [dict(r) for r in await db.pool.fetch(
            """SELECT m.tmdb_id, m.title, m.frames FROM frame_movies m
                WHERE m.frames <= $1 AND NOT EXISTS (SELECT 1 FROM trailer_runs t WHERE t.tmdb_id = m.tmdb_id)
                ORDER BY m.frames, m.tmdb_id LIMIT $2""",
            args.max_frames, args.limit)]
        log.info("Фильмов к обработке: %d (с ≤%d кадрами)", len(films), args.max_frames)
        started, added, fails = time.monotonic(), 0, 0
        stats: dict[str, int] = {}
        for i, film in enumerate(films, 1):
            try:
                status, count = await process(film, args, tmdb, vision, db, cfg.proxy_url)
            except (TMDBError, VisionError) as exc:
                log.warning("%s: %s", film["title"], exc)
                continue
            stats[status] = stats.get(status, 0) + 1
            added += count
            if status == "blocked":
                log.error("YouTube просит подтвердить, что мы не бот (или 429). Останавливаюсь: повторите через "
                          "несколько часов или включите провайдер PO-токенов (см. README).")
                break
            fails = fails + 1 if status == "download_failed" else 0
            if status != "download_failed":
                await db.pool.execute(
                    "INSERT INTO trailer_runs (tmdb_id, status, frames) VALUES ($1, $2, $3) "
                    "ON CONFLICT (tmdb_id) DO UPDATE SET status = EXCLUDED.status, frames = EXCLUDED.frames, "
                    "processed_at = now()", film["tmdb_id"], status, count)
            log.info("%d/%d %s: %s, +%d кадров (было %d)", i, len(films), film["title"], status, count, film["frames"])
            if fails >= MAX_FAILS:
                log.error("%d ошибок скачивания подряд — похоже, YouTube ограничивает. Останавливаюсь, "
                          "повторите позже.", fails)
                break
            await asyncio.sleep(random.uniform(*args.pause))  # не частим запросами к YouTube
        log.info("Готово за %.0f мин: +%d кадров, %s", (time.monotonic() - started) / 60, added, stats)
    finally:
        await vision.close()
        await tmdb.close()
        await db.close()
        await redis.aclose()


if __name__ == "__main__":
    asyncio.run(main())
