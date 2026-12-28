"""Contenu d'une configuration interne du clavier : 12 500 octets, relevés des captures de SteelSeries GG."""

from __future__ import annotations

from . import protocol as P
from .keys import ANALOG_KEYS

# Touche de chaque emplacement des tables. Les 70 premiers sont les touches analogiques.
ORDER = (
    53, 30, 31, 32, 33, 34, 35, 36, 37, 38, 39, 45, 46, 137, 43, 20, 26, 8, 21, 23, 28, 24, 12, 18, 19, 47, 48, 49, 57,
    4, 22, 7, 9, 10, 11, 13, 14, 15, 51, 52, 50, 40, 225, 100, 29, 27, 6, 25, 5, 17, 16, 54, 55, 56, 135, 229, 224,
    227, 226, 139, 44, 138, 136, 230, 231, 240, 228, 42, 0, 0, 41, 58, 59, 60, 61, 62, 63, 64, 65, 66, 67, 68, 69, 73,
    74, 75, 76, 77, 78, 82, 80, 81, 79, 0, 245, 246, 247, 241, 254, 255,
)
NAME, BASE, FN, DEVICE_SCHEMA = 4, 80, 580, 1080
ACT_H, ACT_L, DEEP_H, DEEP_L, MODE, SENS, DEEP = 1084, 1154, 1306, 1376, 1446, 1516, 1660
OLED, PAIRS, PAIRS_ON, CRC = 2010, 2650, 2700, 12320

_TABLE = []
for _i in range(256):
    _c = _i << 24
    for _ in range(8):
        _c = (_c << 1 ^ (0x04C11DB7 if _c & 0x80000000 else 0)) & 0xFFFFFFFF
    _TABLE.append(_c)


def checksum(data: bytes) -> int:
    """CRC-32 matériel des STM32 : mots de 32 bits petit-boutistes, octet de poids fort d'abord."""
    crc = 0xFFFFFFFF
    for i in range(0, len(data), 4):
        for byte in reversed(data[i:i + 4]):
            crc = (crc << 8 & 0xFFFFFFFF) ^ _TABLE[crc >> 24 ^ byte]
    return crc


def valid(blob: bytes) -> bool:
    """Complet, intact et au format connu (firmware 1.19.x)."""
    return (len(blob) == P.SLOT_LEN and blob[0] == 3 and blob[DEVICE_SCHEMA] == 8
            and int.from_bytes(blob[CRC:CRC + 4], "little") == checksum(blob[:CRC]))


def find_checksum(blob: bytes) -> int | None:
    """Position de la somme de contrôle, quel que soit le format : preuve que la lecture est complète et exacte.

    Les anciens firmwares (1.17) rangent une configuration plus courte que les 1.19."""
    crc = 0xFFFFFFFF
    for i in range(0, len(blob) - 3, 4):
        if i >= 1000 and int.from_bytes(blob[i:i + 4], "little") == crc:
            return i
        for byte in reversed(blob[i:i + 4]):
            crc = (crc << 8 & 0xFFFFFFFF) ^ _TABLE[crc >> 24 ^ byte]
    return None


def name(blob: bytes) -> str:
    return blob[NAME:NAME + 24].split(b"\0", 1)[0].decode("utf-8", "replace")


def seal(blob: bytearray) -> bytes:
    blob[CRC:CRC + 4] = checksum(bytes(blob[:CRC])).to_bytes(4, "little")
    return bytes(blob)


def build(old: bytes, title: str, analog: dict | None, layers: dict[int, dict[int, tuple[int, int]]] | None,
          deep_at: dict[int, int], fn_base: dict[int, tuple[int, ...]] | None, oled: bytes | None,
          model: P.Model = P.TKL_2023) -> bytes:
    """Nouvelle configuration à partir de l'ancienne ; ce qu'on ne connaît pas reste tel quel."""
    if not valid(old):
        raise ValueError("configuration illisible ou format inconnu : rien n'a été écrit")
    b = bytearray(old)
    raw = title.encode()[:23]
    b[NAME:NAME + 24] = raw.decode("utf-8", "ignore").encode().ljust(24, b"\0")
    if analog:
        for i, hid in enumerate(ORDER[:70]):
            if hid not in ANALOG_KEYS:
                continue
            k = analog["keys"].get(str(hid), analog["default"])
            b[ACT_H + i], b[ACT_L + i] = model.table[k["act"] - 1]
            b[MODE + i], b[SENS + i] = k["mode"], k["sens"]
        b[PAIRS_ON] = int(analog["rapid_tap"])
        b[PAIRS:PAIRS + 50] = b"".join(bytes((*p, 0, 0)) for p in analog["pairs"]).ljust(50, b"\0")
    if layers is not None:
        for i, hid in enumerate(ORDER):
            if hid in P.MAPPING_KEYS:
                f, c = layers[P.BASE].get(hid, (P.KEYBOARD, hid))
                b[BASE + 5 * i:BASE + 5 * i + 5] = bytes((f, c, 0, 0, 0))
                entry = (*layers[P.FN][hid], 0, 0, 0) if hid in layers[P.FN] else (fn_base or {}).get(hid)
                if entry is not None:
                    b[FN + 5 * i:FN + 5 * i + 5] = bytes(entry)
            if i < 70 and hid in ANALOG_KEYS:
                f, c = layers[P.DEEP].get(hid, (0, 0))
                b[DEEP + 5 * i:DEEP + 5 * i + 5] = bytes((f, c, 0, 0, 0))
                b[DEEP_H + i], b[DEEP_L + i] = model.table[deep_at[hid] - 1] if hid in deep_at else (0, 0)
    if oled is not None:
        b[OLED:OLED + P.OLED_BYTES] = P.by_columns(oled) if model.oled_columns else oled
    return seal(b)
