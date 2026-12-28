"""Trames USB des Apex Pro TKL filaires : 2023 (1038:1628) et Gen 3 (1038:1642).

Fonctions pures : elles construisent des octets et n'envoient rien. Les formats viennent des captures
de SteelSeries GG publiées par https://github.com/Ven0m0/steelseriesgg-rs (MIT), faites sur ce modèle
en firmware 1.19.7.

Seules 02, 03 et B1 écrivent la mémoire flash (une des 5 configurations) ; device.py ne les envoie que par
`write_slot`, sur demande explicite. La région (75) et la mise à jour de firmware sont volontairement absentes.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Mapping, NamedTuple

from .keys import ANALOG_KEYS, LIGHT_KEYS, MAPPING_KEYS

VENDOR = 0x1038

FEATURE_LEN = 645  # octet report-ID + 644
OUTPUT_LEN = 65    # octet report-ID + 64
OLED_W, OLED_H, OLED_BYTES = 128, 40, 640

MODE_NORMAL, MODE_RAPID_TRIGGER, MODE_PROTECTION = 0, 2, 3
MAX_PAIRS = 5

# (seuil d'appui, seuil de relâchement) bruts du capteur, index = dixièmes de mm - 1. Table de GG.
ACTUATION = (
    (5, 5), (5, 4), (6, 5), (8, 6), (10, 8), (12, 10), (14, 12), (16, 14), (18, 16), (21, 18),
    (24, 21), (27, 24), (30, 27), (33, 29), (36, 33), (39, 36), (43, 40), (47, 42), (52, 47), (57, 52),
    (62, 57), (68, 62), (74, 68), (81, 74), (88, 81), (95, 87), (104, 95), (114, 104), (124, 114), (134, 123),
    (147, 134), (161, 147), (175, 161), (189, 174), (197, 189), (206, 197), (215, 206), (224, 215), (224, 217),
    (224, 219),
)

# Même chose pour la Gen 3 : ses capteurs ont une autre échelle.
ACTUATION_GEN3 = (
    (4, 4), (4, 3), (5, 4), (7, 5), (8, 7), (10, 8), (11, 10), (13, 11), (15, 13), (17, 15),
    (19, 17), (22, 19), (24, 22), (27, 24), (30, 27), (34, 30), (37, 34), (40, 37), (44, 40), (49, 44),
    (54, 49), (59, 54), (65, 59), (72, 65), (79, 72), (86, 79), (94, 86), (103, 94), (113, 103), (124, 113),
    (136, 124), (148, 136), (164, 148), (180, 164), (189, 180), (199, 189), (209, 199), (219, 209), (219, 211), (219, 213),
)


@dataclass(frozen=True)
class Model:
    pid: int
    name: str
    table: tuple[tuple[int, int], ...]
    oled_columns: bool = False         # écran rangé par colonnes de 8 pixels, et non ligne par ligne
    lights: tuple[int, ...] = LIGHT_KEYS
    adc_full: int = 3500               # capteur brut à fond de course, affiné ensuite touche par touche
    firmwares: tuple[str, ...] = ("1.19.7",)  # versions essayées sur un vrai clavier
    flash: bool = True                 # écriture des configurations internes déjà vérifiée sur ce modèle


TKL_2023 = Model(0x1628, "Apex Pro TKL (2023)", ACTUATION)
TKL_GEN3 = Model(0x1642, "Apex Pro TKL Gen 3", ACTUATION_GEN3, oled_columns=True, lights=(*LIGHT_KEYS, 0xFB),
                 adc_full=2930,  # mesuré : 267 au repos, 2946 à fond
                 firmwares=("1.17.7", "1.19.7"), flash=False)
MODELS = {m.pid: m for m in (TKL_2023, TKL_GEN3)}


class Report(NamedTuple):
    feature: bool
    data: bytes


def _feature(*body: int) -> Report:
    if len(body) > FEATURE_LEN - 1:
        raise ValueError("trame trop longue")
    return Report(True, bytes((0, *body)).ljust(FEATURE_LEN, b"\0"))


def _output(*body: int) -> Report:
    if len(body) > OUTPUT_LEN - 1:
        raise ValueError("trame trop longue")
    return Report(False, bytes((0, *body)).ljust(OUTPUT_LEN, b"\0"))


# --- éclairage -------------------------------------------------------------------------------------
def lighting(colors: Mapping[int, tuple[int, int, int]], keys: tuple[int, ...] = LIGHT_KEYS) -> Report:
    """Couleur de chaque touche ; une touche absente de `colors` est éteinte."""
    body = [0x40, len(keys)]
    for hid in keys:
        body += (hid, *colors.get(hid, (0, 0, 0)))
    return _feature(*body)


def lighting_release() -> Report:
    """Rend l'éclairage au profil enregistré dans le clavier."""
    return _output(0x41)


