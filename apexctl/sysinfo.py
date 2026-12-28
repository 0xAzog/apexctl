"""Mesures système et morceau en cours, relevés dans un fil à part pour ne pas saccader l'éclairage."""

from __future__ import annotations

import shutil
import subprocess
import threading
from pathlib import Path


def _run(*cmd: str) -> str | None:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=2, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return r.stdout.strip() if r.returncode == 0 else None


def _cpu_times() -> tuple[int, int]:
    v = [int(x) for x in Path("/proc/stat").read_text().split("\n", 1)[0].split()[1:9]]
    return sum(v), v[3] + v[4]


def _hwmon(names: tuple[str, ...]) -> float | None:
    for h in sorted(Path("/sys/class/hwmon").glob("hwmon*")):
        try:
            if (h / "name").read_text().strip() in names:
                return int((h / "temp1_input").read_text()) / 1000
        except (OSError, ValueError):
            continue
    return None


def _ram() -> tuple[float, float]:
    m = {}
    for line in Path("/proc/meminfo").read_text().splitlines():
        k, _, v = line.partition(":")
        m[k] = int(v.split()[0])
    used = m["MemTotal"] - m["MemAvailable"]
    return 100 * used / m["MemTotal"], used / 1048576


def _gpu() -> tuple[float | None, float | None]:
    if shutil.which("nvidia-smi"):
        out = _run("nvidia-smi", "--query-gpu=utilization.gpu,temperature.gpu", "--format=csv,noheader,nounits")
        try:
            load, temp = (out or "").splitlines()[0].split(",")
            return float(load), float(temp)
        except (IndexError, ValueError):
            return None, None
    for busy in sorted(Path("/sys/class/drm").glob("card*/device/gpu_busy_percent")):
        try:
            return float(busy.read_text()), _hwmon(("amdgpu",))
        except (OSError, ValueError):
            continue
    return None, None


def _track() -> dict | None:
    sep = "\x1f"
    out = _run("playerctl", "metadata", "--format",
               sep.join(("{{title}}", "{{artist}}", "{{position}}", "{{mpris:length}}")))
    if not out or out.count(sep) != 3:
        return None
    title, artist, position, length = out.split(sep)
    try:
        progress = min(1.0, max(0.0, float(position) / float(length)))
    except (ValueError, ZeroDivisionError):
        progress = None
    return {"title": title or "Sans titre", "artist": artist, "progress": progress} if title or artist else None


def screens_off(sysfs: Path = Path("/sys/class/drm")) -> bool:
    """Vrai si des écrans sont branchés et qu'ils sont tous en veille."""
    states = []
    for screen in sysfs.glob("card*-*"):
        try:
            if (screen / "status").read_text().strip() == "connected":
                states.append((screen / "dpms").read_text().strip())
        except OSError:
            continue
    return bool(states) and all(s != "On" for s in states)


def running(names) -> str | None:
    """Premier programme de `names` en cours d'exécution (nom de l'exécutable, jeux Windows/Proton compris)."""
    if not names:
        return None
    seen = set()
    for proc in Path("/proc").glob("[0-9]*"):
        try:
            argv = (proc / "cmdline").read_bytes().split(b"\0")
            seen.add((proc / "comm").read_text().strip().casefold())
        except OSError:
            continue
        for arg in argv[:2]:  # le 2e couvre « wine jeu.exe » et « python script »
            seen.add(arg.decode("utf-8", "replace").replace("\\", "/").rsplit("/", 1)[-1].casefold())
    for name in names:
        n = name.strip().casefold()
        if n in seen or n.removesuffix(".exe") in seen or f"{n}.exe" in seen:
            return name
    return None


class Sampler:
    """`want` choisit ce qu'on relève : "monitor", "media" ou None (le fil dort)."""

    def __init__(self) -> None:
        self.stats: dict = {}
        self.track: dict | None = None
        self.version = 0
        self._want: str | None = None
        self._wake = threading.Event()
        self._stop = False
        self._thread: threading.Thread | None = None

    def want(self, what: str | None) -> None:
        what = what if what in ("monitor", "media") else None
        if what == self._want:
            return
        self._want = what
        self._wake.set()
        if what and self._thread is None:
            self._thread = threading.Thread(target=self._loop, daemon=True)
            self._thread.start()

    def stop(self) -> None:
        self._stop = True
        self._wake.set()

    def _loop(self) -> None:
        last = _cpu_times()
        while not self._stop:
            self._wake.clear()
            if self._want is None:
                self._wake.wait()
                continue
            if self._want == "media":
                self.track = _track()
                self.version += 1
                self._wake.wait(1.0)
                continue
            now = _cpu_times()
            total, idle = now[0] - last[0], now[1] - last[1]
            if total > 0:
                last = now
            ram, gb = _ram()
            gpu, gpu_temp = _gpu()
            self.stats = {
                "cpu": 100 * (1 - idle / total) if total > 0 else None,
                "cpu_temp": _hwmon(("coretemp", "k10temp", "zenpower")),
                "ram": ram, "ram_gb": gb, "gpu": gpu, "gpu_temp": gpu_temp,
            }
            self.version += 1
            self._wake.wait(2.0)
