"""Dessin des pages de l'écran OLED 128x40, monochrome."""

from __future__ import annotations

import time
import unicodedata
from functools import lru_cache

from PIL import Image, ImageDraw, ImageFont, ImageOps, ImageSequence

from .protocol import OLED_H, OLED_W

SIZE = (OLED_W, OLED_H)
JOURS = ("lun.", "mar.", "mer.", "jeu.", "ven.", "sam.", "dim.")
_FONTS = ("/usr/share/fonts/TTF/DejaVuSans-Bold.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")
MAX_FRAMES = 300


@lru_cache(maxsize=None)
def _font(size: int):
    for path in _FONTS:
        try:
            return ImageFont.truetype(path, size), True
        except OSError:
            pass
    return ImageFont.load_default(size), False


def _draw(d: ImageDraw.ImageDraw, xy, text: str, size: int, anchor="lt") -> None:
    font, accents = _font(size)
    if not accents:  # la police de secours de Pillow n'a pas les accents
        text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    d.text(xy, text, fill=1, font=font, anchor=anchor)


def _width(text: str, size: int) -> float:
    return _font(size)[0].getlength(text)


def blank() -> tuple[Image.Image, ImageDraw.ImageDraw]:
    im = Image.new("1", SIZE)
    d = ImageDraw.Draw(im)
    d.fontmode = "1"
    return im, d


def _fit(text: str, size: int, width: int) -> str:
    if _width(text, size) <= width:
        return text
    while text and _width(text + "…", size) > width:
        text = text[:-1]
    return text.rstrip() + "…"


def monitor(stats: dict) -> Image.Image:
    im, d = blank()
    rows = (("CPU", stats.get("cpu"), stats.get("cpu_temp")),
            ("GPU", stats.get("gpu"), stats.get("gpu_temp")),
            ("RAM", stats.get("ram"), None))
    for i, (name, load, temp) in enumerate(rows):
        y = 1 + i * 13
        _draw(d, (0, y + 1), name, 10)
        d.rectangle((29, y + 1, 66, y + 9), outline=1)
        if load is not None:
            d.rectangle((31, y + 3, 31 + round(33 * min(100, max(0, load)) / 100), y + 7), fill=1)
        _draw(d, (101, y + 1), "N/A" if load is None else f"{load:.0f}%", 10, "rt")
        if name == "RAM" and stats.get("ram_gb") is not None:
            _draw(d, (127, y + 1), f"{stats['ram_gb']:.0f}G", 10, "rt")
        elif temp is not None:
            _draw(d, (127, y + 1), f"{temp:.0f}°", 10, "rt")
    return im


def clock(now: time.struct_time) -> Image.Image:
    im, d = blank()
    _draw(d, (64, 1), time.strftime("%H:%M", now), 26, "mt")
    _draw(d, (64, 39), f"{JOURS[now.tm_wday]} {now.tm_mday:02d}/{now.tm_mon:02d}", 10, "mb")
    return im


def text(message: str) -> Image.Image:
    """Le plus grand corps qui tient, avec retour à la ligne."""
    im, d = blank()
    for size in (28, 24, 20, 16, 13, 11, 9):
        lines, ok = [], True
        for para in message.splitlines() or [""]:
            line = ""
            for word in para.split():
                trial = f"{line} {word}".strip()
                if _width(trial, size) <= OLED_W:
                    line = trial
                    continue
                lines.append(line)
                line = word
                ok &= _width(word, size) <= OLED_W
            lines.append(line)
        step = round(size * 1.12)
        if ok and step * len(lines) <= OLED_H + 2:
            break
    lines = lines[:OLED_H // step]
    top = (OLED_H - step * len(lines)) / 2 + step / 2
    for i, line in enumerate(lines):
        _draw(d, (64, round(top + i * step)), _fit(line, size, OLED_W), size, "mm")
    return im


def media(track: dict | None) -> Image.Image:
    if not track:
        return text("Aucune musique")
    im, d = blank()
    _draw(d, (0, 2), _fit(track["title"], 13, OLED_W), 13)
    _draw(d, (0, 20), _fit(track["artist"], 10, OLED_W), 10)
    d.line((0, 36, 127, 36), fill=1)
    if track.get("progress") is not None:
        d.rectangle((0, 34, round(127 * track["progress"]), 38), fill=1)
    return im


def load_image(path: str) -> list[tuple[Image.Image, float]]:
    """Images (et durées) d'un fichier fixe ou d'un GIF animé, ajustées à l'écran."""
    out = []
    with Image.open(path) as src:
        for i, f in enumerate(ImageSequence.Iterator(src)):
            if i >= MAX_FRAMES:
                break
            rgba = ImageOps.exif_transpose(f).convert("RGBA")
            flat = Image.alpha_composite(Image.new("RGBA", rgba.size, "black"), rgba).convert("L")
            out.append((ImageOps.pad(flat, SIZE, color=0).convert("1"),
                        max(0.1, f.info.get("duration", 100) / 1000)))
    return out


def pack(im: Image.Image, invert: bool = False) -> bytes:
    if im.size != SIZE or im.mode != "1":
        raise ValueError("image 128x40 monochrome attendue")
    data = im.tobytes()
    # sur les octets : ImageChops.invert laisse allumés les pixels dessinés, qui valent 1 et non 255
    return bytes(b ^ 0xFF for b in data) if invert else data
