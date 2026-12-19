"""Отрисовка «Кино-итогов» в картинки 1080×1920 (формат сторис)."""
from __future__ import annotations

import io
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from ..lang import is_en, tr

W, H = 1080, 1920
MARGIN = 88

BG_TOP = (14, 16, 34)
BG_BOTTOM = (34, 22, 64)
ACCENT = (255, 181, 71)
ACCENT_2 = (255, 107, 107)
INK = (245, 244, 250)
MUTED = (170, 168, 196)
CARD = (255, 255, 255, 18)

FONT_DIRS = [Path("/usr/share/fonts/opentype/inter"), Path("/usr/share/fonts/truetype/dejavu")]
FONT_FILES = {
    "black": ["Inter-ExtraBold.otf", "DejaVuSans-Bold.ttf"],
    "bold": ["Inter-Bold.otf", "DejaVuSans-Bold.ttf"],
    "medium": ["Inter-Medium.otf", "DejaVuSans.ttf"],
    "regular": ["Inter-Regular.otf", "DejaVuSans.ttf"],
}


@lru_cache(maxsize=64)
def font(weight: str, size: int) -> ImageFont.FreeTypeFont:
    for name in FONT_FILES[weight]:
        for folder in FONT_DIRS:
            path = folder / name
            if path.exists():
                return ImageFont.truetype(str(path), size)
    return ImageFont.load_default(size)


def _background() -> Image.Image:
    img = Image.new("RGB", (W, H), BG_TOP)
    draw = ImageDraw.Draw(img)
    for y in range(H):
        t = y / (H - 1)
        color = tuple(int(BG_TOP[i] + (BG_BOTTOM[i] - BG_TOP[i]) * t) for i in range(3))
        draw.line([(0, y), (W, y)], fill=color)
    # мягкое тёплое свечение в правом верхнем углу
    glow = Image.new("L", (W, H), 0)
    ImageDraw.Draw(glow).ellipse([W - 520, -380, W + 380, 520], fill=90)
    glow = glow.filter(ImageFilter.GaussianBlur(160))
    img.paste(Image.new("RGB", (W, H), ACCENT_2), mask=glow)
    return img


def _wrap(draw: ImageDraw.ImageDraw, text: str, fnt: ImageFont.FreeTypeFont, width: int,
          max_lines: int = 3) -> list[str]:
    words, lines, line = text.split(), [], ""
    for word in words:
        probe = f"{line} {word}".strip()
        if draw.textlength(probe, font=fnt) <= width:
            line = probe
        else:
            if line:
                lines.append(line)
            line = word
    if line:
        lines.append(line)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        while lines[-1] and draw.textlength(lines[-1] + "…", font=fnt) > width:
            lines[-1] = lines[-1][:-1]
        lines[-1] = lines[-1].rstrip() + "…"
    return lines


def _kicker(draw: ImageDraw.ImageDraw, text: str, y: int = 120) -> None:
    draw.text((MARGIN, y), text.upper(), font=font("bold", 30), fill=ACCENT, spacing=4)


FOOTER = "КиноКот · @KinoKot4u_bot"


def _footer(draw: ImageDraw.ImageDraw, page: str, text: str | None = None) -> None:
    draw.text((MARGIN, H - 120), text or FOOTER, font=font("medium", 30), fill=MUTED)
    draw.text((W - MARGIN, H - 120), page, font=font("medium", 30), fill=MUTED, anchor="ra")


def _to_bytes(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.convert("RGB").save(buf, format="JPEG", quality=90, optimize=True)
    return buf.getvalue()


def _rounded(img: Image.Image, radius: int) -> Image.Image:
    mask = Image.new("L", img.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, img.width, img.height], radius=radius, fill=255)
    out = img.convert("RGBA")
    out.putalpha(mask)
    return out


def films_word(n: int) -> str:
    return ("film" if n == 1 else "films") if is_en() else plural(n, "фильм", "фильма", "фильмов")


def plural(n: int, one: str, few: str, many: str) -> str:
    n = abs(n) % 100
    if 11 <= n <= 14:
        return many
    return {1: one, 2: few, 3: few, 4: few}.get(n % 10, many)


# --- слайды ----------------------------------------------------------------


