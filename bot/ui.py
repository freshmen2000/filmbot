"""Тексты, клавиатуры и общие функции отображения."""
from html import escape

from aiogram.exceptions import TelegramBadRequest
from aiogram.filters.callback_data import CallbackData
from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InputMediaPhoto,
    KeyboardButton,
    LinkPreviewOptions,
    Message,
    ReplyKeyboardMarkup,
    SwitchInlineQueryChosenChat,
)

from .tmdb import IMG_BASE

# --- главное меню ----------------------------------------------------------

BTN_MOOD = "🎲 Под настроение"
BTN_SEARCH = "🔍 Найти фильм"
BTN_RANDOM = "🎰 Случайный фильм"
BTN_LIBRARY = "📚 Мои фильмы"
BTN_QUIZ = "🧠 КиноКвиз"

MENU_TEXTS = (BTN_MOOD, BTN_SEARCH, BTN_RANDOM, BTN_LIBRARY, BTN_QUIZ)

MAIN_MENU = ReplyKeyboardMarkup(
    keyboard=[
        [KeyboardButton(text=BTN_MOOD), KeyboardButton(text=BTN_SEARCH)],
        [KeyboardButton(text=BTN_RANDOM), KeyboardButton(text=BTN_LIBRARY)],
        [KeyboardButton(text=BTN_QUIZ)],
    ],
    resize_keyboard=True,
    input_field_placeholder="Название или «комедия как Мальчишник в Вегасе»",
)

NO_PREVIEW = LinkPreviewOptions(is_disabled=True)

# --- callback data ---------------------------------------------------------


class QuizCb(CallbackData, prefix="q"):
    step: int
    value: str


class CarCb(CallbackData, prefix="car"):
    action: str  # prev, next, open, want, more, again


class CardCb(CallbackData, prefix="card"):
    # open, show, want, unwant, watched, review, skiprev, remove, similar, another, actors, facts, back
    action: str
    mid: int
    origin: str  # car, lib, srch, rnd


class PersonCb(CallbackData, prefix="p"):
    action: str  # open (в этом же сообщении), send (новым сообщением), best, new, films, close
    pid: int
    mid: int     # фильм, из которого пришли (0 — ниоткуда)
    origin: str  # origin карточки этого фильма, чтобы вернуться назад


class RateCb(CallbackData, prefix="rate"):
    mid: int
    value: int  # 0 = отмена
    origin: str


class TrivCb(CallbackData, prefix="tq"):
    action: str  # solo, ans, next, stop
    v: int = 0   # номер варианта ответа


class DuelCb(CallbackData, prefix="dl"):
    action: str  # accept, ans
    d: str       # id дуэли
    q: int = 0   # номер вопроса
    o: int = 0   # номер варианта


class FrameFbCb(CallbackData, prefix="ff"):
    s: str  # id поиска (результат лежит в Redis)
    v: str  # ok — угадал, alt — есть среди вариантов, no — мимо


class LibCb(CallbackData, prefix="lib"):
    tab: str  # want, watched, stats
    page: int


# --- справочники -------------------------------------------------------------

GENRES = {
    28: "боевик", 12: "приключения", 16: "мультфильм", 35: "комедия", 80: "криминал",
    99: "документальный", 18: "драма", 10751: "семейный", 14: "фэнтези", 36: "история",
    27: "ужасы", 10402: "музыка", 9648: "детектив", 10749: "мелодрама", 878: "фантастика",
    10770: "телефильм", 53: "триллер", 10752: "военный", 37: "вестерн",
}

COUNTRIES = {
    "US": "США", "GB": "Великобритания", "FR": "Франция", "DE": "Германия", "IT": "Италия",
    "ES": "Испания", "RU": "Россия", "SU": "СССР", "JP": "Япония", "KR": "Южная Корея",
    "CN": "Китай", "HK": "Гонконг", "IN": "Индия", "CA": "Канада", "AU": "Австралия",
    "NZ": "Новая Зеландия", "SE": "Швеция", "DK": "Дания", "NO": "Норвегия", "IE": "Ирландия",
    "MX": "Мексика", "BR": "Бразилия", "AR": "Аргентина", "BE": "Бельгия", "NL": "Нидерланды",
    "PL": "Польша", "TR": "Турция", "FI": "Финляндия", "AT": "Австрия", "CH": "Швейцария",
}


def year_of(m: dict) -> str:
    release = m.get("release_date") or ""
    return release[:4]


def poster_url(path: str | None) -> str | None:
    return IMG_BASE + path if path else None


def fmt_runtime(minutes: int | None) -> str:
    if not minutes:
        return ""
    hours, mins = divmod(minutes, 60)
    return f"{hours} ч {mins} мин" if hours else f"{mins} мин"


def cut(text: str, limit: int) -> str:
    text = (text or "").strip()
    if len(text) <= limit:
        return text
    return text[: max(limit - 1, 0)].rsplit(" ", 1)[0] + "…"


