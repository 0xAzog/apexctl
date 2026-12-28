"""Effets lumineux, calculés sur le PC et envoyés image par image.

Trois couches : l'effet de fond, la réaction à la frappe par-dessus, puis les touches réservées (Verr Maj, jeu).
"""

from __future__ import annotations

import colorsys
import math
import os
from functools import lru_cache

from .config import rgb
from .keys import LIGHT_KEYS

STOPS = ("gradient", "shift", "breathing", "reflect", "audio")  # effets à plusieurs couleurs
ANIMATED = ("breathing", "shift", "reflect", "wave", "spectrum", "ripple", "pressure", "audio", "image")
FPS = 25
FLASH, RIPPLE = 0.6, 1.1  # durée des réactions, en secondes


def _mix(a, b, f: float):
    return tuple(x + (y - x) * f for x, y in zip(a, b, strict=True))


def _reaction(kind: str, pos, hid: int, presses, t: float) -> float:
    """Intensité 0 à 1 de la réaction sur une touche."""
    best = 0.0
    x, y = pos[hid]
    for source, at in presses:
        age = t - at
        if kind == "flash":
            if source == hid and 0 <= age < FLASH:
                best = max(best, 1 - age / FLASH)
        elif 0 <= age < RIPPLE and source in pos:
            px, py = pos[source]
            d = math.hypot((x - px) * 2.9, y - py)
            best = max(best, max(0.0, 1 - abs(d - age * 1.7) / 0.22) * (1 - age / RIPPLE))
    return best


def sample(stops, at: float) -> tuple[float, ...]:
    """Couleur du dégradé à la position `at` ; il se referme sur lui-même, sans cassure."""
    at %= 1.0
    marks = [(p / 100, c) for p, c in stops]
    if len(marks) == 1:
        return marks[0][1]
    before, after = (marks[-1][0] - 1, marks[-1][1]), marks[0]
    for i, mark in enumerate(marks):
        if mark[0] > at:
            after = mark
            break
        before = mark
        after = marks[i + 1] if i + 1 < len(marks) else (marks[0][0] + 1, marks[0][1])
    span = after[0] - before[0]
    return _mix(before[1], after[1], (at - before[0]) / span if span > 0 else 0.0)


GRID = (37, 13)  # deux points par touche


@lru_cache(maxsize=4)
def _frames(path: str, _stamp: int) -> tuple[list[tuple[float, bytes]], float]:
    from PIL import Image, ImageOps, ImageSequence
    out, end = [], 0.0
    with Image.open(path) as src:
        for i, f in enumerate(ImageSequence.Iterator(src)):
            if i >= 300:
                break
            rgba = ImageOps.exif_transpose(f).convert("RGBA")
            flat = Image.alpha_composite(Image.new("RGBA", rgba.size, "black"), rgba).convert("RGB")
            end += max(0.03, f.info.get("duration", 100) / 1000)
            out.append((end, ImageOps.fit(flat, GRID, Image.Resampling.BOX).tobytes()))
    return out, end


def picture(path: str, t: float) -> bytes | None:
    """Image à l'instant `t` d'un fichier fixe ou animé, réduite à la grille des touches ; None si illisible."""
    try:
        frames, end = _frames(path, os.stat(path).st_mtime_ns)
    except (OSError, ValueError, SyntaxError):
        return None
    at = t % end if end else 0
    return next((data for stop, data in frames if at < stop), frames[-1][1])


def along(direction: str, x: float, y: float) -> float:
    """Avancée d'une touche dans le sens de l'effet, en largeurs de clavier."""
    v = y * 0.36
    if direction in ("out", "in"):
        d = math.hypot(x - 0.5, v - 0.18) * 1.7
        return d if direction == "out" else 1 - d
    return {"right": x, "left": 1 - x, "down": v, "up": 0.36 - v}[direction]