def cover(r: dict, page: str) -> bytes:
    img = _background()
    d = ImageDraw.Draw(img)
    _kicker(d, r.get("kicker") or f"Кино-итоги · {r['period_label']}")

    y = 210
    for line in r.get("title_lines") or (f"Твой {r['month_nom']}", "в кино"):
        d.text((MARGIN, y), line, font=font("black", 116), fill=INK)
        y += 132

    y += 170
    films = r["films"]
    d.text((MARGIN - 8, y), str(films), font=font("black", 400), fill=ACCENT)
    y += 440
    d.text((MARGIN, y), films_word(films), font=font("bold", 72), fill=INK)
    y += 170

    if r["minutes"]:
        hours, mins = divmod(r["minutes"], 60)
        d.text((MARGIN, y), tr(f"{hours} ч {mins} мин в кино", f"{hours} h {mins} min of film"),
               font=font("medium", 54), fill=INK)
        y += 84
        if r.get("time_fun"):
            for line in _wrap(d, r["time_fun"], font("regular", 40), W - 2 * MARGIN):
                d.text((MARGIN, y), line, font=font("regular", 40), fill=MUTED)
                y += 54
            y += 20

    if r.get("delta_text"):
        d.rounded_rectangle([MARGIN, y + 20, W - MARGIN, y + 130], radius=28, fill=None,
                            outline=ACCENT, width=3)
        d.text((MARGIN + 40, y + 75), r["delta_text"], font=font("medium", 40), fill=ACCENT, anchor="lm")

    _footer(d, page, r.get("footer"))
    return _to_bytes(img)


