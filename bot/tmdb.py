import json
import logging
import random

import httpx
from redis.asyncio import Redis

from .lang import tmdb_language

log = logging.getLogger(__name__)

IMG_BASE = "https://image.tmdb.org/t/p/w500"


class TMDBError(Exception):
    """TMDB недоступен или вернул ошибку."""


class TMDB:
    BASE_URL = "https://api.themoviedb.org/3"

    def __init__(self, token: str, proxy: str | None, redis: Redis):
        self.client = httpx.AsyncClient(
            base_url=self.BASE_URL,
            headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
            proxy=proxy,
            timeout=15,
        )
        self.redis = redis

    async def close(self) -> None:
        await self.client.aclose()

    async def _get(self, path: str, params: dict | None = None, ttl: int = 3600) -> dict:
        params = {"language": tmdb_language(), **(params or {})}
        key = "tmdb:" + path + "?" + "&".join(f"{k}={params[k]}" for k in sorted(params))
        cached = await self.redis.get(key)
        if cached:
            return json.loads(cached)
        try:
            resp = await self.client.get(path, params=params)
            resp.raise_for_status()
        except httpx.HTTPError as exc:
            log.warning("TMDB %s: %s", path, exc)
            raise TMDBError(str(exc)) from exc
        data = resp.json()
        await self.redis.set(key, json.dumps(data), ex=ttl)
        return data

    async def discover(self, params: dict, page: int = 1) -> dict:
        return await self._get("/discover/movie", {**params, "page": page})

    async def movie(self, movie_id: int) -> dict:
        return await self._get(
            f"/movie/{movie_id}",
            {"append_to_response": "credits,videos,external_ids", "include_video_language": "ru,en,null"},
            ttl=86400,
        )

    async def search(self, query: str, year: int | None = None) -> dict:
        params = {"query": query, "include_adult": "false"}
        if year:
            params["year"] = year
        return await self._get("/search/movie", params)

    async def search_multi(self, query: str) -> dict:
        return await self._get("/search/multi", {"query": query, "include_adult": "false"})

    async def person(self, person_id: int) -> dict:
        return await self._get(f"/person/{person_id}", {"append_to_response": "movie_credits"}, ttl=86400)

    async def recommendations(self, movie_id: int, page: int = 1) -> dict:
        return await self._get(f"/movie/{movie_id}/recommendations", {"page": page}, ttl=86400)

    async def images(self, movie_id: int) -> dict:
        # Кадры без надписей приходят с iso_639_1 = null.
        return await self._get(f"/movie/{movie_id}/images",
                               {"language": "en-US", "include_image_language": "null"}, ttl=7 * 86400)

    async def videos(self, movie_id: int) -> dict:
        # Трейлеры на языке оригинала, русском и английском (по умолчанию TMDB отдаёт только язык запроса).
        return await self._get(f"/movie/{movie_id}/videos", {"include_video_language": "ru,en,null"}, ttl=7 * 86400)

    async def person_images(self, person_id: int) -> dict:
        return await self._get(f"/person/{person_id}/images", ttl=30 * 86400)

    async def keywords(self, movie_id: int) -> dict:
        return await self._get(f"/movie/{movie_id}/keywords", ttl=7 * 86400)

    async def search_keyword(self, query: str) -> dict:
        # Ключевые слова TMDB — английские, язык ответа не важен.
        return await self._get("/search/keyword", {"query": query}, ttl=7 * 86400)

    async def search_person(self, query: str) -> dict:
        return await self._get("/search/person", {"query": query, "include_adult": "false"}, ttl=86400)

    async def random_movie(self, exclude: set[int]) -> dict | None:
        params = {"sort_by": "popularity.desc", "vote_average.gte": 7, "vote_count.gte": 1000,
                  "include_adult": "false"}
        for _ in range(3):
            data = await self.discover(params, page=random.randint(1, 20))
            candidates = [m for m in data.get("results", [])
                          if m["id"] not in exclude and m.get("poster_path")]
            if candidates:
                return random.choice(candidates)
        return None


def snapshot(d: dict) -> dict:
    """Сжимает ответ /movie/{id} до записи movie_snapshots."""
    crew = d.get("credits", {}).get("crew", [])
    cast = d.get("credits", {}).get("cast", [])[:5]
    director = next((c["name"] for c in crew if c.get("job") == "Director"), None)
    release = d.get("release_date") or ""
    return {
        "tmdb_id": d["id"],
        "title": d.get("title") or d.get("original_title") or "Без названия",
        "original_title": d.get("original_title"),
        "year": int(release[:4]) if release[:4].isdigit() else None,
        "runtime": d.get("runtime") or None,
        "genre_ids": [g["id"] for g in d.get("genres", [])],
        "genre_names": [g["name"] for g in d.get("genres", [])],
        "countries": d.get("origin_country") or [c["iso_3166_1"] for c in d.get("production_countries", [])],
        "director": director,
        "cast_names": [c["name"] for c in cast],
        "cast_ids": [c["id"] for c in cast],
        "vote_average": d.get("vote_average"),
        "vote_count": d.get("vote_count"),
        "poster_path": d.get("poster_path"),
    }
