"""Moteur : garde le clavier synchronisé avec le profil actif.

Il tourne dans le service utilisateur ou, à défaut, dans la fenêtre. Un verrou garantit qu'un seul
moteur parle au clavier ; l'autre attend et prend le relais si le premier s'arrête.
"""

from __future__ import annotations

import fcntl
import os
import threading
import time
import uuid
import zlib
from pathlib import Path

from . import effects, oled, onboard
from . import protocol as P
from .audio import Visualizer
from .config import MACRO, Store, clean, read_json, rgb, runtime_dir, write_atomic
from .device import LOCKED, DeviceError, Keyboard, NoPermission
from .gamesense import GameSense
from .inputs import Player, Watcher, capslock_led
from .keys import ANALOG_KEYS, LIGHT_KEYS, SPARE_KEYS, positions
from .notify import Notifications
from .sensors import Live, Sensors
from .sysinfo import Sampler, running, screens_off

OLED_REFRESH = 1.0  # le clavier peut redessiner son propre écran par-dessus
REFRESH = 10.0  # renvoi périodique d'un éclairage ou d'une image fixe
LAYERS = (("tap", P.BASE), ("fn", P.FN), ("deep", P.DEEP))


def analog_reports(analog: dict, model: P.Model = P.TKL_2023) -> list[P.Report]:
    """Toutes les trames d'un réglage d'actuation, dans l'ordre d'envoi."""
    keys = {h: analog["keys"].get(str(h), analog["default"]) for h in ANALOG_KEYS}
    out = [
        P.actuation({h: k["act"] for h, k in keys.items()}, model.table),
        P.rapid_trigger_sensitivity({h: k["sens"] for h, k in keys.items()}),
        P.release_mode({h: k["mode"] for h, k in keys.items()}),
    ]
    if analog["rapid_tap"] and analog["pairs"]:
        out.append(P.rapid_tap_pairs([tuple(p) for p in analog["pairs"]]))
        out.append(P.rapid_tap_enable(True))
    else:
        out.append(P.rapid_tap_enable(False))
    return out


def resolve(remap: dict) -> tuple[dict[int, dict[int, tuple[int, int]]], dict[int, int], dict[int, str]]:
    """(actions par couche, seuils d'appui profond, macro déclenchée par chaque touche F13 à F24).

    Une macro ne vit pas dans le clavier : la touche y envoie F13, F14… et le PC joue la macro à la réception.
    """
    entries = {int(h): e for h, e in remap["keys"].items()}
    taken = {a[1] for e in entries.values() for n, _ in LAYERS if (a := e[n]) and a[0] == P.KEYBOARD}
    spare = iter(h for h in SPARE_KEYS if h not in taken)
    signal: dict[str, int] = {}
    layers: dict[int, dict[int, tuple[int, int]]] = {P.BASE: {}, P.FN: {}, P.DEEP: {}}
    for hid, e in entries.items():
        for field, layer in LAYERS:
            action = e[field]
            if action and action[0] == MACRO:
                if action[1] not in signal:
                    code = next(spare, None)
                    if code is None:
                        continue
                    signal[action[1]] = code
                action = (P.KEYBOARD, signal[action[1]])
            if action:
                layers[layer][hid] = tuple(action)
    if remap.get("no_super"):
        layers[P.BASE] |= {0xE3: (P.UNBOUND, 0), 0xE7: (P.UNBOUND, 0)}
    return layers, {h: entries[h]["deep_at"] for h in layers[P.DEEP]}, {c: n for n, c in signal.items()}


def status_path() -> Path:
    return runtime_dir() / "status.json"


def read_status() -> dict:
    """État publié par le moteur en marche ; vide s'il n'y en a pas."""
    s = read_json(status_path())
    pid = s.get("pid")
    if not isinstance(pid, int):
        return {}
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return {}
    except PermissionError:
        pass
    return s


class Request:
    """Demande ponctuelle de la fenêtre au moteur (configurations internes du clavier)."""

    def __init__(self, op: str, **args) -> None:
        self.id = uuid.uuid4().hex
        write_atomic(runtime_dir() / "request.json", {"id": self.id, "op": op, **args})

    def answer(self) -> dict | None:
        a = read_json(runtime_dir() / "answer.json")
        return a if a.get("id") == self.id else None