def film_of_month(r: dict, poster: Image.Image | None, page: str) -> bytes:
    img = _background()
    d = ImageDraw.Draw(img)
    best = r["best"]
    _kicker(d, r.get("best_kicker", "Фильм месяца"))

    pw, ph = 600, 900
    px, py = (W - pw) // 2, 200
    if poster is not None:
        p = _rounded(poster.convert("RGB").resize((pw, ph), Image.LANCZOS), 36)
        shadow = Image.new("L", (W, H), 0)
        ImageDraw.Draw(shadow).rounded_rectangle([px + 10, py + 30, px + pw + 10, py + ph + 30], 36, fill=150)
        img.paste(Image.new("RGB", (W, H), (0, 0, 0)), mask=shadow.filter(ImageFilter.GaussianBlur(30)))
        img.paste(p, (px, py), p)
    else:
        d.rounded_rectangle([px, py, px + pw, py + ph], 36, fill=(40, 36, 80))
        d.text((W // 2, py + ph // 2), "КиноКот", font=font("black", 72), fill=MUTED, anchor="mm")

    d = ImageDraw.Draw(img)
    y = py + ph + 70
    for line in _wrap(d, best["title"], font("black", 72), W - 2 * MARGIN, max_lines=2):
        d.text((W // 2, y), line, font=font("black", 72), fill=INK, anchor="ma")
        y += 86
    meta = " · ".join(str(x) for x in (best.get("year"), best.get("genre")) if x)
    if meta:
        d.text((W // 2, y + 6), meta, font=font("medium", 40), fill=MUTED, anchor="ma")
        y += 70
    d.text((W // 2, y + 20), tr(f"твоя оценка {best['rating']}/10", f"your rating {best['rating']}/10"),
           font=font("bold", 52), fill=ACCENT, anchor="ma")

    if r.get("discovery"):
        disc = r["discovery"]
        box_top = H - 330
        d.rounded_rectangle([MARGIN, box_top, W - MARGIN, box_top + 160], 28, fill=None,
                            outline=MUTED, width=2)
        d.text((MARGIN + 40, box_top + 30), r.get("discovery_label", "ОТКРЫТИЕ МЕСЯЦА"), font=font("bold", 28),
               fill=MUTED)
        line = _wrap(d, f"{disc['title']} — {disc['rating']}/10", font("bold", 44), W - 2 * MARGIN - 80, 1)[0]
        d.text((MARGIN + 40, box_top + 80), line, font=font("bold", 44), fill=INK)

    _footer(d, page, r.get("footer"))
    return _to_bytes(img)


def numbers(r: dict, page: str) -> bytes:
    img = _background()
    d = ImageDraw.Draw(img, "RGBA")
    _kicker(d, r.get("numbers_kicker", "Цифры месяца"))

    cards = [c for c in r["cards"] if c]
    y = 210
    gap = 34
    card_h = min(230, (H - 210 - 220 - gap * (len(cards) - 1)) // max(len(cards), 1))
    for label, value, note in cards:
        d.rounded_rectangle([MARGIN, y, W - MARGIN, y + card_h], 32, fill=CARD)
        d.text((MARGIN + 44, y + 36), label.upper(), font=font("bold", 28), fill=MUTED)
        value_font = font("black", 60)
        value_line = _wrap(d, value, value_font, W - 2 * MARGIN - 88, 1)[0]
        d.text((MARGIN + 44, y + 82), value_line, font=value_font, fill=INK)
        if note:
            note_line = _wrap(d, note, font("medium", 34), W - 2 * MARGIN - 88, 1)[0]
            d.text((MARGIN + 44, y + 162), note_line, font=font("medium", 34), fill=ACCENT)
        y += card_h + gap

    _footer(d, page, r.get("footer"))
    return _to_bytes(img)


def short(r: dict) -> bytes:
    """Один слайд для месяца с 1–2 фильмами."""
    img = _background()
    d = ImageDraw.Draw(img)
    _kicker(d, r.get("kicker") or f"Кино-итоги · {r['period_label']}")
    y = 240
    for line in r.get("title_lines") or (f"Твой {r['month_nom']}", "в кино"):
        d.text((MARGIN, y), line, font=font("black", 116), fill=INK)
        y += 132
    y += 100
    for f in r["film_list"]:
        for line in _wrap(d, f["title"], font("black", 64), W - 2 * MARGIN, 2):
            d.text((MARGIN, y), line, font=font("black", 64), fill=INK)
            y += 78
        if f.get("rating"):
            d.text((MARGIN, y), tr(f"твоя оценка {f['rating']}/10", f"your rating {f['rating']}/10"),
                   font=font("bold", 44), fill=ACCENT)
            y += 70
        y += 60
    d.text((MARGIN, y + 20), tr("Посмотри ещё пару фильмов —", "Watch a couple more films —"),
           font=font("medium", 42), fill=MUTED)
    d.text((MARGIN, y + 80), tr("и итоги станут интереснее", "and your recap gets better"),
           font=font("medium", 42), fill=MUTED)
    _footer(d, "1/1", r.get("footer"))
    return _to_bytes(img)


def top_films(r: dict, posters: list[Image.Image | None], page: str) -> bytes:
    """Топ фильмов периода: до 5 строк «место · постер · название · оценка»."""
    img = _background()
    d = ImageDraw.Draw(img, "RGBA")
    _kicker(d, r.get("top_kicker", "Топ года"))
    rows = r["top"][:5]
    y, pw, ph = 220, 167, 250
    for i, (f, poster) in enumerate(zip(rows, posters, strict=False), start=1):
        d.rounded_rectangle([MARGIN, y, W - MARGIN, y + ph + 20], 32, fill=CARD)
        d.text((MARGIN + 40, y + ph // 2 + 10), str(i), font=font("black", 96), fill=ACCENT, anchor="lm")
        px = MARGIN + 140
        if poster is not None:
            p = _rounded(poster.convert("RGB").resize((pw, ph), Image.LANCZOS), 18)
            img.paste(p, (px, y + 10), p)
            d = ImageDraw.Draw(img, "RGBA")
        else:
            d.rounded_rectangle([px, y + 10, px + pw, y + 10 + ph], 18, fill=(40, 36, 80))
        tx, tw = px + pw + 40, W - MARGIN - (px + pw + 40) - 30
        lines = _wrap(d, f["title"], font("black", 50), tw, 2)
        ty = y + (40 if len(lines) == 1 else 14)
        for line in lines:
            d.text((tx, ty), line, font=font("black", 50), fill=INK)
            ty += 62
        meta = " · ".join(str(x) for x in (f.get("year"),) if x)
        if meta:
            d.text((tx, ty + 4), meta, font=font("medium", 34), fill=MUTED)
            ty += 50
        if f.get("rating"):
            d.text((tx, ty + 14), f"★ {f['rating']}/10", font=font("bold", 40), fill=ACCENT)
        y += ph + 20 + 24
        if y + ph > H - 180:
            break
    _footer(d, page, r.get("footer"))
    return _to_bytes(img)
