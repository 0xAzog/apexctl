"""Clavier simulé : il interprète les octets reçus et répond comme le firmware 1.19.7.

Sert aux tests et à `apexctl demo`. Il reproduit les captures publiées, pas les surprises du vrai matériel.
"""

from __future__ import annotations

import math
import threading
import time
from collections import deque

from . import onboard as O
from . import protocol as P
from .keys import ANALOG_KEYS


def stock_slot(title: str) -> bytes:
    b = bytearray(P.SLOT_LEN)
    b[0], b[O.DEVICE_SCHEMA], b[76] = 3, 8, 0xF0
    b[O.NAME:O.NAME + 24] = title.encode().ljust(24, b"\0")
    for i, hid in enumerate(O.ORDER):
        if hid:
            b[O.BASE + 5 * i:O.BASE + 5 * i + 2] = bytes((P.KEYBOARD, hid))
        if 0x42 <= hid <= 0x45:
            b[O.FN + 5 * i:O.FN + 5 * i + 2] = bytes((0x62, hid - 0x41))  # Fn + F9 à F12
    b[O.ACT_H:O.ACT_H + 70], b[O.ACT_L:O.ACT_L + 70] = bytes([47]) * 70, bytes([42]) * 70
    b[O.SENS:O.SENS + 70] = bytes([2]) * 70
    b[O.PAIRS:O.PAIRS + 2] = b"\x04\x07"
    b[O.CRC + 4:] = b"\xff" * (P.SLOT_LEN - O.CRC - 4)
    return O.seal(b)


