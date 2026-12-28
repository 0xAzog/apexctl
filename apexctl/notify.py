"""Notifications du bureau (Discord et autres), écoutées sur le bus D-Bus de la session. Rien n'est conservé."""

from __future__ import annotations

import re
import shutil
import subprocess
import threading
import time

RULE = "type='method_call',interface='org.freedesktop.Notifications',member='Notify'"
PULSE, SHOWN = 1.8, 6.0  # durée du clignotement et du texte, en secondes


def parse(lines):
    """Lit la sortie de dbus-monitor et donne (application, titre) pour chaque notification."""
    strings: list[str] | None = None
    for line in lines:
        if line.startswith(("method call", "method return", "signal", "error")):
            strings = [] if "member=Notify" in line else None
        elif strings is not None and (m := re.match(r'   string "(.*?)"?$', line.rstrip("\n"))):
            strings.append(m[1])
            if len(strings) == 3:  # application, icône, titre ; le corps du message n'est pas lu
                yield strings[0], strings[2]
                strings = None


class Notifications:
    def __init__(self) -> None:
        self.error = ""
        self.apps: list[str] = []
        self._last: tuple[float, str, str] = (-1e9, "", "")
        self._proc: subprocess.Popen | None = None

    def run(self, on: bool, apps: str = "") -> None:
        self.apps = [a.strip().casefold() for a in apps.split(",") if a.strip()]
        if on and self._proc is None and not self.error:
            if not shutil.which("dbus-monitor"):
                self.error = "Notifications : dbus-monitor introuvable."
                return
            self._proc = subprocess.Popen(["dbus-monitor", "--session", RULE], stdout=subprocess.PIPE,
                                          stderr=subprocess.DEVNULL, text=True, errors="replace")
            threading.Thread(target=self._loop, args=(self._proc,), daemon=True).start()
        elif not on:
            self.error = ""
            if self._proc is not None:
                self._proc.terminate()
                self._proc.wait()
                self._proc = None

    def _loop(self, proc: subprocess.Popen) -> None:
        for app, title in parse(proc.stdout):
            self.receive(app, title)
        if proc is self._proc:
            self.error = "Notifications : écoute interrompue."

    def receive(self, app: str, title: str) -> None:
        if not self.apps or any(a in app.casefold() for a in self.apps):
            self._last = (time.monotonic(), app, title)

    def pulse(self, now: float) -> float:
        """Intensité du clignotement, de 0 à 1 : deux battements."""
        age = now - self._last[0]
        if not 0 <= age < PULSE:
            return 0.0
        beat = age / PULSE * 2 % 1
        return (1 - beat) ** 1.5

    def text(self, now: float) -> str:
        return "\n".join(t for t in self._last[1:] if t) if now - self._last[0] < SHOWN else ""
