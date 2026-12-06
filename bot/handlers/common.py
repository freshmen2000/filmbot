import logging

from aiogram import F, Router
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import ErrorEvent, Message

from ..db import DB
from ..tmdb import TMDB, TMDBError
from ..ui import BTN_SEARCH, MAIN_MENU, NO_PREVIEW, send_card
from .taste import start_kb as taste_start_kb

log = logging.getLogger(__name__)
router = Router(name="common")

START_TEXT = (
    "Привет! Я <b>КиноКот</b> 🐈‍⬛🎬\n\n"
    "Подберу фильм под настроение, сохраню список «Посмотреть позже» "
    "и запомню, что ты уже посмотрел и как оценил.\n\n"
    "• <b>🎲 Под настроение</b> — 5 вопросов, и я соберу подборку\n"
    "• <b>🔍 Найти фильм</b> — или просто напиши название\n"
    "• <b>Опиши словами</b> — «что-нибудь как Интерстеллар, но покороче»\n"
    "• <b>🎰 Случайный фильм</b> — если лень выбирать\n"
    "• <b>📚 Мои фильмы</b> — закладки, оценки, отзывы\n"
    "• <b>🧠 КиноКвиз</b> — вопросы о кино соло, дуэль с другом и викторина в беседе\n"
    "• <b>📸 Кадр из фильма</b> — пришли скриншот (или альбом из 2–3), и я попробую угадать фильм"
)

HELP_TEXT = (
    "<b>Как пользоваться</b>\n\n"
    "Напиши название фильма или имя актёра — я найду. Или выбери кнопку в меню внизу.\n\n"
    "А можно просто описать, что хочется: «корейский триллер про месть», "
    "«комедия 90-х без мелодрам», «как Интерстеллар, но до двух часов». "
    "Я пойму запрос и соберу подборку.\n\n"
    "Пришли кадр из фильма (или альбом из 2–3 кадров) — я попробую узнать, что это за фильм.\n\n"
    "Чтобы поделиться фильмом, нажми «📤 Поделиться» в карточке — или набери @KinoKot4u_bot "
    "и название фильма в любом чате.\n\n"
    "Команды:\n"
    "/start — главное меню\n"
    "/search — найти фильм\n"
    "/random — случайный фильм\n"
    "/list — мои фильмы\n"
    "/foryou — подборка для тебя\n"
    "/taste — настроить вкус\n"
    "/import — добавить список фильмов текстом\n"
    "/quiz — КиноКвиз: соло, дуэль с другом, в беседе — викторина для всех\n"
    "/vote — голосование «что смотрим» (в беседе)\n"
    "/itogi — Кино-итоги месяца\n"
    "/settings — настройки\n"
    "/privacy — какие данные я храню\n"
    "/about — о боте"
)

PRIVACY_TEXT = (
    "<b>Какие данные я храню</b>\n\n"
    "• Telegram ID, имя и username — чтобы узнавать тебя\n"
    "• Твои списки фильмов, оценки и отзывы\n"
    "• Ответы в опросе «под настроение» — для подборок и будущих итогов месяца\n\n"
    "Данные не передаются третьим лицам. Чтобы удалить их, напиши автору бота."
)

ABOUT_TEXT = (
    "<b>КиноКот</b> — бот для поиска и подбора фильмов.\n\n"
    "Данные о фильмах: <a href=\"https://www.themoviedb.org\">TMDB</a>. "
    "Этот бот использует TMDB API, но не одобрен и не сертифицирован TMDB.\n\n"
    "Исходный код: github.com/freshmen2000/filmbot"
)


@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext, command: CommandObject, db: DB, tmdb: TMDB) -> None:
    await state.set_state(None)
    args = command.args or ""
    if args.startswith("m_") and args[2:].isdigit():
        # Пришли по ссылке «Открыть в КиноКоте» из поделённой карточки
        await message.answer("Привет! Вот фильм, которым с тобой поделились 🎬", reply_markup=MAIN_MENU)
        d = await tmdb.movie(int(args[2:]))
        await send_card(message, d, await db.get_status(message.from_user.id, d["id"]), "srch")
        return
    if message.chat.type != "private":
        await message.answer("Привет, беседа! 🍿 Напишите /vote — предложу 5 фильмов на вечер, "
                             "а вы проголосуете. А /quiz — КиноКвиз для всех.\n"
                             "Остальное умею в личке: @" + (await message.bot.me()).username)
        return
    await message.answer(START_TEXT, reply_markup=MAIN_MENU)
    counts = await db.library_counts(message.from_user.id)
    if not counts["want"] and not counts["watched"]:
        await message.answer("Хочешь, чтобы подборки сразу попадали в цель? Оцени несколько известных фильмов:",
                             reply_markup=taste_start_kb())


@router.message(Command("help"))
async def cmd_help(message: Message) -> None:
    await message.answer(HELP_TEXT, reply_markup=MAIN_MENU)


@router.message(Command("privacy"))
async def cmd_privacy(message: Message) -> None:
    await message.answer(PRIVACY_TEXT)


@router.message(Command("about"))
async def cmd_about(message: Message) -> None:
    await message.answer(ABOUT_TEXT, link_preview_options=NO_PREVIEW)


@router.message(Command("search"))
@router.message(F.text == BTN_SEARCH)
async def cmd_search(message: Message, state: FSMContext) -> None:
    await state.set_state(None)
    await message.answer("Напиши название фильма или имя актёра — я поищу 🔍\n\n"
                         "Или опиши словами, что хочется посмотреть, например: "
                         "<i>что-нибудь как Интерстеллар, но покороче</i>")


async def on_error(event: ErrorEvent) -> bool:
    """Общий обработчик ошибок: пользователь получает понятный ответ, а подробности уходят в лог."""
    if isinstance(event.exception, TMDBError):
        text = "База фильмов сейчас не отвечает. Попробуй через минуту 🙏"
    else:
        log.error("Ошибка при обработке апдейта", exc_info=event.exception)
        text = "Что-то пошло не так. Попробуй ещё раз."
    update = event.update
    try:
        if update.callback_query:
            await update.callback_query.answer(text, show_alert=True)
        elif update.message:
            await update.message.answer(text)
    except Exception:  # noqa: BLE001 — сообщить об ошибке не удалось, лог уже есть
        pass
    return True
