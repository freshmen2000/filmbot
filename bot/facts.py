"""Интересные факты о фильме: данные TMDB + раздел «Интересные факты» русской Википедии."""
from __future__ import annotations

import html
import json
import logging
import re
from html.parser import HTMLParser
from urllib.parse import quote

import httpx
from redis.asyncio import Redis

log = logging.getLogger(__name__)

UA = {"User-Agent": "KinoKotBot/1.1 (https://github.com/freshmen2000/filmbot)"}
CACHE_TTL = 7 * 86400
MAX_WIKI_FACTS = 3

MONTHS_GEN = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября",
              "октября", "ноября", "декабря"]


def money(v: int) -> str:
    if v >= 1_000_000_000:
        return f"${v / 1_000_000_000:.1f} млрд".replace(".", ",")
    if v >= 1_000_000:
        return f"${round(v / 1_000_000)} млн"
    return f"${v:,}".replace(",", " ")


def tmdb_facts(d: dict) -> list[str]:
    facts = []
    budget, revenue = d.get("budget") or 0, d.get("revenue") or 0
    if budget >= 100_000 and revenue >= 100_000:
        ratio = revenue / budget
        if ratio >= 1.1:
            facts.append(f"Бюджет {money(budget)}, сборы {money(revenue)}: окупился в "
                         f"{ratio:.1f} раза".replace(".", ","))
        else:
            facts.append(f"Не окупился в прокате: собрал {money(revenue)} при бюджете {money(budget)}")
    elif budget >= 100_000:
        facts.append(f"Бюджет фильма — {money(budget)}")
    tagline = (d.get("tagline") or "").strip("«»\" ")
    if tagline:
        facts.append(f"Слоган: «{tagline}»")
    if d.get("belongs_to_collection"):
        facts.append(f"Входит во франшизу «{d['belongs_to_collection']['name']}»")
    release = d.get("release_date") or ""
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", release):
        y, m, day = release.split("-")
        facts.append(f"Мировая премьера — {int(day)} {MONTHS_GEN[int(m) - 1]} {y}")
    return facts


class _TopLevelItems(HTMLParser):
    """Собирает текст пунктов списка верхнего уровня; сноски и вложенные списки пропускает."""

    def __init__(self) -> None:
        super().__init__()
        self.depth = 0      # глубина вложенности ul/ol
        self.skip = 0       # внутри <sup>, <style> и т. п.
        self.items: list[str] = []
        self.paragraphs: list[str] = []
        self._buf: list[str] = []
        self._in_li = False
        self._in_p = False

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag in ("ul", "ol"):
            self.depth += 1
        elif tag in ("sup", "style", "script"):
            self.skip += 1
        elif tag == "li" and self.depth == 1:
            self._in_li, self._buf = True, []
        elif tag == "p" and self.depth == 0:
            self._in_p, self._buf = True, []

    def handle_endtag(self, tag: str) -> None:
        if tag in ("ul", "ol"):
            self.depth = max(self.depth - 1, 0)
        elif tag in ("sup", "style", "script"):
            self.skip = max(self.skip - 1, 0)
        elif tag == "li" and self.depth == 1 and self._in_li:
            self.items.append("".join(self._buf))
            self._in_li = False
        elif tag == "p" and self._in_p:
            self.paragraphs.append("".join(self._buf))
            self._in_p = False

    def handle_data(self, data: str) -> None:
        if self.skip:
            return
        if (self._in_li and self.depth == 1) or (self._in_p and self.depth == 0):
            self._buf.append(data)


def _clean(text: str) -> str:
    text = re.sub(r"\[\d+\]|\[источник не указан[^\]]*\]", "", text)
    return re.sub(r"\s+", " ", text).strip()


def parse_wiki_facts(section_html: str) -> list[str]:
    parser = _TopLevelItems()
    parser.feed(section_html)
    items = parser.items or parser.paragraphs  # раздел без списка — берём абзацы
    facts = [_clean(i) for i in items]
    return [f for f in facts if len(f) >= 40][:MAX_WIKI_FACTS]


async def wiki_facts(d: dict, http: httpx.AsyncClient) -> tuple[list[str], str | None]:
    qid = (d.get("external_ids") or {}).get("wikidata_id")
    if not qid:
        return [], None
    resp = await http.get(f"https://www.wikidata.org/wiki/Special:EntityData/{qid}.json", headers=UA)
    resp.raise_for_status()
    title = resp.json()["entities"].get(qid, {}).get("sitelinks", {}).get("ruwiki", {}).get("title")
    if not title:
        return [], None
    url = "https://ru.wikipedia.org/wiki/" + quote(title.replace(" ", "_"))
    api = "https://ru.wikipedia.org/w/api.php"
    resp = await http.get(api, headers=UA, params={
        "action": "parse", "page": title, "prop": "sections", "format": "json", "redirects": 1})
    resp.raise_for_status()
    sections = resp.json().get("parse", {}).get("sections", [])
    index = next((s["index"] for s in sections if re.search(r"факт", s.get("line", ""), re.I)), None)
    if index is None:
        return [], url
    resp = await http.get(api, headers=UA, params={
        "action": "parse", "page": title, "section": index, "prop": "text", "format": "json",
        "formatversion": 2, "redirects": 1})
    resp.raise_for_status()
    return parse_wiki_facts(resp.json().get("parse", {}).get("text", "")), url


async def get_facts(d: dict, http: httpx.AsyncClient, redis: Redis) -> dict:
    """{'tmdb': [...], 'wiki': [...], 'wiki_url': str|None}, с кэшем на неделю."""
    key = f"facts:{d['id']}"
    cached = await redis.get(key)
    if cached:
        return json.loads(cached)
    try:
        wiki, url = await wiki_facts(d, http)
    except (httpx.HTTPError, ValueError, KeyError) as exc:
        log.warning("Википедия для %s недоступна: %s", d["id"], exc)
        wiki, url = [], None
    result = {"tmdb": tmdb_facts(d), "wiki": wiki, "wiki_url": url}
    await redis.set(key, json.dumps(result, ensure_ascii=False), ex=CACHE_TTL)
    return result


def facts_caption(d: dict, facts: dict) -> str:
    title = html.escape(d.get("title") or d.get("original_title") or "Фильм")
    parts = [f"<b>{title}</b> — интересные факты"]
    budget = 1000 - len(parts[0])
    blocks = []
    for f in facts["tmdb"]:
        blocks.append("• " + html.escape(f))
    for f in facts["wiki"]:
        blocks.append("• " + html.escape(f if len(f) <= 300 else f[:299].rsplit(" ", 1)[0] + "…"))
    if not blocks:
        blocks.append("Пока ничего интересного не нашлось 🤷")
    body = ""
    for b in blocks:
        if len(body) + len(b) + 2 > budget - 60:
            break
        body += "\n\n" + b
    text = parts[0] + body
    if facts.get("wiki") and facts.get("wiki_url"):
        text += f'\n\n<a href="{facts["wiki_url"]}">Источник: Википедия</a>, CC BY-SA'
    return text