# --- touches analogiques ---------------------------------------------------------------------------
def _per_key(values: Mapping[int, int], allowed) -> list[int]:
    if set(values) != set(ANALOG_KEYS):
        raise ValueError("il faut une valeur pour chacune des 68 touches analogiques")
    bad = [v for v in values.values() if v not in allowed]
    if bad:
        raise ValueError(f"valeur hors limites : {bad[0]}")
    return [b for hid in ANALOG_KEYS for b in (hid, values[hid])]


def actuation(tenths: Mapping[int, int], table=ACTUATION) -> Report:
    """Point d'actuation de chaque touche, en dixièmes de mm (1 à 40)."""
    _per_key(tenths, range(1, 41))
    body = [0x38, 0x61, len(ANALOG_KEYS), 0x00]
    for hid in ANALOG_KEYS:
        body += (hid, *table[tenths[hid] - 1])
    return _feature(*body)


def release_mode(modes: Mapping[int, int]) -> Report:
    allowed = (MODE_NORMAL, MODE_RAPID_TRIGGER, MODE_PROTECTION)
    return _feature(0x38, 0x62, len(ANALOG_KEYS), *_per_key(modes, allowed))


def rapid_trigger_sensitivity(tenths: Mapping[int, int]) -> Report:
    return _feature(0x38, 0x65, len(ANALOG_KEYS), *_per_key(tenths, range(1, 41)))


def rapid_tap_enable(on: bool) -> Report:
    return _output(0x38, 0x66, int(bool(on)))


def rapid_tap_pairs(pairs: Iterable[tuple[int, int, int]]) -> Report:
    """Paires (touche 1, touche 2, mode 0-3). Comme GG, la trame porte toujours 10 emplacements."""
    pairs = list(pairs)
    if len(pairs) > MAX_PAIRS:
        raise ValueError(f"{MAX_PAIRS} paires au maximum")
    used = [hid for a, b, _ in pairs for hid in (a, b)]
    if len(set(used)) != len(used):
        raise ValueError("une touche ne peut servir que dans une seule paire")
    if any(hid not in ANALOG_KEYS for hid in used) or any(m not in range(4) for *_, m in pairs):
        raise ValueError("paire Rapid Tap invalide")
    body = [0x38, 0x67, 10]
    for i in range(10):
        a, b, mode = pairs[i] if i < len(pairs) else (0, 0, 0)
        body += (i, a, b, mode, 0, 0)
    return _output(*body)


def second_actuation(tenths: Mapping[int, int], table=ACTUATION) -> Report:
    """Second point d'actuation (appui profond) ; les touches absentes n'en ont pas."""
    if not set(tenths) <= set(ANALOG_KEYS) or any(v not in range(1, 41) for v in tenths.values()):
        raise ValueError("second point d'actuation invalide")
    body = [0x38, 0x61, len(ANALOG_KEYS), 0x02]
    for hid in ANALOG_KEYS:
        body += (hid, *(table[tenths[hid] - 1] if hid in tenths else (0, 0)))
    return _feature(*body)


# --- affectation des touches (en mémoire vive) -----------------------------------------------------
UNBOUND, KEYBOARD, CONSUMER = 0x00, 0x51, 0x61
FUNCTIONS = {UNBOUND, KEYBOARD, CONSUMER, *range(0x01, 0x06), 0x31, 0x32}  # 01-05 souris, 31/32 molette


BASE, FN, DEEP = 0, 1, 2  # couches : appui, Fn + touche, appui profond


def layer_keys(layer: int) -> tuple[int, ...]:
    return ANALOG_KEYS if layer == DEEP else MAPPING_KEYS


def key_mappings(actions: Mapping[int, tuple[int, int]], layer: int = BASE,
                 base: Mapping[int, tuple[int, ...]] | None = None) -> Report:
    """Action (fonction, code) des touches d'une couche. La trame porte toujours la couche entière : une touche
    absente reprend `base` si on la donne, sinon sa fonction normale (appui) ou rien (Fn, appui profond)."""
    keys = layer_keys(layer)
    if not set(actions) <= set(keys) or any(f not in FUNCTIONS for f, _ in actions.values()):
        raise ValueError("affectation invalide")
    if base is not None and set(base) != set(keys):
        raise ValueError("couche de départ incomplète")
    body = [0x36, layer, len(keys)]
    for hid in keys:
        if hid in actions:
            entry = (*actions[hid], 0, 0, 0)
        elif base is not None:
            entry = tuple(base[hid])
        else:
            entry = (KEYBOARD, hid, 0, 0, 0) if layer == BASE else (0, 0, 0, 0, 0)
        body += (hid, *entry)
    return _feature(*body)


