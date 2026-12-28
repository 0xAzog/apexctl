"""Serveur GameSense local : les jeux compatibles y envoient vie, munitions, etc.

Couvre l'éclairage par zones et le texte à l'écran. Le jeu trouve l'adresse dans coreProps.json ; sous
Proton, ce fichier se place dans le préfixe du jeu (`apexctl gamesense`).
"""

from __future__ import annotations

import hmac
import json
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .config import write_atomic
from .keys import LIGHT_KEYS

PORT = 27301
PROPS = "drive_c/ProgramData/SteelSeries/SteelSeries Engine 3/coreProps.json"
MAX_BODY = 200_000
_MAIN = (0x35, *range(0x1E, 0x28), 0x2D, 0x2E, 0x2A, 0x2B, *range(0x04, 0x1E), 0x2F, 0x30, 0x31, 0x32, 0x28, 0x39,
         0x33, 0x34, 0x64, 0x36, 0x37, 0x38, 0x2C, *range(0xE0, 0xE8))
ZONES = {
    "all": LIGHT_KEYS, "function-keys": tuple(range(0x3A, 0x46)), "number-keys": tuple(range(0x1E, 0x28)),
    "main-keyboard": _MAIN, "nav-cluster": tuple(range(0x49, 0x4F)), "arrows": (0x50, 0x51, 0x52, 0x4F),
    "wasd": (0x1A, 0x04, 0x16, 0x07), "q-row": (0x14, 0x1A, 0x08, 0x15, 0x17, 0x1C, 0x18, 0x0C, 0x12, 0x13),
    "a-row": (0x04, 0x16, 0x07, 0x09, 0x0A, 0x0B, 0x0D, 0x0E, 0x0F),
    "z-row": (0x1D, 0x1B, 0x06, 0x19, 0x05, 0x11, 0x10), "one": LIGHT_KEYS,
}


def _rgb(c) -> tuple[int, int, int]:
    return tuple(min(255, max(0, int(c.get(k, 0)))) for k in ("red", "green", "blue"))


def color_at(color, value: float) -> tuple[int, int, int]:
    """Couleur fixe, dégradé ou paliers, pour une valeur de 0 à 100."""
    if isinstance(color, list):
        for step in color:
            if step.get("low", 0) <= value <= step.get("high", 100):
                return color_at(step.get("color", {}), value)
        return 0, 0, 0
    if "gradient" in color:
        a, b = _rgb(color["gradient"].get("zero", {})), _rgb(color["gradient"].get("hundred", {}))
        f = min(1.0, max(0.0, value / 100))
        return tuple(round(x + (y - x) * f) for x, y in zip(a, b, strict=True))
    return _rgb(color)


def lit_keys(handler: dict, percent: float, raw: float) -> dict[int, tuple[int, int, int]]:
    custom = handler.get("custom-zone-keys")
    keys = [k for k in (custom if isinstance(custom, list) else ZONES.get(handler.get("zone"), ())) if k in LIGHT_KEYS]
    rgb, mode = color_at(handler.get("color", {}), percent), handler.get("mode", "color")
    if mode == "percent":
        n = len(keys) * percent / 100
        return {k: rgb if i < round(n) else (0, 0, 0) for i, k in enumerate(keys)}
    if mode == "count":
        return {k: rgb if i < raw else (0, 0, 0) for i, k in enumerate(keys)}
    return dict.fromkeys(keys, rgb)


def screen_text(handler: dict, value, frame: dict) -> str:
    out = []
    for data in handler.get("datas", [])[:1]:
        for line in data.get("lines", [data])[:3]:
            shown = frame.get(line.get("context-frame-key"), value)
            if line.get("has-text", True):
                out.append(f"{line.get('prefix', '')}{shown}{line.get('suffix', '')}")
    return "\n".join(out)


FKEYS, DIGITS = ZONES["function-keys"], ZONES["number-keys"]
SIDE = (*ZONES["nav-cluster"], *ZONES["arrows"])


def bar(keys, percent: float, low, high) -> dict[int, tuple[int, int, int]]:
    """Jauge sur une rangée de touches, de la couleur `low` à `high`."""
    percent = min(100.0, max(0.0, percent))
    c = tuple(round(a + (b - a) * percent / 100) for a, b in zip(low, high, strict=True))
    lit = max(1, round(len(keys) * percent / 100)) if percent > 0 else 0
    return {k: c if i < lit else (0, 0, 0) for i, k in enumerate(keys)}


