import logging

from aiogram import F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import ErrorEvent, Message

from ..tmdb import TMDBError
from ..ui import BTN_SEARCH, MAIN_MENU, NO_PREVIEW

log = logging.getLogger(__name__)
router = Router(name="common")

START_TEXT = (
    "Привет! Я <b>КиноКот</b> 🐈‍⬛🎬\n\n"
    "Подберу фильм под настроение, сохраню список «Посмотреть позже» "
    "и запомню, что ты уже посмотрел и как оценил.\n\n"
    "• <b>🎲 Под настроение</b> — 5 вопросов, и я соберу подборку\n"
    "• <b>🔍 Найти фильм</b> — или просто напиши название\n"
    "• <b>🎰 Случайный фильм</b> — если лень выбирать\n"
    "• <b>📚 Мои фильмы</b> — закладки, оценки, отзывы"
)

HELP_TEXT = (
    "<b>Как пользоваться</b>\n\n"
    "Напиши название фильма — я найду его. Или выбери кнопку в меню внизу.\n\n"
    "Команды:\n"
    "/start — главное меню\n"
    "/search — найти фильм\n"
    "/random — случайный фильм\n"
    "/list — мои фильмы\n"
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
async def cmd_start(message: Message, state: FSMContext) -> None:
    await state.set_state(None)
    await message.answer(START_TEXT, reply_markup=MAIN_MENU)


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
    await message.answer("Напиши название фильма — я поищу 🔍")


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
