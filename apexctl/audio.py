"""Visualiseur audio : niveau de 18 bandes de fréquences du son joué par le PC (parec, PipeWire ou PulseAudio)."""

from __future__ import annotations

import cmath
import math
import shutil
import struct
import subprocess
import threading

BANDS, SIZE, RATE = 18, 512, 22050
_WINDOW = [0.5 - 0.5 * math.cos(2 * math.pi * i / SIZE) for i in range(SIZE)]
_EDGES = [max(1, round(2 * (SIZE / 2 / 2) ** (i / BANDS))) for i in range(BANDS + 1)]


def _fft(x: list[complex]) -> list[complex]:
    n = len(x)
    if n == 1:
        return x
    a, b = _fft(x[::2]), _fft(x[1::2])
    t = [cmath.exp(-2j * math.pi * k / n) * b[k] for k in range(n // 2)]
    return [a[k] + t[k] for k in range(n // 2)] + [a[k] - t[k] for k in range(n // 2)]


def levels(samples) -> list[float]:
    """Niveau 0 à 1 de chaque bande pour 512 échantillons 16 bits."""
    spectrum = _fft([s / 32768 * w for s, w in zip(samples, _WINDOW, strict=True)])
    out = []
    for i in range(BANDS):
        low, high = _EDGES[i], max(_EDGES[i] + 1, _EDGES[i + 1])
        peak = max(abs(v) for v in spectrum[low:high]) / (SIZE / 4)
        db = 20 * math.log10(peak + 1e-9) + 6 * i / BANDS  # les aigus sont naturellement plus faibles
        out.append(min(1.0, max(0.0, (db + 55) / 50)))
    return out


class Visualizer:
    def __init__(self) -> None:
        self.bands = [0.0] * BANDS
        self.error = ""
        self._proc: subprocess.Popen | None = None

    def run(self, on: bool) -> None:
        if on and self._proc is None and not self.error:
            if not shutil.which("parec"):
                self.error = "Visualiseur audio : installe le paquet libpulse."
                return
            self._proc = subprocess.Popen(
                ["parec", "-d", "@DEFAULT_MONITOR@", "--format=s16le", f"--rate={RATE}", "--channels=1",
                 "--latency-msec=30", "--client-name=apexctl"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            threading.Thread(target=self._loop, args=(self._proc,), daemon=True).start()
        elif not on:
            self.error = ""
            if self._proc is not None:
                self._proc.terminate()
                self._proc.wait()
                self._proc = None
                self.bands = [0.0] * BANDS

    def _loop(self, proc: subprocess.Popen) -> None:
        while len(data := proc.stdout.read(SIZE * 2)) == SIZE * 2:
            new = levels(struct.unpack(f"<{SIZE}h", data))
            self.bands = [max(n, b - 0.08) for n, b in zip(new, self.bands, strict=True)]
        if proc is self._proc:
            self.error = "Visualiseur audio : aucun son à écouter."
