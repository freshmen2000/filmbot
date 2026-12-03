import time
from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, TelegramObject
from redis.asyncio import Redis

from .db import DB

Handler = Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]]


class UserMiddleware(BaseMiddleware):
    """Сохраняет пользователя в БД. Не чаще раза в 5 минут на человека, чтобы не грузить базу."""

    def __init__(self, db: DB, interval: float = 300):
        self.db = db
        self.interval = interval
        self.seen: dict[int, float] = {}

    async def __call__(self, handler: Handler, event: TelegramObject, data: dict[str, Any]) -> Any:
        user = data.get("event_from_user")
        if user and not user.is_bot:
            now = time.monotonic()
            if now - self.seen.get(user.id, 0) > self.interval:
                await self.db.upsert_user(user.id, user.username, user.first_name, user.language_code)
                self.seen[user.id] = now
        return await handler(event, data)


class ThrottleMiddleware(BaseMiddleware):
    """Не больше `limit` действий за `window` секунд от одного пользователя (счётчик в Redis)."""

    def __init__(self, redis: Redis, limit: int = 6, window: int = 3):
        self.redis = redis
        self.limit = limit
        self.window = window

    async def __call__(self, handler: Handler, event: TelegramObject, data: dict[str, Any]) -> Any:
        user = data.get("event_from_user")
        if user:
            key = f"throttle:{user.id}"
            count = await self.redis.incr(key)
            if count == 1:
                await self.redis.expire(key, self.window)
            if count > self.limit:
                if isinstance(event, CallbackQuery):
                    await event.answer("Не так быстро 🙂")
                return None
        return await handler(event, data)
