"""Frappe et macros côté PC : lit les événements de CE clavier (evdev) et rejoue des touches (uinput).

Facultatif : ces accès sont fermés par défaut et s'ouvrent avec `macros-access` (voir le README).
"""

from __future__ import annotations

import fcntl
import os
import re
import selectors
import shlex
import struct
import subprocess
import threading
import time
from pathlib import Path

from .keys import EVDEV
from .protocol import MODELS, VENDOR

EVENT = struct.Struct("llHHi")
EV_SYN, EV_KEY = 0, 1
CODE_TO_HID = {code: hid for hid, code in reversed(EVDEV.items())}
MAX_DELAY = 10.0


def event_nodes(sysfs: Path = Path("/sys/class/input")) -> list[str]:
    out = []
    for node in sorted(sysfs.glob("event*")):
        try:
            ids = [int((node / "device/id" / n).read_text(), 16) for n in ("vendor", "product")]
        except (OSError, ValueError):
            continue
        if ids[0] == VENDOR and ids[1] in MODELS:
            out.append(f"/dev/input/{node.name}")
    return out


def capslock_led(sysfs: Path = Path("/sys/class/leds")) -> Path | None:
    for led in sorted(sysfs.glob("input*::capslock")):
        try:
            uevent = (led / "device/device/uevent").read_text()
        except OSError:
            continue
        if any(re.search(rf"HID_ID=\w+:0*{VENDOR:X}:0*{pid:X}\b", uevent, re.I) for pid in MODELS):
            return led / "brightness"
    return None


class Uinput:
    """Clavier virtuel."""

    def __init__(self) -> None:
        self.fd = os.open("/dev/uinput", os.O_WRONLY | os.O_NONBLOCK | os.O_CLOEXEC)
        try:
            fcntl.ioctl(self.fd, 0x40045564, EV_KEY)          # UI_SET_EVBIT
            for code in range(1, 249):
                fcntl.ioctl(self.fd, 0x40045565, code)        # UI_SET_KEYBIT
            setup = struct.pack("HHHH80sI", 3, 0x1D6B, 0x0104, 1, b"apexctl macros", 0)
            fcntl.ioctl(self.fd, 0x405C5503, setup)           # UI_DEV_SETUP
            fcntl.ioctl(self.fd, 0x5501)                      # UI_DEV_CREATE
        except OSError:
            os.close(self.fd)
            raise

    def key(self, code: int, down: bool) -> None:
        os.write(self.fd, EVENT.pack(0, 0, EV_KEY, code, int(down)) + EVENT.pack(0, 0, EV_SYN, 0, 0))

    def close(self) -> None:
        os.close(self.fd)


class Player:
    """Joue les macros, chacune dans son fil. Toute touche enfoncée est relâchée à la fin."""

    def __init__(self, open_uinput=Uinput) -> None:
        self._open = open_uinput
        self._out = None
        self._runs: dict[str, threading.Event] = {}
        self._lock = threading.Lock()
        self.error = ""

    def press(self, name: str, macro: dict) -> None:
        if name in self._runs:
            if macro["repeat"] == "toggle":
                self._runs[name].set()
            return
        if macro["kind"] == "command":
            self._launch(macro["command"])
            return
        try:
            self._out = self._out or self._open()
        except OSError as e:
            self.error = f"Macros : accès à /dev/uinput refusé ({e.strerror})."
            return
        stop = self._runs[name] = threading.Event()
        threading.Thread(target=self._play, args=(name, macro, stop), daemon=True).start()

    def release(self, name: str, macro: dict) -> None:
        if macro["repeat"] == "hold" and name in self._runs:
            self._runs[name].set()

    def _launch(self, command: str) -> None:
        try:
            subprocess.Popen(shlex.split(command), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True, cwd=Path.home())
            self.error = ""
        except (OSError, ValueError, IndexError) as e:
            self.error = f"« {command} » n'a pas pu être lancé : {e}"

    def _key(self, code: int, down: bool) -> None:
        with self._lock:
            self._out.key(code, down)

    def _play(self, name: str, macro: dict, stop: threading.Event) -> None:
        held: list[int] = []
        try:
            while True:
                for code, down, delay in macro["steps"]:
                    if delay and stop.wait(min(MAX_DELAY, delay / 1000)):
                        return
                    self._key(code, bool(down))
                    if down and code not in held:
                        held.append(code)
                    elif not down and code in held:
                        held.remove(code)
                if macro["repeat"] == "once" or stop.wait(0.02):
                    return
        except OSError as e:
            self.error = f"Macros : {e.strerror}"
        finally:
            try:
                for code in reversed(held):
                    self._key(code, False)
            except OSError:
                pass
            self._runs.pop(name, None)

    def stop(self) -> None:
        for event in list(self._runs.values()):
            event.set()
        end = time.monotonic() + 1
        while self._runs and time.monotonic() < end:
            time.sleep(0.01)
        if self._out:
            self._out.close()
            self._out = None


class Watcher:
    """Suit la frappe : effets réactifs, mise en veille, déclenchement des macros. Rien n'est enregistré."""

    def __init__(self, on_key) -> None:
        self._on_key = on_key  # (usage HID, enfoncée)
        self._fds: list[int] = []
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()

    @property
    def active(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> bool:
        if self.active:
            return True
        for path in event_nodes():
            try:
                self._fds.append(os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC))
            except OSError:
                continue
        if not self._fds:
            return False
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()
        return True

    def feed(self, data: bytes) -> None:
        for _, _, kind, code, value in EVENT.iter_unpack(data[:len(data) // EVENT.size * EVENT.size]):
            if kind == EV_KEY and value in (0, 1) and code in CODE_TO_HID:
                self._on_key(CODE_TO_HID[code], bool(value))

    def _loop(self) -> None:
        with selectors.DefaultSelector() as sel:
            for fd in self._fds:
                sel.register(fd, selectors.EVENT_READ)
            while not self._stop.is_set() and sel.get_map():
                for key, _ in sel.select(0.3):
                    try:
                        self.feed(os.read(key.fd, EVENT.size * 64))
                    except BlockingIOError:
                        continue
                    except OSError:
                        sel.unregister(key.fd)
        for fd in self._fds:
            os.close(fd)
        self._fds = []

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(1)
            self._thread = None