def cs2_events(d: dict) -> dict:
    """Vie sur F1-F12, balles sur les chiffres, bombe posée sur les flèches, aveuglé : tout en blanc."""
    me = d.get("player") or {}
    if me.get("activity") != "playing" or me.get("steamid") != (d.get("provider") or {}).get("steamid"):
        return {}
    state, out = me.get("state") or {}, {}
    health = state.get("health", 0)
    text = f"{health} PV"
    out["vie"] = (bar(FKEYS, health, (255, 0, 0), (0, 230, 90)), "")
    for w in (me.get("weapons") or {}).values():
        if w.get("state") in ("active", "reloading") and w.get("ammo_clip_max"):
            out["balles"] = (bar(DIGITS, 100 * w.get("ammo_clip", 0) / w["ammo_clip_max"], (255, 40, 0), (255, 200, 0)), "")
            text += f"  {w.get('ammo_clip', 0)}/{w.get('ammo_reserve', 0)}"
    if (d.get("round") or {}).get("bomb") == "planted":
        out["bombe"] = (dict.fromkeys(SIDE, (255, 0, 0)), "")
        text += "\nBOMBE POSÉE"
    if state.get("flashed", 0) > 60:
        out["flash"] = (dict.fromkeys(LIGHT_KEYS, (state["flashed"],) * 3), "")
    out["texte"] = ({}, text)
    return out


def dota2_events(d: dict) -> dict:
    """Vie sur F1-F12, mana sur les chiffres ; tout en rouge quand le héros est mort."""
    hero = d.get("hero") or {}
    if "health_percent" not in hero:
        return {}
    if not hero.get("alive", True):
        return {"mort": (dict.fromkeys((*FKEYS, *DIGITS), (120, 0, 0)), f"Retour dans {hero.get('respawn_seconds', 0)} s")}
    return {"vie": (bar(FKEYS, hero["health_percent"], (255, 0, 0), (0, 230, 90)), ""),
            "mana": (bar(DIGITS, hero.get("mana_percent", 0), (0, 40, 160), (0, 120, 255)), ""),
            "texte": ({}, f"Niv. {hero.get('level', 1)}\n{hero['health_percent']}%  {hero.get('mana_percent', 0)}%")}


VALVE = {  # jeu -> (dossier dans steamapps/common, sous-dossier du fichier, données demandées, traduction)
    "cs2": ("Counter-Strike Global Offensive/game/csgo/cfg", "",
            ("provider", "map", "round", "player_id", "player_state", "player_weapons"), cs2_events),
    "dota2": ("dota 2 beta/game/dota/cfg", "gamestate_integration", ("provider", "map", "player", "hero"), dota2_events),
}


def steam_libraries(home: Path | None = None) -> list[Path]:
    home = home or Path.home()
    found = []
    for root in (home / ".local/share/Steam", home / ".steam/steam"):
        try:
            text = (root / "steamapps/libraryfolders.vdf").read_text(encoding="utf-8", errors="replace")
        except OSError:
            text = ""
        for path in (root, *(Path(p) for p in re.findall(r'"path"\s+"([^"]+)"', text))):
            if (path / "steamapps").is_dir() and path.resolve() not in found:
                found.append(path.resolve())
    return found


def install_valve(game: str, token: str, home: Path | None = None) -> bool:
    """Pose le fichier officiel de « Game State Integration » dans le jeu ; faux si le jeu n'est pas installé."""
    folder, sub, data, _ = VALVE[game]
    done = False
    for library in steam_libraries(home):
        cfg = library / "steamapps/common" / folder
        if cfg.is_dir():
            target = cfg / sub / "gamestate_integration_apexctl.cfg"
            target.parent.mkdir(exist_ok=True)
            wanted = "\n".join(f'    "{name}" "1"' for name in data)
            target.write_text(f'''"apexctl"
{{
  "uri" "http://127.0.0.1:{PORT}/{game}"
  "timeout" "2.0"
  "buffer" "0.1"
  "throttle" "0.1"
  "heartbeat" "10.0"
  "auth"
  {{
    "token" "{token}"
  }}
  "data"
  {{
{wanted}
  }}
}}
''', encoding="utf-8")
            done = True
    return done


def remove_valve(game: str, home: Path | None = None) -> None:
    folder, sub, *_ = VALVE[game]
    for library in steam_libraries(home):
        (library / "steamapps/common" / folder / sub / "gamestate_integration_apexctl.cfg").unlink(missing_ok=True)


