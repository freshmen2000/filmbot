"""Язык ответа для текущего запроса API: «ru» (по умолчанию, как у бота) или «en».

ContextVar живёт в рамках одного запроса (asyncio-задачи), поэтому бот и разные пользователи API
не мешают друг другу. TMDB берёт язык отсюда же — кэш у разных языков свой (язык входит в ключ).
"""
from contextvars import ContextVar

LANG: ContextVar[str] = ContextVar("kinokot_lang", default="ru")
SUPPORTED = ("ru", "en")


def lang() -> str:
    return LANG.get()


def is_en() -> bool:
    return LANG.get() == "en"


def tr(ru: str, en: str) -> str:
    """Строка на языке запроса."""
    return en if LANG.get() == "en" else ru


def tmdb_language() -> str:
    return "en-US" if LANG.get() == "en" else "ru-RU"