class SimPort:
    def __init__(self, model: P.Model = P.TKL_2023) -> None:
        self.model = model
        self.slots = [stock_slot(n) for n in ("main", "Config 2", "Config 3", "Config 4", "Config 5")]
        self.log: list[P.Report] = []
        self.adc = dict.fromkeys(ANALOG_KEYS, 394)
        self.leds: dict[int, tuple[int, ...]] | None = None
        self.screen: bytes | None = None
        self.ram: dict = {}
        self.unplugged = self.closed = False
        self._input: deque[bytes] = deque()
        self._feature = bytes(P.FEATURE_LEN)
        self._pending: tuple[int, dict[int, bytes]] | None = None
        self._ready = threading.Event()
        self._load(0)

    def _load(self, slot: int) -> None:
        b, self.active = self.slots[slot], slot
        at = {h: i for i, h in enumerate(O.ORDER) if h}
        self.maps = {
            layer: {h: tuple(b[base + 5 * at[h]:base + 5 * at[h] + 5]) for h in P.layer_keys(layer)}
            for layer, base in ((P.BASE, O.BASE), (P.FN, O.FN), (P.DEEP, O.DEEP))
        }
        self.ram = {"act": {h: (b[O.ACT_H + at[h]], b[O.ACT_L + at[h]]) for h in ANALOG_KEYS},
                    "deep": {h: (b[O.DEEP_H + at[h]], b[O.DEEP_L + at[h]]) for h in ANALOG_KEYS},
                    "mode": {h: b[O.MODE + at[h]] for h in ANALOG_KEYS},
                    "sens": {h: b[O.SENS + at[h]] for h in ANALOG_KEYS},
                    "tap": b[O.PAIRS_ON], "pairs": b[O.PAIRS:O.PAIRS + 50]}

    def _alive(self) -> None:
        if self.unplugged or self.closed:
            raise OSError(19, "No such device")

    def _answer(self, *body: int) -> None:
        self._input.append(bytes(body).ljust(64, b"\0"))
        self._ready.set()

    def output(self, data: bytes) -> None:
        self._alive()
        assert len(data) == P.OUTPUT_LEN and data[0] == 0
        d = data[1:]
        if d[0] != 0xF3:
            self.log.append(P.Report(False, data))
        if d[0] == 0x90:
            self._answer(0x90, 0, *b"1.19.7")
        elif d[0] == 0x41:
            self.leds = None
        elif d[:2] == b"\x1f\x82":
            self.screen = None
        elif d[:2] == b"\xf3\x50" and self.adc is not None:
            hids = [d[3 + 3 * i] for i in range(d[2])]
            self._answer(0xF3, 0, 0x50, d[2], *(x for h in hids for x in (h, *self.adc[h].to_bytes(2, "little"))))
        elif d[:2] == b"\x38\x66":
            self.ram["tap"] = d[2]
            self._answer(0x38, 0, 0x66)
        elif d[:2] == b"\x38\x67":
            self.ram["pairs"] = b"".join(d[4 + 6 * i:7 + 6 * i] + b"\0\0" for i in range(d[2]))
        elif d[0] == 0x02:
            self.slots[d[2] - 0x80] = b"\xff" * P.SLOT_LEN
            self._pending = (d[2] - 0x80, {})
            self._answer(0x02, 0)
        elif d[0] == 0xB1:
            ok = self._pending and self._pending[0] == d[1] and len(self._pending[1]) == P.SLOT_LEN // P.CHUNK
            if ok:
                self.slots[d[1]] = b"".join(v for _, v in sorted(self._pending[1].items()))
            self._pending = None
            self._answer(0xB1, 0 if ok else 1, d[1], 1)
        elif d[0] == 0xB2:
            self._load(d[1])
            self._answer(0xB2, 0, d[1], 0)

    def set_feature(self, data: bytes) -> None:
        self._alive()
        assert len(data) == P.FEATURE_LEN and data[0] == 0
        d = data[1:]
        self.log.append(P.Report(True, data))
        if len(self.log) > 20000:
            del self.log[:10000]
        if d[0] == 0x40:
            self.leds = {d[2 + 4 * i]: tuple(d[3 + 4 * i:6 + 4 * i]) for i in range(d[1])}
        elif d[:2] == b"\x1f\x81":
            self.screen = d[2:642]
            if self.model.oled_columns:  # remis en lignes, comme on le voit
                rows = bytearray(640)
                for y in range(40):
                    for x in range(128):
                        if self.screen[y // 8 * 128 + x] >> y % 8 & 1:
                            rows[y * 16 + x // 8] |= 0x80 >> x % 8
                self.screen = bytes(rows)
        elif d[:2] == b"\x38\x61":
            table = {d[4 + 3 * i]: tuple(d[5 + 3 * i:7 + 3 * i]) for i in range(d[2])}
            self.ram["deep" if d[3] == 2 else "act"] = table
        elif d[:2] in (b"\x38\x62", b"\x38\x65"):
            self.ram["mode" if d[1] == 0x62 else "sens"] = {d[3 + 2 * i]: d[4 + 2 * i] for i in range(d[2])}
        elif d[0] == 0x36:
            self.maps[d[1]].update({d[3 + 6 * i]: tuple(d[4 + 6 * i:9 + 6 * i]) for i in range(d[2])})
        elif d[0] == 0xB6:
            keys = [d[3 + 6 * i] for i in range(d[2])]
            body = b"".join(bytes((h, *self.maps[d[1]][h])) for h in keys)
            self._feature = (b"\0\xb6\0" + bytes((d[1], d[2])) + body).ljust(P.FEATURE_LEN, b"\0")
        elif d[:2] == b"\x83\x01":
            at = int.from_bytes(d[5:9], "little")
            self._feature = (b"\0\x83\0" + self.slots[d[2] - 0x80][at:at + 500]).ljust(P.FEATURE_LEN, b"\0")
        elif d[0] == 0x03 and self._pending:
            self._pending[1][int.from_bytes(d[5:9], "little")] = d[9:509]

    def get_feature(self, length: int) -> bytes:
        self._alive()
        return self._feature[:length]

    def read(self, timeout: float) -> bytes | None:
        self._alive()
        if not self._input and timeout > 0:
            self._ready.clear()
            if not self._input:
                self._ready.wait(timeout)
        return self._input.popleft() if self._input else None

    def close(self) -> None:
        self.closed = True


class DemoPort(SimPort):
    """Pour `apexctl demo` : quelques touches s'enfoncent toutes seules."""

    def output(self, data: bytes) -> None:
        if data[1] == 0xF3:
            t = time.monotonic()
            for n, h in enumerate((0x1A, 0x07, 0x16, 0x04, 0x2C)):
                push = max(0.0, math.sin(t * 1.7 - n * 1.25)) ** 1.6
                self.adc[h] = 394 + round(3424 * push)
        super().output(data)
