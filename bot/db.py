import asyncio
import json
import logging
from pathlib import Path

import asyncpg

log = logging.getLogger(__name__)

PAGE_SIZE = 5


class DB:
    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool

    @classmethod
    async def connect(cls, dsn: str, attempts: int = 10) -> "DB":
        for attempt in range(1, attempts + 1):
            try:
                pool = await asyncpg.create_pool(dsn, min_size=1, max_size=10)
                break
            except (OSError, asyncpg.PostgresError) as exc:
                if attempt == attempts:
                    raise
                log.warning("PostgreSQL недоступен (%s), попытка %s/%s", exc, attempt, attempts)
                await asyncio.sleep(3)
        db = cls(pool)
        await db.migrate()
        return db

    async def migrate(self) -> None:
        schema = (Path(__file__).parent / "schema.sql").read_text(encoding="utf-8")
        async with self.pool.acquire() as conn:
            await conn.execute(schema)

    async def close(self) -> None:
        await self.pool.close()

    # --- пользователи ---------------------------------------------------

    async def upsert_user(self, user_id: int, username: str | None, first_name: str | None,
                          language: str | None) -> None:
        await self.pool.execute(
            """
            INSERT INTO users (id, username, first_name, language)
            VALUES ($1, $2, $3, $4)
            ON CONFLICT (id) DO UPDATE
               SET username = EXCLUDED.username, first_name = EXCLUDED.first_name,
                   language = EXCLUDED.language, active = TRUE, last_seen = now()
            """,
            user_id, username, first_name, language,
        )

    # --- фильмы -----------------------------------------------------------

    async def upsert_snapshot(self, s: dict) -> None:
        await self.pool.execute(
            """
            INSERT INTO movie_snapshots (tmdb_id, title, original_title, year, runtime, genre_ids,
                genre_names, countries, director, cast_names, cast_ids, vote_average, vote_count,
                poster_path, updated_at)
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14, now())
            ON CONFLICT (tmdb_id) DO UPDATE SET
                title = EXCLUDED.title, original_title = EXCLUDED.original_title,
                year = EXCLUDED.year, runtime = EXCLUDED.runtime, genre_ids = EXCLUDED.genre_ids,
                genre_names = EXCLUDED.genre_names, countries = EXCLUDED.countries,
                director = EXCLUDED.director, cast_names = EXCLUDED.cast_names,
                cast_ids = EXCLUDED.cast_ids, vote_average = EXCLUDED.vote_average,
                vote_count = EXCLUDED.vote_count, poster_path = EXCLUDED.poster_path, updated_at = now()
            """,
            s["tmdb_id"], s["title"], s["original_title"], s["year"], s["runtime"], s["genre_ids"],
            s["genre_names"], s["countries"], s["director"], s["cast_names"], s["cast_ids"],
            s["vote_average"], s["vote_count"], s["poster_path"],
        )

    async def get_status(self, user_id: int, tmdb_id: int) -> dict | None:
        row = await self.pool.fetchrow(
            "SELECT status, rating, review FROM user_movies WHERE user_id = $1 AND tmdb_id = $2",
            user_id, tmdb_id,
        )
        return dict(row) if row else None

    async def add_want(self, user_id: int, tmdb_id: int) -> None:
        # Если фильм уже просмотрен, статус не понижаем.
        await self.pool.execute(
            """
            INSERT INTO user_movies (user_id, tmdb_id, status) VALUES ($1, $2, 'want')
            ON CONFLICT (user_id, tmdb_id) DO NOTHING
            """,
            user_id, tmdb_id,
        )

    async def set_rating(self, user_id: int, tmdb_id: int, rating: int) -> None:
        await self.pool.execute(
            """
            INSERT INTO user_movies (user_id, tmdb_id, status, rating, watched_at)
            VALUES ($1, $2, 'watched', $3, now())
            ON CONFLICT (user_id, tmdb_id) DO UPDATE
               SET status = 'watched', rating = EXCLUDED.rating,
                   watched_at = COALESCE(user_movies.watched_at, now())
            """,
            user_id, tmdb_id, rating,
        )

    async def set_review(self, user_id: int, tmdb_id: int, review: str) -> None:
        await self.pool.execute(
            "UPDATE user_movies SET review = $3 WHERE user_id = $1 AND tmdb_id = $2",
            user_id, tmdb_id, review,
        )

    async def add_taste(self, user_id: int, tmdb_id: int, rating: int | None) -> bool:
        """Оценка из онбординга или импорта: без watched_at, чтобы не попасть в итоги месяца.
        Существующую запись не трогает. Возвращает True, если фильм добавлен."""
        result = await self.pool.execute(
            """
            INSERT INTO user_movies (user_id, tmdb_id, status, rating) VALUES ($1, $2, 'watched', $3)
            ON CONFLICT (user_id, tmdb_id) DO NOTHING
            """,
            user_id, tmdb_id, rating,
        )
        return result.endswith("1")

    async def top_rated_ids(self, user_id: int, limit: int = 5) -> list[int]:
        rows = await self.pool.fetch(
            """SELECT tmdb_id FROM user_movies
                WHERE user_id = $1 AND status = 'watched' AND rating >= 8
                ORDER BY rating DESC, COALESCE(watched_at, added_at) DESC LIMIT $2""",
            user_id, limit)
        return [r["tmdb_id"] for r in rows]

    async def remove(self, user_id: int, tmdb_id: int) -> None:
        await self.pool.execute(
            "DELETE FROM user_movies WHERE user_id = $1 AND tmdb_id = $2", user_id, tmdb_id,
        )

    async def library_ids(self, user_id: int) -> set[int]:
        rows = await self.pool.fetch("SELECT tmdb_id FROM user_movies WHERE user_id = $1", user_id)
        return {r["tmdb_id"] for r in rows}

    async def library_counts(self, user_id: int) -> dict[str, int]:
        rows = await self.pool.fetch(
            "SELECT status, count(*) AS n FROM user_movies WHERE user_id = $1 GROUP BY status", user_id,
        )
        counts = {"want": 0, "watched": 0}
        counts.update({r["status"]: r["n"] for r in rows})
        return counts

    async def library_page(self, user_id: int, status: str, page: int) -> list[dict]:
        order = "um.watched_at DESC NULLS LAST" if status == "watched" else "um.added_at DESC"
        rows = await self.pool.fetch(
            f"""
            SELECT um.tmdb_id, um.rating, s.title, s.year
              FROM user_movies um JOIN movie_snapshots s USING (tmdb_id)
             WHERE um.user_id = $1 AND um.status = $2
             ORDER BY {order}
             LIMIT $3 OFFSET $4
            """,
            user_id, status, PAGE_SIZE, page * PAGE_SIZE,
        )
        return [dict(r) for r in rows]

    async def stats(self, user_id: int) -> dict:
        row = await self.pool.fetchrow(
            """
            SELECT count(*) AS films, COALESCE(sum(s.runtime), 0) AS minutes,
                   avg(um.rating) AS avg_rating
              FROM user_movies um JOIN movie_snapshots s USING (tmdb_id)
             WHERE um.user_id = $1 AND um.status = 'watched'
            """,
            user_id,
        )
        genre = await self.pool.fetchval(
            """
            SELECT g FROM user_movies um JOIN movie_snapshots s USING (tmdb_id),
                   unnest(s.genre_names) AS g
             WHERE um.user_id = $1 AND um.status = 'watched'
             GROUP BY g ORDER BY count(*) DESC LIMIT 1
            """,
            user_id,
        )
        best = await self.pool.fetchrow(
            """
            SELECT s.title, um.rating FROM user_movies um JOIN movie_snapshots s USING (tmdb_id)
             WHERE um.user_id = $1 AND um.status = 'watched' AND um.rating IS NOT NULL
             ORDER BY um.rating DESC, um.watched_at DESC LIMIT 1
            """,
            user_id,
        )
        return {**dict(row), "top_genre": genre, "best": dict(best) if best else None}

    # --- Кино-итоги ----------------------------------------------------------

    async def report_data(self, user_id: int, start, end, prev_start) -> dict:
        """Сырые данные для итогов за период [start, end). Даты — aware datetime."""
        base = """
            FROM user_movies um JOIN movie_snapshots s USING (tmdb_id)
           WHERE um.user_id = $1 AND um.status = 'watched' AND um.watched_at >= $2 AND um.watched_at < $3
        """
        async with self.pool.acquire() as c:
            main = await c.fetchrow(
                f"""SELECT count(*) AS films, COALESCE(sum(s.runtime), 0) AS minutes,
                           avg(um.rating) AS avg_rating,
                           avg(um.rating - s.vote_average) FILTER (WHERE s.vote_count > 50) AS critic,
                           min(s.year) AS min_year, max(s.year) AS max_year {base}""",
                user_id, start, end)
            prev = await c.fetchval(
                f"SELECT count(*) {base}", user_id, prev_start, start)
            best = await c.fetchrow(
                f"""SELECT s.tmdb_id, s.title, s.year, s.genre_names[1] AS genre, um.rating, s.poster_path
                    {base} AND um.rating IS NOT NULL
                    ORDER BY um.rating DESC, um.watched_at DESC LIMIT 1""",
                user_id, start, end)
            discovery = await c.fetchrow(
                f"""SELECT s.tmdb_id, s.title, um.rating {base}
                    AND um.rating >= 8 AND s.vote_count < 3000
                    ORDER BY s.vote_count ASC LIMIT 1""",
                user_id, start, end)
            genre = await c.fetchrow(
                f"""SELECT g AS name, count(*) AS n {base.replace('JOIN movie_snapshots s USING (tmdb_id)',
                    'JOIN movie_snapshots s USING (tmdb_id), unnest(s.genre_names) AS g')}
                    GROUP BY g ORDER BY n DESC LIMIT 1""",
                user_id, start, end)
            actor = await c.fetchrow(
                f"""SELECT a AS name, count(*) AS n {base.replace('JOIN movie_snapshots s USING (tmdb_id)',
                    'JOIN movie_snapshots s USING (tmdb_id), unnest(s.cast_names) AS a')}
                    GROUP BY a HAVING count(*) >= 2 ORDER BY n DESC LIMIT 1""",
                user_id, start, end)
            countries = await c.fetch(
                f"""SELECT co AS code, count(*) AS n {base.replace('JOIN movie_snapshots s USING (tmdb_id)',
                    'JOIN movie_snapshots s USING (tmdb_id), unnest(s.countries) AS co')}
                    GROUP BY co ORDER BY n DESC""",
                user_id, start, end)
            mood = await c.fetchval(
                """SELECT mode() WITHIN GROUP (ORDER BY mood) FROM mood_answers
                    WHERE user_id = $1 AND created_at >= $2 AND created_at < $3 AND mood IS NOT NULL""",
                user_id, start, end)
            films = await c.fetch(
                f"SELECT s.title, um.rating {base} ORDER BY um.watched_at", user_id, start, end)
        return {
            **dict(main), "prev_films": prev, "best": dict(best) if best else None,
            "discovery": dict(discovery) if discovery else None,
            "genre": dict(genre) if genre else None, "actor": dict(actor) if actor else None,
            "countries": [dict(r) for r in countries], "mood": mood, "film_list": [dict(r) for r in films],
        }

    async def report_candidates(self) -> list[dict]:
        rows = await self.pool.fetch(
            """SELECT u.id, u.timezone, u.created_at,
                      EXISTS (SELECT 1 FROM user_movies um WHERE um.user_id = u.id) AS has_library
                 FROM users u WHERE u.active AND u.reports_enabled""")
        return [dict(r) for r in rows]

    async def report_sent(self, user_id: int, period: str) -> bool:
        return bool(await self.pool.fetchval(
            "SELECT sent_at IS NOT NULL FROM reports WHERE user_id = $1 AND period = $2", user_id, period))

    async def mark_report_sent(self, user_id: int, period: str, file_ids: list[str]) -> None:
        await self.pool.execute(
            """INSERT INTO reports (user_id, period, sent_at, file_ids) VALUES ($1, $2, now(), $3)
               ON CONFLICT (user_id, period) DO UPDATE SET sent_at = now(), file_ids = EXCLUDED.file_ids""",
            user_id, period, file_ids)

    async def deactivate_user(self, user_id: int) -> None:
        await self.pool.execute("UPDATE users SET active = FALSE WHERE id = $1", user_id)

    async def user_settings(self, user_id: int) -> dict:
        row = await self.pool.fetchrow("SELECT reports_enabled, timezone FROM users WHERE id = $1", user_id)
        return dict(row) if row else {"reports_enabled": True, "timezone": "Europe/Moscow"}

    async def toggle_reports(self, user_id: int) -> bool:
        return await self.pool.fetchval(
            "UPDATE users SET reports_enabled = NOT reports_enabled WHERE id = $1 RETURNING reports_enabled",
            user_id)

    async def save_mood_answers(self, user_id: int, answers: dict) -> None:
        await self.pool.execute(
            """
            INSERT INTO mood_answers (user_id, mood, company, duration, era, excludes)
            VALUES ($1, $2, $3, $4, $5, $6)
            """,
            user_id, answers.get("mood"), answers.get("company"), answers.get("time"),
            answers.get("era"), answers.get("excl", []),
        )

    # --- КиноКвиз ---------------------------------------------------------
    # quiz_games: одна игра (беседа, соло или дуэль); quiz_scores: очки каждого участника в игре.

    async def quiz_start(self, chat_id: int, mode: str) -> int:
        return await self.pool.fetchval(
            "INSERT INTO quiz_games (chat_id, mode) VALUES ($1, $2) RETURNING id", chat_id, mode)

    async def quiz_finish(self, game_id: int, results: list[tuple[int, int, int]]) -> None:
        """results: (user_id, points, correct). Места считаются по очкам (одинаковые очки — одно место)."""
        ordered = sorted(results, key=lambda r: -r[1])
        places, place, prev = [], 0, None
        for i, (_, points, _) in enumerate(ordered):
            if points != prev:
                place, prev = i + 1, points
            places.append(place)
        async with self.pool.acquire() as conn, conn.transaction():
            await conn.executemany(
                """INSERT INTO quiz_scores (game_id, user_id, points, correct, place) VALUES ($1, $2, $3, $4, $5)
                   ON CONFLICT (game_id, user_id) DO UPDATE
                      SET points = EXCLUDED.points, correct = EXCLUDED.correct, place = EXCLUDED.place""",
                [(game_id, uid, pts, cor, pl) for (uid, pts, cor), pl in zip(ordered, places, strict=True)])
            await conn.execute("UPDATE quiz_games SET finished_at = now() WHERE id = $1", game_id)

    async def quiz_chat_top(self, chat_id: int, limit: int = 10) -> list[dict]:
        rows = await self.pool.fetch(
            """SELECT s.user_id, COALESCE(u.first_name, 'Игрок') AS name, SUM(s.points) AS points,
                      COUNT(*) AS games, COUNT(*) FILTER (WHERE s.place = 1) AS wins
                 FROM quiz_scores s JOIN quiz_games g ON g.id = s.game_id
                 LEFT JOIN users u ON u.id = s.user_id
                WHERE g.chat_id = $1 AND g.mode = 'group'
                GROUP BY s.user_id, u.first_name
                ORDER BY points DESC, wins DESC LIMIT $2""",
            chat_id, limit)
        return [dict(r) for r in rows]

    async def quiz_solo_stats(self, user_id: int) -> dict:
        row = await self.pool.fetchrow(
            """SELECT COUNT(*) AS games, COALESCE(MAX(s.correct), 0) AS best, COALESCE(SUM(s.correct), 0) AS total
                 FROM quiz_scores s JOIN quiz_games g ON g.id = s.game_id
                WHERE g.mode = 'solo' AND s.user_id = $1""",
            user_id)
        return dict(row)

    async def quiz_duel_stats(self, user_id: int) -> dict:
        row = await self.pool.fetchrow(
            """SELECT COUNT(*) FILTER (WHERE s.place = 1 AND o.place = 2) AS wins,
                      COUNT(*) FILTER (WHERE s.place = 2) AS losses,
                      COUNT(*) FILTER (WHERE s.place = 1 AND o.place = 1) AS draws
                 FROM quiz_scores s JOIN quiz_games g ON g.id = s.game_id
                 JOIN quiz_scores o ON o.game_id = s.game_id AND o.user_id <> s.user_id
                WHERE g.mode = 'duel' AND s.user_id = $1""",
            user_id)
        return dict(row)

    # --- поиск по кадру: обратная связь ---------------------------------------

    async def frame_feedback_add(self, user_id: int, verdict: str, search: dict) -> None:
        found = search["found"]
        await self.pool.execute(
            """INSERT INTO frame_feedback (user_id, verdict, frames_count, sure, top_tmdb_id, top_score, top_best,
                                           second_score, candidates)
               VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9::jsonb)""",
            user_id, verdict, search["n"], search["sure"], found[0]["tmdb_id"], found[0]["score"], found[0]["best"],
            found[1]["score"] if len(found) > 1 else None, json.dumps(found, ensure_ascii=False))

    async def frame_feedback_stats(self) -> list[dict]:
        rows = await self.pool.fetch(
            """SELECT verdict, sure, COUNT(*) AS n, AVG(top_score) AS score, AVG(top_best) AS best,
                      AVG(top_score - COALESCE(second_score, 0)) AS margin
                 FROM frame_feedback GROUP BY verdict, sure ORDER BY sure DESC, verdict""")
        return [dict(r) for r in rows]

    async def quiz_team_results(self, game_id: int, teams: list[tuple[int, str, int, list[int]]]) -> None:
        await self.pool.executemany(
            """INSERT INTO quiz_team_results (game_id, team_no, name, points, members) VALUES ($1, $2, $3, $4, $5)
               ON CONFLICT (game_id, team_no) DO UPDATE SET points = EXCLUDED.points""",
            [(game_id, no, name, pts, members) for no, name, pts, members in teams])
