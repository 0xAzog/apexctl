"""Réglages : un fichier JSON par profil, plus un fichier d'état général."""

from __future__ import annotations

import copy
import json
import os
import re
import secrets
import tempfile
from pathlib import Path

from .keys import ANALOG_KEYS, LAYOUTS, LIGHT_KEYS, MAPPING_KEYS
from .protocol import CONSUMER, FUNCTIONS, KEYBOARD, MAX_PAIRS, MODE_NORMAL, MODE_PROTECTION, MODE_RAPID_TRIGGER

EFFECTS = ("static", "gradient", "shift", "breathing", "reflect", "wave", "spectrum", "ripple", "pressure", "audio",
           "image", "off", "onboard")
DIRECTIONS = ("right", "left", "down", "up", "out", "in")
MAX_STOPS = 8
REACTIVE = ("none", "flash", "ripple")
IDLE = ("off", "static", "breathing", "spectrum", "wave")
OLED_PAGES = ("monitor", "clock", "media", "text")
OLED_MODES = ("off", *OLED_PAGES, "image", "rotate")
REPEAT = ("once", "hold", "toggle")
MACRO = "m"  # action ["m", nom] : jouée par le PC, pas par le clavier
MAX_MACROS, MAX_STEPS = 12, 500

KEY_DEFAULT = {"act": 18, "mode": MODE_NORMAL, "sens": 2}
DEFAULT = {
    "lighting": {"effect": "onboard", "brightness": 100, "speed": 50, "base": "#4f8cff",
                 # Dégradé : [position 0 à 100, couleur], utilisé par les effets à plusieurs couleurs.
                 "stops": [[0, "#4f8cff"], [50, "#ff5fa2"]], "direction": "right", "size": 50,
                 "keys": {}, "caps": "", "screen_off": 100, "image": "",
                 "reactive": {"effect": "none", "color": "#ffffff"},
                 "idle": {"after": 0, "effect": "off", "color": "#4f8cff"}},
    # `managed` reste faux tant que l'utilisateur n'a rien appliqué : on ne touche pas à ses réglages.
    "analog": {"managed": False, "default": dict(KEY_DEFAULT), "keys": {},
               "rapid_tap": False, "pairs": [[0x04, 0x07, 0]]},
    # Par touche : actions de l'appui (tap), de Fn + touche (fn) et de l'appui profond (deep, à deep_at dixièmes
    # de mm). Une action vaut [fonction, code] ou ["m", nom de macro].
    "remap": {"managed": False, "no_super": False, "keys": {}},
    "macros": {},
    "oled": {"mode": "off", "text": "Bonjour !", "image": "", "invert": False,
             "pages": ["monitor", "clock"], "seconds": 8},
}


def config_dir() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "apexctl"


def runtime_dir() -> Path:
    base = os.environ.get("XDG_RUNTIME_DIR")
    return Path(base) / "apexctl" if base else config_dir() / "run"