def compact(m: dict) -> dict:
    """Краткая запись фильма для карусели (хранится в FSM)."""
    return {
        "id": m["id"],
        "title": m.get("title") or m.get("original_title") or "Без названия",
        "year": year_of(m),
        "rating": round(m.get("vote_average") or 0, 1),
        "genres": [GENRES[g] for g in m.get("genre_ids", []) if g in GENRES][:2],
        "overview": cut(m.get("overview") or "", 320),
        "poster": m.get("poster_path"),
    }


def trailer_url(d: dict) -> str | None:
    videos = [v for v in d.get("videos", {}).get("results", []) if v.get("site") == "YouTube"]
    videos.sort(key=lambda v: (v.get("type") != "Trailer", v.get("iso_639_1") != "ru"))
    return f"https://www.youtube.com/watch?v={videos[0]['key']}" if videos else None


# --- подписи ---------------------------------------------------------------


def carousel_caption(item: dict, idx: int, total: int) -> str:
    title = f"<b>{escape(item['title'])}</b>" + (f" ({item['year']})" if item["year"] else "")
    meta = ([f"★ {item['rating']}"] if item["rating"] else []) + item["genres"]
    parts = [title, " · ".join(meta)]
    if item["overview"]:
        parts.append("\n" + escape(item["overview"]))
    parts.append(f"\n<i>{idx + 1} / {total}</i>")
    return "\n".join(parts)


def status_line(st: dict | None) -> str:
    if not st:
        return ""
    if st["status"] == "want":
        return "🔖 В списке «Посмотреть позже»"
    line = "✅ Просмотрено" + (f" · ваша оценка {st['rating']}/10" if st.get("rating") else "")
    if st.get("review"):
        line += f"\n💬 «{escape(cut(st['review'], 150))}»"
    return line


def card_caption(d: dict, st: dict | None) -> str:
    title = escape(d.get("title") or d.get("original_title") or "Без названия")
    year = year_of(d)
    lines = [f"<b>{title}</b>" + (f" ({year})" if year else "")]
    if d.get("original_title") and d.get("original_title") != d.get("title"):
        lines.append(f"<i>{escape(d['original_title'])}</i>")
    codes = d.get("origin_country") or [c["iso_3166_1"] for c in d.get("production_countries", [])]
    meta = [", ".join(COUNTRIES.get(c, c) for c in codes[:2]), fmt_runtime(d.get("runtime"))]
    if d.get("vote_count"):
        meta.insert(0, f"★ {d.get('vote_average', 0):.1f}")
    lines.append(" · ".join(m for m in meta if m))
    genres = ", ".join(g["name"] for g in d.get("genres", [])[:3])
    if genres:
        lines.append(genres.capitalize())
    crew = d.get("credits", {}).get("crew", [])
    director = next((c["name"] for c in crew if c.get("job") == "Director"), None)
    if director:
        lines.append(f"Режиссёр: {escape(director)}")
    cast = [c["name"] for c in d.get("credits", {}).get("cast", [])[:3]]
    if cast:
        lines.append(f"В ролях: {escape(', '.join(cast))}")
    status = status_line(st)
    head = "\n".join(lines)
    # Подпись к фото ограничена 1024 символами: описание обрезаем под остаток.
    budget = 1000 - len(head) - len(status) - 4
    overview = cut(d.get("overview") or "", max(budget, 0))
    text = head + (f"\n\n{escape(overview)}" if overview else "")
    if status:
        text += f"\n\n{status}"
    return text


def life_years(p: dict) -> str:
    born, died = (p.get("birthday") or "")[:4], (p.get("deathday") or "")[:4]
    if born and died:
        return f"{born} — {died}"
    return f"род. {born}" if born else ""


def person_caption(p: dict) -> str:
    lines = [f"<b>{escape(p.get('name') or 'Без имени')}</b>"]
    meta = [life_years(p), p.get("place_of_birth") or ""]
    meta = [m for m in meta if m]
    if meta:
        lines.append(escape(" · ".join(meta)))
    known = sorted(
        (c for c in p.get("movie_credits", {}).get("cast", []) if c.get("title")),
        key=lambda c: c.get("vote_count") or 0, reverse=True,
    )[:3]
    if known:
        lines.append("Известен по: " + escape(", ".join(c["title"] for c in known)))
    head = "\n".join(lines)
    bio = cut(p.get("biography") or "", max(980 - len(head), 0))
    return head + (f"\n\n{escape(bio)}" if bio else "")


