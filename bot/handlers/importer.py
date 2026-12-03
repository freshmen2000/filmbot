"""/import — добавить список фильмов, вставленный текстом (например, из заметок или Кинопоиска)."""
import asyncio
import re
from html import escape

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.filters.callback_data import CallbackData
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from ..db import DB
from ..tmdb import TMDB, TMDBError, snapshot
from ..ui import MENU_TEXTS, year_of

router = Router(name="importer")

MAX_ITEMS = 50
PARALLEL = 5

PROMPT = (
    "<b>Импорт списка фильмов</b>\n\n"
    "Пришли названия одним сообщением — каждое с новой строки. Можно с годом в скобках:\n"
    "<code>Интерстеллар (2014)\nБрат\nОдержимость, 2014</code>\n\n"
    f"До {MAX_ITEMS} фильмов за раз. Передумал — /cancel"
)

ITEM_RE = re.compile(r"^(?:\d+[.)]\s*|[-•*–—]\s*)?(?P<title>.+?)\s*"
                     r"(?:[(\[]\s*(?P<y1>(?:18|19|20)\d{2})\s*[)\]]|[,\s]\s*(?P<y2>(?:18|19|20)\d{2}))?\s*$")


class ImportSt(StatesGroup):
    waiting = State()


class ImportCb(CallbackData, prefix="imp"):
    action: str  # watched, want, cancel


def parse_list(text: str) -> list[tuple[str, int | None]]:
    items: list[tuple[str, int | None]] = []
    seen: set[str] = set()
    for raw in re.split(r"[\n;]+", text):
        raw = raw.strip()
        if not raw:
            continue
        m = ITEM_RE.match(raw)
        title = (m.group("title") if m else raw).strip(" .,-—–\"«»")
        year_s = m and (m.group("y1") or m.group("y2"))
        if len(title) < 2 or title.lower() in seen:
            continue
        seen.add(title.lower())
        items.append((title[:100], int(year_s) if year_s else None))
        if len(items) >= MAX_ITEMS:
            break
    return items


async def _match(tmdb: TMDB, title: str, year: int | None, sem: asyncio.Semaphore) -> dict | None:
    async with sem:
        try:
            data = await tmdb.search(title, year)
            if not data.get("results") and year:
                data = await tmdb.search(title)  # год мог быть указан неточно
        except TMDBError:
            return None
    results = sorted(data.get("results", []), key=lambda m: m.get("popularity", 0), reverse=True)
    return results[0] if results else None


@router.message(Command("import"))
async def cmd_import(message: Message, state: FSMContext) -> None:
    await state.set_state(ImportSt.waiting)
    await message.answer(PROMPT)


@router.message(Command("cancel"))
async def cmd_cancel(message: Message, state: FSMContext) -> None:
    await state.set_state(None)
    await message.answer("Отменено 👌")


@router.message(ImportSt.waiting, F.text, ~F.text.in_(MENU_TEXTS), ~F.text.startswith("/"))
async def on_list(message: Message, state: FSMContext, tmdb: TMDB) -> None:
    await state.set_state(None)
    items = parse_list(message.text)
    if not items:
        await message.answer("Не нашёл в сообщении ни одного названия 🤔 Попробуй ещё раз: /import")
        return
    wait = await message.answer(f"Ищу {len(items)} фильмов…")
    sem = asyncio.Semaphore(PARALLEL)
    matches = await asyncio.gather(*(_match(tmdb, t, y, sem) for t, y in items))

    found, missing, ids = [], [], set()
    for (title, _), m in zip(items, matches, strict=True):
        if m is None:
            missing.append(title)
        elif m["id"] not in ids:
            ids.add(m["id"])
            found.append({"id": m["id"], "title": m.get("title") or m.get("original_title"), "year": year_of(m)})
    await state.update_data(imported=found)

    lines = [f"Нашёл <b>{len(found)}</b> из {len(items)}:"]
    lines += [f"• {escape(f['title'])}" + (f" ({f['year']})" if f["year"] else "") for f in found[:15]]
    if len(found) > 15:
        lines.append(f"…и ещё {len(found) - 15}")
    if missing:
        lines.append("\nНе нашлось: " + escape(", ".join(missing[:10])) + ("…" if len(missing) > 10 else ""))
    if not found:
        await wait.edit_text("\n".join(lines) + "\n\nПроверь написание и попробуй снова: /import")
        return
    lines.append("\nКуда добавить?")
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ В «Просмотрено»", callback_data=ImportCb(action="watched").pack()),
         InlineKeyboardButton(text="🔖 В «Посмотреть позже»", callback_data=ImportCb(action="want").pack())],
        [InlineKeyboardButton(text="Отмена", callback_data=ImportCb(action="cancel").pack())],
    ])
    await wait.edit_text("\n".join(lines), reply_markup=kb)


@router.callback_query(ImportCb.filter())
async def on_import_action(cb: CallbackQuery, callback_data: ImportCb, state: FSMContext, db: DB,
                           tmdb: TMDB) -> None:
    found = (await state.get_data()).get("imported") or []
    await state.update_data(imported=None)
    if callback_data.action == "cancel" or not found:
        await cb.message.edit_text("Импорт отменён." if found else "Этот импорт уже обработан.")
        await cb.answer()
        return

    await cb.answer("Добавляю…")
    sem = asyncio.Semaphore(PARALLEL)

    async def add(item: dict) -> bool:
        async with sem:
            try:
                d = await tmdb.movie(item["id"])
            except TMDBError:
                return False
        await db.upsert_snapshot(snapshot(d))
        if callback_data.action == "watched":
            return await db.add_taste(cb.from_user.id, item["id"], None)
        await db.add_want(cb.from_user.id, item["id"])
        return True

    added = sum(await asyncio.gather(*(add(i) for i in found)))
    where = "«Просмотрено»" if callback_data.action == "watched" else "«Посмотреть позже»"
    tail = ("\n\nОценки можно поставить в 📚 Мои фильмы — от них зависит «🎯 Подборка для тебя»."
            if callback_data.action == "watched" else "")
    await cb.message.edit_text(f"Готово: добавил {added} фильмов в {where} ✅{tail}")