def mappings_query(layer: int) -> Report:
    keys = layer_keys(layer)
    return _feature(0xB6, layer, len(keys), *(b for h in keys for b in (h, 0, 0, 0, 0, 0)))


def parse_mappings(reply: bytes, layer: int) -> dict[int, tuple[int, ...]] | None:
    """Relecture d'une couche. L'octet report-ID peut manquer : la réponse se repère à la suite des touches."""
    keys = layer_keys(layer)
    if 0xB6 not in reply[:2]:
        return None
    for at in (5, 4):
        body = reply[at:at + 6 * len(keys)]
        if tuple(body[::6]) == keys:
            return {h: tuple(body[i * 6 + 1:i * 6 + 6]) for i, h in enumerate(keys)}
    return None


# --- configurations enregistrées dans le clavier ----------------------------------------------------
SLOTS, SLOT_LEN, CHUNK = 5, 12500, 500


def _slot(slot: int) -> int:
    if slot not in range(SLOTS):
        raise ValueError("configuration de 0 à 4")
    return slot


def slot_query(slot: int, offset: int) -> Report:
    return _feature(0x83, 1, 0x80 + _slot(slot), *CHUNK.to_bytes(2, "little"), *offset.to_bytes(4, "little"))


def parse_slot(reply: bytes) -> bytes | None:
    """`00 83 00` puis 500 octets, avec ou sans report-ID."""
    for head in (b"\0\x83\0", b"\x83\0"):
        if reply.startswith(head) and len(reply) >= len(head) + CHUNK:
            return reply[len(head):len(head) + CHUNK]
    return None


def slot_erase(slot: int) -> Report:
    """Efface une configuration en mémoire flash : toujours suivi des 25 `slot_chunk` et de `slot_commit`."""
    return _output(0x02, 1, 0x80 + _slot(slot))


def slot_chunk(slot: int, offset: int, data: bytes) -> Report:
    if len(data) != CHUNK:
        raise ValueError("bloc de 500 octets attendu")
    return _feature(0x03, 1, 0x80 + _slot(slot), *CHUNK.to_bytes(2, "little"), *offset.to_bytes(4, "little"), *data)


def slot_commit(slot: int) -> Report:
    return _output(0xB1, _slot(slot))


def slot_load(slot: int) -> Report:
    return _output(0xB2, _slot(slot))


def slot_loaded() -> Report:
    """GG envoie toujours `34 00` après un chargement."""
    return _output(0x34, 0)


# --- écran OLED ------------------------------------------------------------------------------------
def by_columns(frame: bytes) -> bytes:
    """Range une image pour la Gen 3 : 5 bandes de 128 octets, chacun 8 pixels verticaux, bit 0 en haut."""
    out = bytearray(OLED_BYTES)
    for i, byte in enumerate(frame):
        y, x = i // 16, i % 16 * 8
        for bit in range(8):
            if byte & 0x80 >> bit:
                out[y // 8 * OLED_W + x + bit] |= 1 << y % 8
    return bytes(out)


def oled(frame: bytes, columns: bool = False) -> Report:
    """Image 128x40, 1 bit par pixel, ligne par ligne, bit de poids fort à gauche."""
    if len(frame) != OLED_BYTES:
        raise ValueError("une image OLED fait 640 octets")
    if columns:
        frame = by_columns(frame)
    return _feature(0x1F, 0x81, *frame)


def oled_release() -> Report:
    return _output(0x1F, 0x82)


# --- lecture ---------------------------------------------------------------------------------------
def sensor_query(hids: Iterable[int]) -> Report:
    """Valeur brute des capteurs de quelques touches ; commande en lecture seule."""
    hids = list(hids)
    return _output(0xF3, 0x50, len(hids), *(b for h in hids for b in (h, 0, 0)))


def parse_sensors(reply: bytes, hids: Iterable[int]) -> dict[int, int] | None:
    """`f3 00 50 n (touche, valeur u16 LE) x n` ; None si ce n'est pas la réponse attendue."""
    hids = list(hids)
    if reply[:1] == b"\0":
        reply = reply[1:]
    body = reply[4:4 + 3 * len(hids)]
    if reply[:4] != bytes((0xF3, 0, 0x50, len(hids))) or list(body[::3]) != hids:
        return None
    out = {h: body[i * 3 + 1] | body[i * 3 + 2] << 8 for i, h in enumerate(hids)}
    return out if max(out.values()) <= 4095 else None


def firmware_query() -> Report:
    return _output(0x90, 0x00)


def parse_firmware(reply: bytes) -> str | None:
    """`90 00 "1.19.7"`, avec ou sans octet report-ID devant."""
    if reply[:1] == b"\0":
        reply = reply[1:]
    if reply[:2] != b"\x90\x00":
        return None
    text = reply[2:].split(b"\0", 1)[0].decode("ascii", "replace")
    return text if text[:1].isdigit() else None