def write_atomic(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def rgb(text: str) -> tuple[int, int, int]:
    if not re.fullmatch(r"#?[0-9a-fA-F]{6}", str(text)):
        raise ValueError(f"couleur invalide : {text!r} (attendu : #rrggbb)")
    return tuple(bytes.fromhex(str(text).lstrip("#")))


def _int(value, low, high, fallback):
    return min(high, max(low, value)) if isinstance(value, int) and not isinstance(value, bool) else fallback


def _color(value, fallback):
    try:
        return "#%02x%02x%02x" % rgb(value)
    except ValueError:
        return fallback


def _dict(value) -> dict:
    return value if isinstance(value, dict) else {}


def _hid_items(value, allowed):
    for k, v in _dict(value).items():
        if str(k).isdigit() and int(k) in allowed:
            yield str(int(k)), v


def _key(value, base) -> dict:
    value = _dict(value)
    mode = value.get("mode")
    return {
        "act": _int(value.get("act"), 1, 40, base["act"]),
        "mode": mode if mode in (MODE_NORMAL, MODE_RAPID_TRIGGER, MODE_PROTECTION) else base["mode"],
        "sens": _int(value.get("sens"), 1, 40, base["sens"]),
    }


def _action(value, macros=()) -> list | None:
    if isinstance(value, list) and len(value) == 2 and value[0] == MACRO:
        return value if value[1] in macros else None
    if not (isinstance(value, list) and len(value) == 2 and all(type(v) is int for v in value)):
        return None
    function, code = value
    if function not in FUNCTIONS or code not in range(256) or (function in (KEYBOARD, CONSUMER)) != bool(code):
        return None
    return value


def _macros(raw) -> dict:
    out = {}
    for name, m in list(_dict(raw).items())[:50]:
        m = _dict(m)
        if not isinstance(name, str) or not 0 < len(name.strip()) <= 30:
            continue
        steps = [s for s in m.get("steps", []) if isinstance(s, list) and len(s) == 3 and all(type(v) is int for v in s)
                 and 1 <= s[0] <= 248 and s[1] in (0, 1) and 0 <= s[2] <= 10000] if isinstance(m.get("steps"), list) else []
        out[name] = {"kind": "command" if m.get("kind") == "command" else "keys", "steps": steps[:MAX_STEPS],
                     "command": str(m.get("command", ""))[:500],
                     "repeat": m.get("repeat") if m.get("repeat") in REPEAT else "once"}
    return out


def clean(raw: dict) -> dict:
    """Profil complet et valide, quoi que contienne le fichier (il a pu être édité à la main)."""
    out = copy.deepcopy(DEFAULT)
    li, an, ol = (_dict(raw.get(s)) for s in ("lighting", "analog", "oled"))
    o = out["lighting"]
    o["effect"] = li.get("effect") if li.get("effect") in EFFECTS else o["effect"]
    o["brightness"] = _int(li.get("brightness"), 0, 100, 100)
    o["speed"] = _int(li.get("speed"), 1, 100, 50)
    o["base"] = _color(li.get("base"), o["base"])
    o["keys"] = {k: _color(v, o["base"]) for k, v in _hid_items(li.get("keys"), LIGHT_KEYS)}
    stops = li.get("stops")
    if not isinstance(stops, list):  # profil d'avant la 1.4 : deux couleurs
        stops = [[0, o["base"]], [50, _color(li.get("color2"), "#ff5fa2")]]
    stops = [[_int(s[0], 0, 100, 0), _color(s[1], o["base"])] for s in stops if isinstance(s, list) and len(s) == 2]
    if stops:
        o["stops"] = sorted(stops[:MAX_STOPS], key=lambda s: s[0])
    o["direction"] = li.get("direction") if li.get("direction") in DIRECTIONS else "right"
    o["size"] = _int(li.get("size"), 1, 100, 50)
    o["image"] = str(li.get("image", ""))
    o["screen_off"] = _int(li.get("screen_off"), 0, 100, 100)
    o["caps"] = _color(li.get("caps"), "")
    r, i = _dict(li.get("reactive")), _dict(li.get("idle"))
    if r.get("effect") in REACTIVE:
        o["reactive"]["effect"] = r["effect"]
    o["reactive"]["color"] = _color(r.get("color"), o["reactive"]["color"])
    if i.get("effect") in IDLE:
        o["idle"]["effect"] = i["effect"]
    o["idle"]["color"] = _color(i.get("color"), o["idle"]["color"])
    o["idle"]["after"] = _int(i.get("after"), 0, 300, 0)
    out["macros"] = _macros(raw.get("macros"))
    a = out["analog"]
    a["managed"] = an.get("managed") is True
    a["default"] = _key(an.get("default"), KEY_DEFAULT)
    a["keys"] = {k: _key(v, a["default"]) for k, v in _hid_items(an.get("keys"), ANALOG_KEYS)}
    a["rapid_tap"] = an.get("rapid_tap") is True
    if isinstance(an.get("pairs"), list):
        pairs, used = [], set()
        for p in an["pairs"]:
            if (isinstance(p, list) and len(p) == 3 and all(type(v) is int for v in p) and p[0] != p[1]
                    and p[0] in ANALOG_KEYS and p[1] in ANALOG_KEYS and p[2] in range(4)
                    and not used & set(p[:2]) and len(pairs) < MAX_PAIRS):
                pairs.append(p)
                used |= set(p[:2])
        a["pairs"] = pairs
    re_ = _dict(raw.get("remap"))
    out["remap"]["managed"] = re_.get("managed") is True
    out["remap"]["no_super"] = re_.get("no_super") is True
    host: set[str] = set()
    for k, v in _hid_items(re_.get("keys"), set(MAPPING_KEYS) - {0xF0}):  # Fn garde toujours son rôle
        v = _dict(v)
        entry = {"deep_at": _int(v.get("deep_at"), 1, 40, 32)}
        for layer in ("tap", "fn", "deep"):
            action = _action(v.get(layer), out["macros"])
            if action and action[0] == MACRO:
                if action[1] not in host and len(host) >= MAX_MACROS:
                    action = None
                else:
                    host.add(action[1])
            entry[layer] = action if layer != "deep" or int(k) in ANALOG_KEYS else None
        if any(entry[layer] for layer in ("tap", "fn", "deep")):
            out["remap"]["keys"][k] = entry
    s = out["oled"]
    s["mode"] = ol.get("mode") if ol.get("mode") in OLED_MODES else "off"
    s["text"] = str(ol.get("text", s["text"]))[:200]
    s["image"] = str(ol.get("image", ""))
    pages = ol.get("pages")
    if isinstance(pages, list):
        s["pages"] = [p for p in OLED_PAGES if p in pages] or s["pages"]
    s["seconds"] = _int(ol.get("seconds"), 2, 120, 8)
    s["invert"] = ol.get("invert") is True
    return out


class Store:
    """Profil actif + liste des profils. L'interface écrit, le moteur relit quand un fichier change."""

    def __init__(self, root: Path | None = None) -> None:
        self.root = root or config_dir()
        self.state_path = self.root / "state.json"
        self.profiles_dir = self.root / "profiles"

    def state(self) -> dict:
        s = read_json(self.state_path)
        name = s.get("profile")
        rules = [r for r in s["rules"] if isinstance(r, list) and len(r) == 2 and all(isinstance(x, str) for x in r)
                 and r[0].strip()] if isinstance(s.get("rules"), list) else []
        return {
            "profile": name if isinstance(name, str) and self.valid_name(name) else "Défaut",
            "layout": s.get("layout") if s.get("layout") in LAYOUTS else "azerty",
            "paused": s.get("paused") is True,  # le clavier tourne sur sa configuration interne
            "gamesense": s.get("gamesense") is True,
            "cs2": s.get("cs2") is True,
            "dota2": s.get("dota2") is True,
            "gsi_token": s["gsi_token"] if re.fullmatch(r"[0-9a-f]{32}", str(s.get("gsi_token"))) else secrets.token_hex(16),
            "memory_ok": str(s.get("memory_ok", ""))[:40],  # modèle et firmware dont l'écriture a réussi l'essai
            "notify": s.get("notify") is True,
            "notify_color": _color(s.get("notify_color"), "#7c8cff"),
            "notify_apps": str(s.get("notify_apps", ""))[:200],
            "notify_text": s.get("notify_text") is not False,
            "instant": s.get("instant") is not False,  # actuation appliquée sans bouton
            "scene": s.get("scene") is not False,  # clavier 3D en arrière-plan
            "rules": rules,  # [programme, profil] : profil appliqué tant que le programme tourne
        }

    def set_state(self, **changes) -> None:
        write_atomic(self.state_path, {**self.state(), **changes})

    @staticmethod
    def valid_name(name: str) -> bool:
        return bool(name.strip()) and len(name) <= 40 and not name.startswith(".") and not re.search(r"[/\\\0\n]", name)

    def path(self, name: str) -> Path:
        if not self.valid_name(name):
            raise ValueError(f"nom de profil invalide : {name!r}")
        return self.profiles_dir / f"{name}.json"

    def names(self) -> list[str]:
        found = {p.stem for p in self.profiles_dir.glob("*.json") if not p.name.startswith(".")}
        return sorted(found | {self.state()["profile"]}, key=str.casefold)

    def load(self, name: str | None = None) -> dict:
        return clean(read_json(self.path(name or self.state()["profile"])))

    def save(self, profile: dict, name: str | None = None) -> None:
        write_atomic(self.path(name or self.state()["profile"]), clean(profile))

    def delete(self, name: str) -> None:
        self.path(name).unlink(missing_ok=True)

    def stamp(self, name: str | None = None):
        """Change dès que le profil (actif par défaut) ou l'état général change."""
        out = []
        for p in (self.state_path, self.path(name or self.state()["profile"])):
            try:
                st = p.stat()
                out.append((str(p), st.st_mtime_ns, st.st_ino))
            except OSError:
                out.append((str(p), 0, 0))
        return tuple(out)