class GameSense:
    def __init__(self) -> None:
        self.allowed: set[str] = set()  # "gamesense", "cs2", "dota2"
        self.token = ""
        self._games: dict[str, dict] = {}
        self._lock = threading.Lock()
        self._server: ThreadingHTTPServer | None = None
        self.error = ""

    # --- état lu par le moteur ------------------------------------------------------------------
    def _current(self) -> dict | None:
        now = time.monotonic()
        live = [g for g in self._games.values() if now - g["seen"] < g["timeout"] and g["events"]]
        return max(live, key=lambda g: g["seen"], default=None)

    def overlay(self) -> dict[int, tuple[int, int, int]]:
        with self._lock:
            g, out = self._current(), {}
            for lit, _ in (g["events"].values() if g else ()):
                out.update(lit)
            return out

    def screen(self) -> str:
        with self._lock:
            g = self._current()
            texts = [t for _, t in g["events"].values() if t] if g else []
            return texts[-1] if texts else ""

    # --- API --------------------------------------------------------------------------------------
    def handle(self, path: str, body: dict) -> bool:
        game = path.strip("/")
        if game in VALVE:
            given = str((body.get("auth") or {}).get("token", ""))
            if game not in self.allowed or not self.token or not hmac.compare_digest(given.encode(), self.token.encode()):
                return False
            events = VALVE[game][3](body)
            with self._lock:
                self._games[game] = {"timeout": 25.0, "seen": time.monotonic(), "bind": {}, "events": events}
            return True
        if "gamesense" not in self.allowed:
            return False
        name = body.get("game")
        if not isinstance(name, str) or not name:
            return False
        with self._lock:
            if path == "/remove_game":
                self._games.pop(name, None)
                return True
            if name not in self._games and len(self._games) >= 32:
                return False
            g = self._games.setdefault(name, {"timeout": 15.0, "seen": 0.0, "bind": {}, "events": {}})
            event = body.get("event")
            if path == "/game_metadata":
                g["timeout"] = min(60.0, max(1.0, body.get("deinitialize_timer_length_ms", 15000) / 1000))
            elif path in ("/bind_game_event", "/register_game_event") and isinstance(event, str):
                g["bind"][event] = body
            elif path == "/remove_game_event":
                g["bind"].pop(event, None)
                g["events"].pop(event, None)
            elif path == "/game_event" and event in g["bind"]:
                bind, data = g["bind"][event], body.get("data", {})
                value, frame = data.get("value", 0), data.get("frame") or {}
                low, high = bind.get("min_value", 0), bind.get("max_value", 100)
                number = value if isinstance(value, int | float) else 0
                percent = 100 * (number - low) / (high - low) if high > low else 0
                lit, text = {}, ""
                for h in bind.get("handlers", []):
                    kind = str(h.get("device-type", ""))
                    if kind.startswith("screened"):
                        text = screen_text(h, value, frame) or text
                    elif kind in ("keyboard", "rgb-per-key-zones"):
                        lit.update(lit_keys(h, percent, number))
                g["events"].pop(event, None)
                g["events"][event] = (lit, text[:200])
            elif path != "/game_heartbeat":
                return False
            g["seen"] = time.monotonic()
        return True

    def run(self, allowed: set[str], token: str = "", port: int = PORT) -> None:
        if self.allowed - allowed:
            with self._lock:
                self._games = {n: g for n, g in self._games.items() if n in allowed or (n not in VALVE and "gamesense" in allowed)}
        self.allowed, self.token = allowed, token
        on = bool(allowed)
        if on and self._server is None and not self.error:
            sense = self

            class Handler(BaseHTTPRequestHandler):
                timeout = 5

                def do_POST(self) -> None:
                    size = self.headers.get("Content-Length", "")
                    host = self.headers.get("Host", "").split(":")[0]
                    # Un jeu n'envoie pas d'Origin : on refuse ainsi les pages web ouvertes dans un navigateur.
                    if self.headers.get("Origin") or host not in ("127.0.0.1", "localhost"):
                        self.send_error(403)
                        return
                    if not size.isdigit() or int(size) > MAX_BODY:
                        self.send_error(413)
                        return
                    try:
                        body = json.loads(self.rfile.read(int(size)))
                        ok = isinstance(body, dict) and sense.handle(self.path, body)
                    except (ValueError, TypeError, AttributeError, KeyError):
                        ok = False
                    answer = b"{}"
                    self.send_response(200 if ok else 400)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(answer)))
                    self.end_headers()
                    self.wfile.write(answer)

                def log_message(self, *_) -> None:
                    pass
            try:
                self._server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
            except OSError as e:
                self.error = f"GameSense : port {port} indisponible ({e.strerror})."
                return
            self._server.daemon_threads = True
            threading.Thread(target=self._server.serve_forever, daemon=True).start()
        elif not on:
            self.error = ""
            if self._server is not None:
                self._server.shutdown()
                self._server.server_close()
                self._server = None
                self._games.clear()


def steam_prefixes(home: Path | None = None) -> list[Path]:
    home = home or Path.home()
    roots = {(home / p).resolve() for p in (".local/share/Steam", ".steam/steam")}
    return sorted({p for r in roots for p in r.glob("steamapps/compatdata/*/pfx") if p.is_dir()})


def link(prefix: Path) -> Path:
    path = prefix / PROPS
    write_atomic(path, {"address": f"127.0.0.1:{PORT}"})
    return path
