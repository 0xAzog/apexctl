"""Enfoncement des touches en temps réel, lu sur les capteurs à effet Hall."""

from __future__ import annotations

import os
import time
from bisect import bisect_left

from . import protocol as P
from .config import runtime_dir
from .keys import ANALOG_KEYS

CHUNK = 14            # touches par lecture, comme dans la mesure faite sur ce modèle
REST = 360            # valeur brute de repos supposée si la touche est déjà enfoncée


def to_tenths(level: float, table=P.ACTUATION) -> float:
    """Niveau sur l'échelle des seuils d'actuation du modèle -> dixièmes de mm. C'est une estimation."""
    if level <= 1.5:
        return 0.0
    if level >= table[-1][0]:
        return 40.0
    curve = sorted({0: 0, **{h: i + 1 for i, (h, _) in enumerate(table)}}.items())
    i = bisect_left(curve, (level, 0))
    (x0, y0), (x1, y1) = curve[i - 1], curve[i]
    return y0 + (y1 - y0) * (level - x0) / (x1 - x0)


class Sensors:
    def __init__(self, model: P.Model = P.TKL_2023) -> None:
        self.table, self.start_full = model.table, model.adc_full
        self.rest: dict[int, float] = {}
        self.full: dict[int, float] = {}
        self.depth: dict[int, float] = {}
        self.raw: dict[int, int] = {}

    def feed(self, samples: dict[int, int]) -> None:
        self.raw |= samples
        for hid, raw in samples.items():
            rest = self.rest.get(hid)
            if rest is None:
                rest = raw if raw < 800 else REST  # touche déjà enfoncée à la première lecture
            elif raw < rest:
                rest = raw
            elif raw - rest < 60:
                rest += (raw - rest) * 0.02  # suit la dérive lente du capteur
            self.rest[hid] = rest
            full = self.full[hid] = max(self.full.get(hid, self.start_full), raw)
            self.depth[hid] = to_tenths((raw - rest) / (full - rest) * self.table[-1][0], self.table)

    def read(self, kb) -> bool:
        """Relève toutes les touches ; faux si le clavier ne répond pas."""
        for i in range(0, len(ANALOG_KEYS), CHUNK):
            samples = kb.sensors(ANALOG_KEYS[i:i + CHUNK])
            if samples is None:
                return False
            self.feed(samples)
        return True


class Live:
    """Passage de la pression entre le moteur et la fenêtre, qui peuvent être deux processus.

    Ces valeurs permettent de deviner la frappe : elles ne sont écrites que tant que la fenêtre les demande,
    dans un fichier en mémoire lisible par l'utilisateur seul, effacé ensuite.
    """

    def __init__(self) -> None:
        self.ask = runtime_dir() / "live"
        self.data = runtime_dir() / "pressure"

    def request(self) -> None:
        self.ask.parent.mkdir(parents=True, exist_ok=True)
        self.ask.touch()

    def cancel(self) -> None:
        self.ask.unlink(missing_ok=True)

    def wanted(self) -> bool:
        try:
            return time.time() - self.ask.stat().st_mtime < 2
        except OSError:
            return False

    def write(self, depth: dict[int, float]) -> None:
        buf = bytearray(256)
        for hid, tenths in depth.items():
            buf[hid] = round(tenths * 6)
        fd = os.open(self.data, os.O_WRONLY | os.O_CREAT, 0o600)
        try:
            os.pwrite(fd, buf, 0)
        finally:
            os.close(fd)

    def clear(self) -> None:
        self.data.unlink(missing_ok=True)

    def read(self) -> dict[int, float]:
        try:
            buf = self.data.read_bytes()
        except OSError:
            return {}
        return {h: buf[h] / 6 for h in ANALOG_KEYS} if len(buf) == 256 else {}
