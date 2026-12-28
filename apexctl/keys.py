"""Touches du clavier : codes HID, position physique, étiquettes par disposition."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Key:
    hid: int
    x: float
    y: float
    w: float = 1.0
    h: float = 1.0


# Codes HID que SteelSeries GG envoie dans la trame d'éclairage (capture USB, ordre d'origine).
GG_LIGHT_KEYS = (
    *range(0x04, 0x28), 0x29, *range(0x2A, 0x31), *range(0x33, 0x46), *range(0x49, 0x53),
    *range(0xE0, 0xE6), 0xE7, 0xF0, 0x28, 0x31, 0xE6,
)
# Touches propres aux claviers ISO (« * µ » et « < > » en AZERTY). Le clavier ignore celles qu'il n'a pas.
LIGHT_KEYS = (*GG_LIGHT_KEYS, 0x32, 0x64)

# Touches à effet Hall : les seules dont l'actuation se règle. Échap, F1-F12 et le bloc de
# navigation sont des touches classiques.
ANALOG_KEYS = tuple(sorted((
    0x35, 0x1E, 0x1F, 0x20, 0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x2D, 0x2E, 0x89,
    0x2B, 0x14, 0x1A, 0x08, 0x15, 0x17, 0x1C, 0x18, 0x0C, 0x12, 0x13, 0x2F, 0x30, 0x31,
    0x39, 0x04, 0x16, 0x07, 0x09, 0x0A, 0x0B, 0x0D, 0x0E, 0x0F, 0x33, 0x34, 0x32, 0x28,
    0xE1, 0x64, 0x1D, 0x1B, 0x06, 0x19, 0x05, 0x11, 0x10, 0x36, 0x37, 0x38, 0x87, 0xE5,
    0xE0, 0xE3, 0xE2, 0x8B, 0x2C, 0x8A, 0x88, 0xE6, 0xE7, 0xF0, 0xE4, 0x2A,
)))

# Touches réaffectables, dans l'ordre où le clavier les attend.
MAPPING_KEYS = (*range(0x04, 0x46), *range(0x49, 0x53), 0x64, *range(0x87, 0x8C), *range(0xE0, 0xE8), 0xF0)

# Code clavier Linux (evdev) de chaque usage HID.
EVDEV = {
    **dict(zip(range(0x04, 0x1E), (30, 48, 46, 32, 18, 33, 34, 35, 23, 36, 37, 38, 50, 49, 24, 25, 16, 19, 31, 20,
                                   22, 47, 17, 45, 21, 44))),
    **{0x1E + i: 2 + i for i in range(10)},
    **dict(zip(range(0x28, 0x3A), (28, 1, 14, 15, 57, 12, 13, 26, 27, 43, 43, 39, 40, 41, 51, 52, 53, 58))),
    **{0x3A + i: 59 + i for i in range(10)}, 0x44: 87, 0x45: 88, 0x46: 99, 0x47: 70, 0x48: 119,
    0x49: 110, 0x4A: 102, 0x4B: 104, 0x4C: 111, 0x4D: 107, 0x4E: 109, 0x4F: 106, 0x50: 105, 0x51: 108, 0x52: 103,
    0x64: 86, **{0x68 + i: 183 + i for i in range(12)},
    0xE0: 29, 0xE1: 42, 0xE2: 56, 0xE3: 125, 0xE4: 97, 0xE5: 54, 0xE6: 100, 0xE7: 126,
}
# F13 à F24 : absentes du clavier, elles servent de signal pour lancer une macro sur le PC.
SPARE_KEYS = tuple(range(0x68, 0x74))


def _row(y: float, x: float, hids) -> list[Key]:
    return [Key(h, x + i, y) for i, h in enumerate(hids)]


def _common() -> list[Key]:
    k = [Key(0x29, 0, 0)]
    k += _row(0, 2, range(0x3A, 0x3E)) + _row(0, 6.5, range(0x3E, 0x42)) + _row(0, 11, range(0x42, 0x46))
    k += _row(1.25, 0, (0x35, *range(0x1E, 0x28), 0x2D, 0x2E)) + [Key(0x2A, 13, 1.25, 2)]
    k += [Key(0x2B, 0, 2.25, 1.5)]
    k += _row(2.25, 1.5, (0x14, 0x1A, 0x08, 0x15, 0x17, 0x1C, 0x18, 0x0C, 0x12, 0x13, 0x2F, 0x30))
    k += [Key(0x39, 0, 3.25, 1.75)]
    k += _row(3.25, 1.75, (0x04, 0x16, 0x07, 0x09, 0x0A, 0x0B, 0x0D, 0x0E, 0x0F, 0x33, 0x34))
    k += _row(4.25, 2.25, (0x1D, 0x1B, 0x06, 0x19, 0x05, 0x11, 0x10, 0x36, 0x37, 0x38))
    k += [Key(0xE5, 12.25, 4.25, 2.75)]
    x = 0.0
    for hid, w in ((0xE0, 1.25), (0xE3, 1.25), (0xE2, 1.25), (0x2C, 6.25),
                   (0xE6, 1.25), (0xE7, 1.25), (0xF0, 1.25), (0xE4, 1.25)):
        k.append(Key(hid, x, 5.25, w))
        x += w
    k += _row(1.25, 15.25, (0x49, 0x4A, 0x4B)) + _row(2.25, 15.25, (0x4C, 0x4D, 0x4E))
    k += [Key(0x52, 16.25, 4.25)] + _row(5.25, 15.25, (0x50, 0x51, 0x4F))
    return k


ISO_KEYS = tuple(_common() + [
    Key(0x32, 12.75, 3.25), Key(0x28, 13.5, 2.25, 1.5, 2),
    Key(0xE1, 0, 4.25, 1.25), Key(0x64, 1.25, 4.25),
])
ANSI_KEYS = tuple(_common() + [
    Key(0x31, 13.5, 2.25, 1.5), Key(0x28, 12.75, 3.25, 2.25), Key(0xE1, 0, 4.25, 2.25),
])

_BASE = {
    0x29: "Échap", 0x2A: "⌫", 0x2B: "Tab", 0x28: "Entrée", 0x2C: "", 0x39: "Verr Maj",
    0xE0: "Ctrl", 0xE1: "Maj", 0xE2: "Alt", 0xE3: "Super", 0xE4: "Ctrl", 0xE5: "Maj",
    0xE6: "AltGr", 0xE7: "Super", 0xF0: "Fn",
    0x49: "Inser", 0x4A: "Début", 0x4B: "Pg↑", 0x4C: "Suppr", 0x4D: "Fin", 0x4E: "Pg↓",
    0x4F: "→", 0x50: "←", 0x51: "↓", 0x52: "↑",
    **{0x3A + i: f"F{i + 1}" for i in range(12)},
    **{0x04 + i: chr(65 + i) for i in range(26)},
}
_QWERTY = {
    **_BASE, **{0x1E + i: "1234567890"[i] for i in range(10)},
    0x35: "`", 0x2D: "-", 0x2E: "=", 0x2F: "[", 0x30: "]", 0x31: "\\", 0x32: "#",
    0x33: ";", 0x34: "'", 0x36: ",", 0x37: ".", 0x38: "/", 0x64: "\\",
}
_AZERTY = {
    **_BASE, **{0x1E + i: "&é\"'(-è_çà"[i] for i in range(10)},
    0x35: "²", 0x2D: ")", 0x2E: "=", 0x2F: "^", 0x30: "$", 0x32: "*", 0x31: "*",
    0x14: "A", 0x1A: "Z", 0x04: "Q", 0x1D: "W", 0x33: "M", 0x34: "ù",
    0x10: ",", 0x36: ";", 0x37: ":", 0x38: "!", 0x64: "<",
}

LAYOUTS = {
    "azerty": ("AZERTY (FR)", ISO_KEYS, _AZERTY),
    "qwerty-iso": ("QWERTY ISO", ISO_KEYS, _QWERTY),
    "qwerty-us": ("QWERTY US", ANSI_KEYS, _QWERTY),
}


def layout(name: str):
    """(nom affiché, touches, étiquettes) ; AZERTY si le nom est inconnu."""
    return LAYOUTS.get(name, LAYOUTS["azerty"])


# Centre horizontal/vertical de chaque touche, normalisé, pour les effets.
def positions(name: str) -> dict[int, tuple[float, float]]:
    pos = {k.hid: ((k.x + k.w / 2) / 18.25, (k.y + k.h / 2) / 6.25) for k in layout(name)[1]}
    for hid in LIGHT_KEYS:
        pos.setdefault(hid, (0.7, 0.5))
    return pos
