"""Фоновый воркер: рассылает ежемесячные «Кино-итоги».

Каждые 10 минут проверяет, у кого по его часовому поясу наступило 1-е число 12:00, и отправляет итоги
за прошлый месяц. Если воркер лежал, догоняет до 3-го числа включительно. Отправленное отмечается в
таблице reports, поэтому перезапуск не приводит к повторной рассылке.
"""
import asyncio
import logging
from datetime import datetime
from zoneinfo import ZoneInfo

import httpx
from aiogram import Bot
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramForbiddenError, TelegramRetryAfter

from .config import load_config
from .db import DB
from .reports import service

log = logging.getLogger("kinokot.worker")

CHECK_EVERY = 600       # секунд между проверками
SEND_PAUSE = 1.0        # пауза между пользователями: альбом = 3 сообщения, держимся далеко от лимитов
CATCH_UP_DAYS = 3
SEND_HOUR = 12

NUDGE = ("В {month} ты не отметил ни одного фильма 🙂\n"
         "Давай подберём что-нибудь на {next_month}?")


def due_period(now: datetime) -> tuple[int, int] | None:
    """Если пора слать итоги — возвращает (год, месяц) прошлого месяца."""
    if now.day > CATCH_UP_DAYS or (now.day == 1 and now.hour < SEND_HOUR):
        return None
    return (now.year - 1, 12) if now.month == 1 else (now.year, now.month - 1)


async def send_one(bot: Bot, db: DB, http: httpx.AsyncClient, user: dict, year: int, month: int) -> None:
    key = service.period_key(year, month)
    r = await service.build(db, user["id"], year, month, user["timezone"])
    if r is None:
        if user["has_library"]:
            await bot.send_message(user["id"], NUDGE.format(
                month=service.MONTHS_PREP[month - 1], next_month=service.MONTHS_NOM[month % 12]),
                reply_markup=service.follow_up_kb())
        await db.mark_report_sent(user["id"], key, [])
        return
    images = await service.render_report(r, http)
    file_ids = await service.send(bot, user["id"], r, images)
    await db.mark_report_sent(user["id"], key, file_ids)


async def tick(bot: Bot, db: DB, http: httpx.AsyncClient) -> None:
    for user in await db.report_candidates():
        now = datetime.now(ZoneInfo(user["timezone"] or service.DEFAULT_TZ))
        period = due_period(now)
        if not period or await db.report_sent(user["id"], service.period_key(*period)):
            continue
        _, period_end, _ = service.month_bounds(*period, user["timezone"])
        if user["created_at"] >= period_end:
            # Пользователь пришёл позже этого месяца — итогов за него быть не может, не пишем зря.
            await db.mark_report_sent(user["id"], service.period_key(*period), [])
            continue
        try:
            await send_one(bot, db, http, user, *period)
            log.info("Итоги %s отправлены пользователю %s", service.period_key(*period), user["id"])
        except TelegramForbiddenError:
            await db.deactivate_user(user["id"])  # бот заблокирован — больше не пишем
        except TelegramRetryAfter as exc:
            log.warning("Лимит Telegram, ждём %s с", exc.retry_after)
            await asyncio.sleep(exc.retry_after + 1)
        except Exception:  # noqa: BLE001 — один сбойный пользователь не должен останавливать рассылку
            log.exception("Не удалось отправить итоги пользователю %s", user["id"])
        await asyncio.sleep(SEND_PAUSE)


async def main() -> None:
    cfg = load_config()
    logging.basicConfig(level=cfg.log_level, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    db = await DB.connect(cfg.database_url)
    session = AiohttpSession(proxy=cfg.proxy_url) if cfg.proxy_url else AiohttpSession()
    bot = Bot(cfg.bot_token, session=session, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    http = httpx.AsyncClient(proxy=cfg.proxy_url, timeout=20)
    log.info("Воркер итогов запущен, проверка каждые %s с", CHECK_EVERY)
    try:
        while True:
            try:
                await tick(bot, db, http)
            except Exception:  # noqa: BLE001
                log.exception("Ошибка цикла рассылки")
            await asyncio.sleep(CHECK_EVERY)
    finally:
        await http.aclose()
        await db.close()
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
