import asyncio
import logging

import httpx
from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.enums import ParseMode
from aiogram.fsm.storage.redis import RedisStorage
from aiogram.types import BotCommand, BotCommandScopeAllGroupChats, BotCommandScopeAllPrivateChats
from redis.asyncio import Redis

from .config import load_config
from .db import DB
from .handlers import routers
from .handlers.common import on_error
from .llm import LLM
from .middlewares import ThrottleMiddleware, UserMiddleware
from .nlq import QueryParser
from .tmdb import TMDB
from .vision import Vision

GROUP_COMMANDS = [
    BotCommand(command="vote", description="Что смотрим вечером? Голосование"),
    BotCommand(command="quiz", description="КиноКвиз: командами или каждый за себя"),
    BotCommand(command="quiztop", description="Рейтинг КиноКвиза в беседе"),
    BotCommand(command="stopquiz", description="Остановить КиноКвиз"),
]

COMMANDS = [
    BotCommand(command="start", description="Главное меню"),
    BotCommand(command="mood", description="Фильм под настроение"),
    BotCommand(command="search", description="Найти фильм"),
    BotCommand(command="random", description="Случайный фильм"),
    BotCommand(command="quiz", description="КиноКвиз: соло и дуэли"),
    BotCommand(command="list", description="Мои фильмы"),
    BotCommand(command="foryou", description="Подборка для тебя"),
    BotCommand(command="taste", description="Настроить вкус"),
    BotCommand(command="import", description="Импорт списка фильмов"),
    BotCommand(command="itogi", description="Кино-итоги месяца"),
    BotCommand(command="settings", description="Настройки"),
    BotCommand(command="help", description="Помощь"),
]


async def main() -> None:
    cfg = load_config()
    logging.basicConfig(level=cfg.log_level,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    log = logging.getLogger("kinokot")

    redis = Redis.from_url(cfg.redis_url, decode_responses=True)
    db = await DB.connect(cfg.database_url)
    tmdb = TMDB(cfg.tmdb_token, cfg.proxy_url, redis)
    http = httpx.AsyncClient(proxy=cfg.proxy_url, timeout=20)  # постеры для итогов
    # Локальная LLM для запросов обычными словами. Нет OLLAMA_URL — работает разбор по ключевым словам.
    llm = LLM(cfg.ollama_url, cfg.ollama_model, cfg.ollama_timeout) if cfg.ollama_url else None
    nlq = QueryParser(llm, redis)
    vision = Vision(cfg.vision_url) if cfg.vision_url else None  # поиск по кадру (SigLIP в LXC 120)

    # Бот ходит в Telegram API через тот же прокси (xray → VPS), что и в TMDB.
    session = AiohttpSession(proxy=cfg.proxy_url) if cfg.proxy_url else AiohttpSession()
    bot = Bot(cfg.bot_token, session=session, default=DefaultBotProperties(parse_mode=ParseMode.HTML))

    dp = Dispatcher(storage=RedisStorage.from_url(cfg.redis_url), db=db, tmdb=tmdb, http=http, nlq=nlq,
                    redis=redis, vision=vision, cfg=cfg)
    dp.update.outer_middleware(UserMiddleware(db))
    throttle = ThrottleMiddleware(redis)
    dp.message.middleware(throttle)
    dp.callback_query.middleware(throttle)
    dp.errors.register(on_error)
    dp.include_routers(*routers)

    await bot.set_my_commands(COMMANDS, scope=BotCommandScopeAllPrivateChats())
    await bot.set_my_commands(GROUP_COMMANDS, scope=BotCommandScopeAllGroupChats())
    warmup = asyncio.create_task(nlq.warmup())  # noqa: F841 — держим ссылку, чтобы задачу не собрал GC
    me = await bot.get_me()
    log.info("Запущен @%s; LLM: %s", me.username, f"{cfg.ollama_model} @ {cfg.ollama_url}" if llm else "выключена")
    try:
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        await tmdb.close()
        await http.aclose()
        if llm:
            await llm.close()
        if vision:
            await vision.close()
        await db.close()
        await redis.aclose()
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