class Lock:
    def __init__(self) -> None:
        runtime_dir().mkdir(parents=True, exist_ok=True)
        self._f = open(runtime_dir() / "engine.lock", "w")

    def acquire(self) -> bool:
        try:
            fcntl.flock(self._f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except BlockingIOError:
            return False

    def release(self) -> None:
        self._f.close()


def memory_key(model: P.Model, firmware: str | None) -> str:
    """Ce pour quoi un essai d'écriture vaut : un autre modèle ou firmware le demande à nouveau."""
    return f"{model.pid:04x}:{firmware}"


def backup_dir(store: Store) -> Path:
    return store.root / "sauvegardes"


def backup(store: Store, slot: int, blob: bytes) -> Path:
    folder = backup_dir(store)
    folder.mkdir(parents=True, exist_ok=True)
    note = "" if onboard.valid(blob) else "_abimee"
    path = folder / f"{time.strftime('%Y-%m-%d_%H-%M-%S')}_config{slot + 1}{note}.bin"
    path.write_bytes(blob)
    return path


class Engine:
    def __init__(self, store: Store | None = None, role: str = "service", open_keyboard=Keyboard,
                 player: Player | None = None) -> None:
        self.store = store or Store()
        self.role = role
        self._open = open_keyboard
        self._stop = threading.Event()
        self.kb: Keyboard | None = None
        self.firmware: str | None = None
        self.sampler, self.audio, self.sense = Sampler(), Visualizer(), GameSense()
        self.notes = Notifications()
        self.player = player or Player()
        self.watcher = Watcher(self._typed)
        self.live = Live()
        self._status: dict = {}
        self._stamp = None
        self._auto: str | None = None
        self._live_wanted = False
        self._next_scan = self._next_watch = 0.0
        self._led = None
        self._screens_off = False
        self._macros: dict[int, str] = {}
        self.state: dict = {}
        self.profile: dict = {}
        self.active = ""
        self.pos: dict = {}
        self.warning = ""
        self._forget()

    def stop(self) -> None:
        self._stop.set()

    def _forget(self) -> None:
        """Le clavier vient d'être (re)branché, de sortir de veille ou de changer de configuration : tout renvoyer."""
        self._light_owned = False
        self._light_sent = None
        self._light_at = 0.0
        self._analog_sent = None
        self._remap_sent = None
        self._fn_owned = self._deep_owned = False
        self._oled_owned = False
        self._oled_key = None
        self._oled_sent = None
        self._oled_mode = ""
        self._oled_at = 0.0
        self._frames: list = []
        self.sensors = Sensors(self.kb.model if self.kb else P.TKL_2023)
        self._glow: dict[int, float] = {}
        self._down: set[int] = set()
        self._presses: list[tuple[int, float]] = []
        self._typed_at = time.monotonic()
        self._sense_retry = 0.0
        self._sensing = False
        self.warning = ""

    def _publish(self, **s) -> None:
        s = {"pid": os.getpid(), "role": self.role, "profile": self.active, "paused": self.state.get("paused", False),
             **s}
        if s != self._status:
            self._status = s
            write_atomic(status_path(), s)

    def _publish_ok(self, now: float) -> None:
        warning = self.warning or self.player.error or self.audio.error or self.sense.error or self.notes.error
        self._publish(connected=True, firmware=self.firmware, model=self.kb.model.name,
                      flash=self.kb.flash, oled=self._oled_mode if self._oled_owned else "off",
                      oled_sum=zlib.crc32(self._oled_sent) if self._oled_owned else 0,
                      tested=self.firmware in self.kb.model.firmwares, error=None, sensors=now >= self._sense_retry,
                      inputs=self.watcher.active, warning=warning)

    # --- boucle ---------------------------------------------------------------------------------
    def run(self) -> None:
        lock = Lock()
        try:
            while not lock.acquire():
                if self._stop.wait(0.5):
                    return
            try:
                self._run_locked()
            finally:
                status_path().unlink(missing_ok=True)
        finally:
            lock.release()

    def _run_locked(self) -> None:
        slept = time.clock_gettime(time.CLOCK_BOOTTIME) - time.monotonic()
        next_check = 0.0
        try:
            while not self._stop.is_set():
                now = time.monotonic()
                try:
                    if self.kb is None:
                        self.kb = self._open()
                        self.firmware = self.kb.firmware()
                        self.kb.flash |= self.store.state()["memory_ok"] == memory_key(self.kb.model, self.firmware)
                        self._forget()
                    offset = time.clock_gettime(time.CLOCK_BOOTTIME) - time.monotonic()
                    if offset - slept > 2:
                        self._forget()
                    slept = offset
                    if now >= next_check:
                        next_check = now + 0.1
                        self._reload(now)
                        self._live_wanted = self.live.wanted()
                        self._serve()
                    self._analog()
                    self._remap()
                    self._sense(now)
                    self._lighting(now)
                    self._oled(now)
                    self._publish_ok(now)
                except DeviceError as e:
                    self._drop()
                    self._publish(connected=False, firmware=None, error=str(e), permission=isinstance(e, NoPermission))
                    self._stop.wait(1.0)
                    continue
                period = 1 / effects.FPS if self._animated(now) or self._sensing else 0.1
                if self._sensing and self._live_wanted:
                    period = 1 / 60  # la fenêtre montre la pression : au plus vite, sans presser l'éclairage
                self._stop.wait(max(0.001, period - (time.monotonic() - now)))
        finally:
            for part in (self.sampler, self.watcher, self.player):
                part.stop()
            self.audio.run(False)
            self.sense.run(set())
            self.notes.run(False)
            self.live.clear()
            self._leave()

    def _drop(self) -> None:
        if self.kb is not None:
            self.kb.close()
            self.kb = None

    def _leave(self) -> None:
        """À l'arrêt : rend l'écran, et l'éclairage s'il était animé (sinon il resterait figé)."""
        if self.kb is None:
            return
        try:
            if self._oled_owned:
                self.kb.send(P.oled_release())
            if self._light_owned and self._animated(time.monotonic()):
                self.kb.send(P.lighting_release())
        except DeviceError:
            pass
        self._drop()

    def _reload(self, now: float) -> None:
        self.state = self.store.state()
        self.sense.run({g for g in ("gamesense", "cs2", "dota2") if self.state[g]}, self.state["gsi_token"])
        self.notes.run(self.state["notify"] and not self.state["paused"], self.state["notify_apps"])
        if now >= self._next_scan:
            self._next_scan = now + 2
            self._screens_off = screens_off()
            names = self.store.names()
            rules = {program: profile for program, profile in reversed(self.state["rules"]) if profile in names}
            self._auto = rules.get(running([p for p, _ in self.state["rules"] if p in rules]))
        name = self._auto or self.state["profile"]
        stamp = (self.state["paused"], self.store.stamp(name))
        if stamp != self._stamp:
            self._stamp, self.active = stamp, name
            self.profile = clean({}) if self.state["paused"] else self.store.load(name)
            self.pos = positions(self.state["layout"])
            self._next_watch = 0.0
        li = self.profile["lighting"]
        needed = bool(self.profile["remap"]["keys"] and self.profile["macros"]) or li["idle"]["after"] > 0 \
            or li["reactive"]["effect"] != "none"
        if not needed:
            self.watcher.stop()
        elif now >= self._next_watch:
            self._next_watch = now + 5
            self.watcher.start()
        if self._macros and not self.watcher.active:
            self.warning = "Macros : accès à la frappe fermé. Active-le dans la page Macros."
        elif self.warning.startswith("Macros"):
            self.warning = ""

    # --- frappe -----------------------------------------------------------------------------------
    def _typed(self, hid: int, down: bool) -> None:
        """Appelé par Watcher (événements) ou par la lecture des capteurs."""
        now = time.monotonic()
        self._typed_at = now
        name = self._macros.get(hid)
        if name:
            macro = self.profile["macros"].get(name)
            if macro:
                (self.player.press if down else self.player.release)(name, macro)
        elif down:
            self._presses = [p for p in self._presses if now - p[1] < effects.RIPPLE][-12:] + [(hid, now)]

    def _idle(self, now: float) -> bool:
        after = self.profile["lighting"]["idle"]["after"]
        return after > 0 and now - self._typed_at > after * 60

    def _effective(self, now: float) -> dict:
        """Éclairage du moment : celui du profil, ou celui de la veille."""
        li = self.profile["lighting"]
        if li["screen_off"] < 100 and self._screens_off:
            li = {**li, "brightness": round(li["brightness"] * li["screen_off"] / 100)}
        if li["effect"] == "onboard" or not self._idle(now):
            return li
        idle = li["idle"]
        return {**li, "effect": "static" if idle["effect"] == "off" else idle["effect"],
                "base": "#000000" if idle["effect"] == "off" else idle["color"], "stops": [[0, idle["color"]]],
                "keys": {}, "caps": ""}

    def _animated(self, now: float) -> bool:
        li = self.profile.get("lighting")
        if self.notes.pulse(now) > 0:
            return True
        if not li or li["effect"] == "onboard" or not li["brightness"]:
            return False
        recent = self._presses and now - self._presses[-1][1] < effects.RIPPLE
        return self._effective(now)["effect"] in effects.ANIMATED or bool(recent and li["reactive"]["effect"] != "none")

    # --- sections -------------------------------------------------------------------------------
    def _analog(self) -> None:
        analog = self.profile["analog"]
        if not analog["managed"]:
            self._analog_sent = None
            return
        reports = analog_reports(analog, self.kb.model)
        if reports != self._analog_sent:
            for r in reports:
                self.kb.send(r)
            self._analog_sent = reports

    def _fn_base(self) -> dict[int, tuple[int, ...]] | None:
        """Couche Fn d'origine, lue une seule fois puis gardée sur disque pour pouvoir la rétablir."""
        path = self.store.root / f"fn-origine-{self.kb.model.pid:04x}-{self.firmware or 'inconnu'}.json"
        saved = {int(k): tuple(v) for k, v in read_json(path).items() if k.isdigit()}
        if set(saved) == set(P.layer_keys(P.FN)):
            return saved
        layer = self.kb.mappings(P.FN)
        if layer:
            write_atomic(path, {str(k): list(v) for k, v in layer.items()})
        return layer

    def _remap(self) -> None:
        remap = self.profile["remap"]
        if not remap["managed"] and self._remap_sent is None:
            self._macros = {}
            return
        if not remap["managed"]:  # ce profil n'a pas d'affectations : on défait celles du précédent
            remap = {"keys": {}}
        if remap == self._remap_sent:
            return
        layers, deep_at, self._macros = resolve(remap)
        self._fn_owned |= bool(layers[P.FN])
        self._deep_owned |= bool(layers[P.DEEP])
        self.warning = ""
        want = {P.BASE: P.key_mappings(layers[P.BASE])}
        if self._fn_owned:
            base = self._fn_base()
            if base is None:
                self.warning = "Couche Fn illisible : elle n'a pas été modifiée."
            else:
                want[P.FN] = P.key_mappings(layers[P.FN], P.FN, base)
        if self._deep_owned:
            want[P.DEEP] = P.key_mappings(layers[P.DEEP], P.DEEP)
        for r in want.values():
            self.kb.send(r)
        if self._deep_owned:
            self.kb.send(P.second_actuation(deep_at, self.kb.model.table))
        for layer, report in want.items():  # contrôle : le clavier dit-il bien ce qu'on lui a écrit ?
            got = self.kb.mappings(layer)
            body = report.data[4:4 + 6 * len(P.layer_keys(layer))]
            if got is None:
                self.warning = "Touches envoyées, mais le clavier ne répond pas au contrôle."
            elif b"".join(bytes((h, *v)) for h, v in got.items()) != body:
                self.warning = "Le clavier n'a pas gardé toutes les affectations de touches."
        self._remap_sent = remap

    def _sense(self, now: float) -> None:
        li = self.profile["lighting"]
        lit = li["effect"] != "onboard" and li["brightness"] > 0
        blind = not self.watcher.active  # sans accès à la frappe, les capteurs prennent le relais
        reactive = lit and (li["effect"] == "pressure" or (blind and li["reactive"]["effect"] != "none"))
        idle = lit and blind and li["idle"]["after"] > 0
        self._sensing = (reactive or idle or self._live_wanted) and now >= self._sense_retry
        if not self._sensing:
            self._glow = {}
            self._down.clear()
            self.live.clear()
            return
        if not self.sensors.read(self.kb):
            self._sense_retry = now + 5
            return
        for hid, tenths in self.sensors.depth.items():
            self._glow[hid] = max(tenths / 40, self._glow.get(hid, 0.0) - 0.07)
            if tenths >= 8 and hid not in self._down:
                self._down.add(hid)
                if blind:
                    self._presses = [p for p in self._presses if now - p[1] < effects.RIPPLE][-12:] + [(hid, now)]
            elif tenths < 5:
                self._down.discard(hid)
            if tenths >= 5:
                self._typed_at = now
        if self._live_wanted:
            self.live.write(self.sensors.depth)
        else:
            self.live.clear()

    def _caps_on(self) -> bool:
        if self._led is None:
            self._led = capslock_led()
        try:
            return bool(self._led) and self._led.read_text().strip() != "0"
        except OSError:
            self._led = None
            return False

    def _lighting(self, now: float) -> None:
        li = self._effective(now)
        self.audio.run(li["effect"] == "audio" and li["brightness"] > 0)
        overlay, pulse = self.sense.overlay(), self.notes.pulse(now)
        if li["effect"] == "onboard" and not overlay and not pulse:
            if self._light_owned:
                self.kb.send(P.lighting_release())
                self._light_owned, self._light_sent = False, None
            return
        if now - self._light_at < 0.9 / effects.FPS:
            return  # une image d'éclairage toutes les 40 ms au plus
        if li["effect"] == "onboard":
            colors = {}
        else:
            colors = effects.frame(li, self.pos, now, self._glow, self._presses, self.audio.bands)
        if li["caps"] and self._caps_on():
            colors[0x39] = rgb(li["caps"])
        if pulse:
            note = rgb(self.state["notify_color"])
            for h in LIGHT_KEYS:
                c = colors.get(h, (0, 0, 0))
                colors[h] = tuple(round(a + (b - a) * pulse) for a, b in zip(c, note, strict=True))
        if 0xFB in self.kb.model.lights:
            colors.setdefault(0xFB, colors.get(0x4B, (0, 0, 0)))
        colors.update(overlay)
        report = P.lighting(colors, self.kb.model.lights)
        if report != self._light_sent or now - self._light_at > REFRESH:
            self.kb.send(report)
            self._light_owned, self._light_sent, self._light_at = True, report, now

    def _oled(self, now: float) -> None:
        note = self.notes.text(now) if self.state["notify_text"] else ""
        o, game = self.profile["oled"], note or self.sense.screen()
        mode = o["mode"]
        if game:
            mode, o = "text", {**o, "text": game}
        elif mode == "rotate":
            mode = o["pages"][int(now / o["seconds"]) % len(o["pages"])]
        self.sampler.want(mode)
        if mode == "off":
            if self._oled_owned:
                self.kb.send(P.oled_release())
                self._oled_owned, self._oled_key, self._oled_sent = False, None, None
            return
        frame = self._oled_frame(mode, o, now)
        if frame is not None and (frame != self._oled_sent or now - self._oled_at > OLED_REFRESH):
            self.kb.send(P.oled(frame, self.kb.model.oled_columns))
            self._oled_owned, self._oled_sent, self._oled_at, self._oled_mode = True, frame, now, mode

    def _oled_frame(self, mode: str, o: dict, now: float) -> bytes | None:
        """Image à afficher ; None si rien n'a changé et qu'aucun renvoi n'est dû."""
        if mode == "image":
            key = ("image", o["image"], o["invert"])
            if key != self._oled_key:
                self._oled_key = key
                try:
                    self._frames = [(oled.pack(im, o["invert"]), d) for im, d in oled.load_image(o["image"])]
                except (OSError, ValueError, SyntaxError):
                    self._frames = [(oled.pack(oled.text("Image illisible")), 60.0)]
                self._frame_i, self._frame_until = 0, now + self._frames[0][1]
            elif len(self._frames) > 1 and now >= self._frame_until:
                self._frame_i = (self._frame_i + 1) % len(self._frames)
                self._frame_until = now + self._frames[self._frame_i][1]
            return self._frames[self._frame_i][0]
        local = time.localtime()
        key = {"monitor": self.sampler.version, "media": self.sampler.version,
               "clock": (local.tm_yday, local.tm_hour, local.tm_min), "text": o["text"]}[mode]
        key = (mode, key, o["invert"])
        if key == self._oled_key and now - self._oled_at <= OLED_REFRESH:
            return None
        self._oled_key = key
        im = {"monitor": lambda: oled.monitor(self.sampler.stats), "media": lambda: oled.media(self.sampler.track),
              "clock": lambda: oled.clock(local), "text": lambda: oled.text(o["text"])}[mode]()
        return oled.pack(im, o["invert"])

    # --- configurations internes ------------------------------------------------------------------
    def _serve(self) -> None:
        path = runtime_dir() / "request.json"
        req = read_json(path)
        if not req.get("id"):
            return
        path.unlink(missing_ok=True)
        try:
            result = self._handle(req)
        except (DeviceError, ValueError, OSError, KeyError, TypeError) as e:
            result = {"error": str(e) or type(e).__name__}
        write_atomic(runtime_dir() / "answer.json", {"id": req["id"], **result})

    def _handle(self, req: dict) -> dict:
        op, slot = req["op"], req.get("slot")
        if op == "slots":
            starts = [self.kb.slot_start(i) for i in range(P.SLOTS)]
            return {"names": [onboard.name(s) if s else None for s in starts], "backups": self.backups()}
        if slot not in range(P.SLOTS):
            raise ValueError("configuration inconnue")
        if op == "activate":
            if self._light_owned:
                self.kb.send(P.lighting_release())
            if self._oled_owned:
                self.kb.send(P.oled_release())
            self.store.set_state(paused=True)
            self.kb.load_slot(slot)
            self._forget()
            self.profile = clean({})
            return {"done": f"Configuration {slot + 1} active. apexctl laisse le clavier tranquille."}
        if not self.kb.flash:
            raise DeviceError(LOCKED)
        old = self.kb.read_slot(slot)
        if op == "save":
            new = self._build(old, req)
        elif op == "restore":
            new = (backup_dir(self.store) / Path(req["file"]).name).read_bytes()
            if not onboard.valid(new):
                raise ValueError("sauvegarde abîmée : rien n'a été écrit")
        else:
            raise ValueError("demande inconnue")
        saved = backup(self.store, slot, old)
        try:
            self.kb.write_slot(slot, new)
        except DeviceError as e:
            raise DeviceError(f"{e} L'ancienne version est dans {saved.name} : utilise « Restaurer ».") from e
        return {"done": f"Configuration {slot + 1} enregistrée et relue sans erreur."}

    def _build(self, old: bytes, req: dict) -> bytes:
        p = self.store.load(req["profile"])
        layers, deep_at, _ = resolve(p["remap"])
        image = None
        if p["oled"]["mode"] in ("text", "image"):
            im = oled.text(p["oled"]["text"]) if p["oled"]["mode"] == "text" else oled.load_image(p["oled"]["image"])[0][0]
            image = oled.pack(im, p["oled"]["invert"])
        managed = p["remap"]["managed"]
        return onboard.build(old, req["profile"], p["analog"] if p["analog"]["managed"] else None,
                             layers if managed else None, deep_at, self._fn_base() if managed else None, image, self.kb.model)

    def backups(self) -> list[str]:
        return sorted((p.name for p in backup_dir(self.store).glob("*.bin")), reverse=True)[:30]