def share_caption(m: dict, bot_username: str) -> str:
    title = escape(m.get("title") or m.get("original_title") or "Фильм")
    year = year_of(m)
    lines = [f"<b>{title}</b>" + (f" ({year})" if year else "")]
    genres = [GENRES[g] for g in m.get("genre_ids", []) if g in GENRES][:3] or \
        [g["name"] for g in m.get("genres", [])][:3]
    meta = ([f"★ {m.get('vote_average', 0):.1f}"] if m.get("vote_count") else []) + genres
    if meta:
        lines.append(" · ".join(meta))
    overview = cut(m.get("overview") or "", 400)
    if overview:
        lines.append("\n" + escape(overview))
    lines.append(f"\n🐈‍⬛ Нашёл в @{bot_username}")
    return "\n".join(lines)


# --- клавиатуры ------------------------------------------------------------


def carousel_kb(source: str) -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(text="◀", callback_data=CarCb(action="prev").pack()),
         InlineKeyboardButton(text="▶", callback_data=CarCb(action="next").pack())],
        [InlineKeyboardButton(text="📖 Подробнее", callback_data=CarCb(action="open").pack()),
         InlineKeyboardButton(text="🔖 Позже", callback_data=CarCb(action="want").pack())],
        [InlineKeyboardButton(text="🔄 Другая подборка", callback_data=CarCb(action="more").pack())],
    ]
    if source == "quiz":
        rows.append([InlineKeyboardButton(text="🔁 Пройти опрос заново",
                                          callback_data=CarCb(action="again").pack())])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def card_kb(d: dict, st: dict | None, origin: str) -> InlineKeyboardMarkup:
    mid = d["id"]

    def btn(text: str, action: str) -> InlineKeyboardButton:
        return InlineKeyboardButton(text=text, callback_data=CardCb(action=action, mid=mid, origin=origin).pack())

    rows: list[list[InlineKeyboardButton]] = []
    if st is None:
        rows.append([btn("🔖 Посмотреть позже", "want"), btn("✅ Уже смотрел", "watched")])
    elif st["status"] == "want":
        rows.append([btn("✅ Посмотрел", "watched"), btn("❌ Убрать из списка", "unwant")])
    else:
        rows.append([btn("⭐ Изменить оценку", "watched"), btn("💬 Отзыв", "review")])

    second = []
    url = trailer_url(d)
    if url:
        second.append(InlineKeyboardButton(text="▶️ Трейлер", url=url))
    second.append(btn("🎯 Похожие", "similar"))
    rows.append(second)
    rows.append([btn("🎭 Актёры", "actors"), btn("💡 Факты", "facts")])
    rows.append([InlineKeyboardButton(
        text="📤 Поделиться",
        switch_inline_query_chosen_chat=SwitchInlineQueryChosenChat(
            query=f"m:{mid}", allow_user_chats=True, allow_group_chats=True, allow_channel_chats=False),
    )])

    if st and st["status"] == "watched":
        rows.append([btn("🗑 Удалить из моих фильмов", "remove")])
    if origin == "rnd":
        rows.append([btn("🎰 Другой фильм", "another")])
    rows.append([btn("← К подборке" if origin == "car" else "✖️ Закрыть", "back")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def rating_kb(mid: int, origin: str) -> InlineKeyboardMarkup:
    def btn(v: int) -> InlineKeyboardButton:
        return InlineKeyboardButton(text=str(v), callback_data=RateCb(mid=mid, value=v, origin=origin).pack())

    return InlineKeyboardMarkup(inline_keyboard=[
        [btn(v) for v in range(1, 6)],
        [btn(v) for v in range(6, 11)],
        [InlineKeyboardButton(text="← Отмена", callback_data=RateCb(mid=mid, value=0, origin=origin).pack())],
    ])


def skip_review_kb(mid: int, origin: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="Пропустить",
                             callback_data=CardCb(action="skiprev", mid=mid, origin=origin).pack()),
    ]])


# --- отображение -------------------------------------------------------------


async def render(message: Message, photo: str | None, caption: str, kb: InlineKeyboardMarkup) -> None:
    """Перерисовывает «живое» сообщение: фото с подписью или текст."""
    try:
        if message.photo and photo:
            await message.edit_media(
                InputMediaPhoto(media=photo, caption=caption, parse_mode="HTML"), reply_markup=kb,
            )
        elif message.photo:
            await message.edit_caption(caption=caption, reply_markup=kb)
        else:
            await message.edit_text(caption, reply_markup=kb, link_preview_options=NO_PREVIEW)
    except TelegramBadRequest as exc:
        if "message is not modified" not in str(exc):
            raise


async def send_card(message: Message, d: dict, st: dict | None, origin: str) -> Message:
    """Отправляет карточку новым сообщением (из поиска, списка, случайного фильма)."""
    caption, kb = card_caption(d, st), card_kb(d, st, origin)
    photo = poster_url(d.get("poster_path"))
    if photo:
        return await message.answer_photo(photo, caption=caption, reply_markup=kb)
    return await message.answer(caption, reply_markup=kb, link_preview_options=NO_PREVIEW)