def frame(lighting: dict, pos: dict[int, tuple[float, float]], t: float, glow: dict[int, float] | None = None,
          presses=(), bands=None) -> dict[int, tuple[int, int, int]]:
    """Couleur de chaque touche à l'instant `t` (secondes)."""
    effect = lighting["effect"]
    level = lighting["brightness"] / 100
    cycles = t * (0.04 + 0.0076 * lighting["speed"])  # de 0,05 à 0,8 cycle par seconde
    length = 0.22 * 14 ** (lighting["size"] / 100)    # d'un cinquième à trois largeurs de clavier
    base = rgb(lighting["base"])
    stops = [(p, rgb(c)) for p, c in lighting["stops"]]
    own = {int(k): rgb(v) for k, v in lighting["keys"].items()}
    react = lighting["reactive"]
    react_color = rgb(react["color"])
    direction = lighting["direction"]
    breath = stops[int(cycles) % len(stops)][1]
    sweep = 1 - abs(1 - cycles % 2)  # aller-retour de 0 à 1

    shown = picture(lighting["image"], t) if effect == "image" and lighting["image"] else None

    def hue(h: float):
        return tuple(c * 255 for c in colorsys.hsv_to_rgb(h % 1.0, 1.0, 1.0))

    out = {}
    for hid in LIGHT_KEYS:
        x, y = pos[hid]
        color, gain, s = base, 1.0, along(direction, x, y)
        if effect == "off":
            gain = 0.0
        elif effect == "breathing":
            color, gain = breath, (1 - math.cos(2 * math.pi * cycles)) / 2
        elif effect == "gradient":
            color = sample(stops, s / length)
        elif effect == "shift":
            color = sample(stops, s / length - cycles)
        elif effect == "reflect":
            reach = 0.36 if direction in ("down", "up") else 1.0
            color = sample(stops, s / reach * 0.999)
            gain = 0.05 + 0.95 * math.exp(-(((s / reach - sweep * 1.2 + 0.1) / (0.05 + 0.25 * lighting["size"] / 100)) ** 2))
        elif effect == "wave":
            color = hue(s / length - cycles)
        elif effect == "spectrum":
            color = hue(cycles)
        elif effect == "ripple":
            d = math.hypot((x - 0.42) * 2.9, y - 0.55)
            gain = 0.12 + 0.88 * ((1 + math.cos(2 * math.pi * (d - cycles))) / 2) ** 2
        elif effect == "pressure":
            gain = 0.10 + 0.90 * (glow or {}).get(hid, 0.0)
        elif effect == "audio":
            band = (bands or [0.0])[min(len(bands or [0]) - 1, int(x * len(bands or [0])))]
            color = sample(stops, (1 - y) * 0.999)
            gain = min(1.0, max(0.04, (band - (1 - y)) * 5 + 0.5))
        elif effect == "image":
            i = 3 * (min(GRID[1] - 1, int(y * GRID[1])) * GRID[0] + min(GRID[0] - 1, int(x * GRID[0])))
            color = tuple(shown[i:i + 3]) if shown else (0, 0, 0)
        if effect != "off":  # une touche coloriée à part garde sa couleur dans tous les effets
            color = own.get(hid, color)
        color = tuple(c * gain for c in color)
        if presses and react["effect"] != "none":
            color = _mix(color, react_color, _reaction(react["effect"], pos, hid, presses, t))
        out[hid] = tuple(min(255, max(0, round(c * level))) for c in color)
    return out


# Ambiances toutes prêtes : (nom, réglages).
PRESETS = (
    ("Aurore", {"effect": "shift", "stops": [[0, "#00e5a0"], [35, "#2a7bff"], [70, "#a04bff"]], "size": 62, "speed": 26}),
    ("Coucher de soleil", {"effect": "gradient", "stops": [[0, "#ff2d6f"], [45, "#ff8a1f"], [80, "#ffd23f"]], "size": 60}),
    ("Océan", {"effect": "shift", "stops": [[0, "#003cff"], [40, "#00c8ff"], [70, "#00ffc8"]], "size": 70, "speed": 20,
               "direction": "left"}),
    ("Braises", {"effect": "shift", "stops": [[0, "#ff1e00"], [50, "#ff7a00"], [75, "#5a0800"]], "size": 34, "speed": 34,
                 "direction": "up"}),
    ("Néon", {"effect": "shift", "stops": [[0, "#ff00d4"], [33, "#ffe600"], [66, "#00d0ff"]], "size": 55, "speed": 45}),
    ("Glace", {"effect": "reflect", "stops": [[0, "#ffffff"], [50, "#6fd3ff"]], "size": 45, "speed": 40}),
    ("Pulsation", {"effect": "shift", "stops": [[0, "#7a2bff"], [55, "#12003a"]], "size": 40, "speed": 48,
                   "direction": "out"}),
    ("Arc-en-ciel", {"effect": "wave", "size": 56, "speed": 40}),
)
