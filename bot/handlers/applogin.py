"""Вход в приложение КиноКот через Telegram: t.me/<бот>?start=login_<nonce> → код сверки → «Это я».

Telegram сам подписывает отправителя апдейта, поэтому callback.from_user.id — проверенный Telegram id.
Код сверки защищает от фишинга: злоумышленник не может прислать вам свою ссылку и войти вашим аккаунтом,
если вы сверяете код с экраном своего телефона.
"""
import html

from aiogram import F, Router
from aiogram.filters import CommandObject, CommandStart
from aiogram.filters.callback_data import CallbackData
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from redis.asyncio import Redis

from ..auth.flows import DENIED, PENDING, FlowStore, Identity

router = Router(name="applogin")
router.message.filter(F.chat.type == "private")

EXPIRED = "Ссылка для входа устарела. Нажмите «Войти через Telegram» в приложении ещё раз."


class AppLoginCb(CallbackData, prefix="al"):
    a: str      # ok / no
    n: str      # nonce


@router.message(CommandStart(deep_link=True, magic=F.args.startswith("login_")))
async def login_start(message: Message, command: CommandObject, redis: Redis) -> None:
    nonce = (command.args or "")[len("login_"):]
    flow = await FlowStore(redis).by_key("telegram", nonce)
    if not flow or flow.status != PENDING:
        await message.answer(EXPIRED)
        return
    device = flow.extra.get("device")
    action = "Привязка Telegram к аккаунту" if flow.link_account_id else "Вход в приложение КиноКот"
    text = (
        f"🔐 <b>{action}</b>{f' на устройстве «{html.escape(device)}»' if device else ''}\n\n"
        f"Код: <b>{' '.join(flow.confirm_code or '')}</b>\n\n"
        "Подтверждайте, только если этот же код сейчас на экране вашего приложения. "
        "Если вы не входили — нажмите «Не я»."
    )
    kb = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="✅ Это я", callback_data=AppLoginCb(a="ok", n=nonce).pack()),
        InlineKeyboardButton(text="❌ Не я", callback_data=AppLoginCb(a="no", n=nonce).pack()),
    ]])
    await message.answer(text, reply_markup=kb)


@router.callback_query(AppLoginCb.filter())
async def login_answer(call: CallbackQuery, callback_data: AppLoginCb, redis: Redis) -> None:
    store = FlowStore(redis)
    flow = await store.by_key("telegram", callback_data.n)
    if not flow or flow.status != PENDING:
        await call.message.edit_text(EXPIRED)
        await call.answer()
        return
    if callback_data.a == "no":
        await store.fail(flow, DENIED, "user_denied")
        await call.message.edit_text("Вход отменён. Если это были не вы — ничего делать не нужно, "
                                     "без вашего подтверждения войти нельзя.")
        await call.answer()
        return
    user = call.from_user
    name = " ".join(x for x in (user.first_name, user.last_name) if x) or user.username
    await store.confirm(flow, Identity("telegram", str(user.id), name, None))
    await call.message.edit_text("✅ Готово! Возвращайтесь в приложение КиноКот — вход выполнится сам.")
    await call.answer("Вход подтверждён")
