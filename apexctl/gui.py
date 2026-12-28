"""Fenêtre de réglage (PySide6) : elle lit et écrit le profil, le moteur fait le reste."""

from __future__ import annotations

import copy
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QIcon, QImage, QSurfaceFormat
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QFileDialog, QGridLayout, QHBoxLayout, QInputDialog, QLineEdit, QListWidget,
    QMainWindow, QMenu, QMessageBox, QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget,
)

from . import effects, oled, scene
from .config import MACRO, MAX_MACROS, MAX_STOPS, OLED_PAGES, Store, clean, rgb
from .engine import Engine, Request, read_status
from .gamesense import install_valve, link, remove_valve, steam_prefixes
from .inputs import CODE_TO_HID, event_nodes
from .keys import ANALOG_KEYS, LAYOUTS, LIGHT_KEYS, MAPPING_KEYS, layout, positions
from .protocol import (
    CONSUMER, KEYBOARD, MAX_PAIRS, MODE_NORMAL, MODE_PROTECTION, MODE_RAPID_TRIGGER, SLOTS,
)
from .sensors import Live
from .sysinfo import Sampler
from .widgets import (
    ACCENT, BAD, OK, QSS, WARN, Board, Card, ColorEditor, Combo, Hero, Logo, ScreenPreview, Stack, Swatch, Switch, SwitchView, Tile,
    Well, button, label, mm, nav_icon, row, slider,
)

SERVICE = "apexctl.service"
ACCESS_TOOL = "/usr/lib/apexctl/macros-access"
HOME, LIGHT, ACTUATION, KEYS, MACROS, SCREEN, APPS, GAMES, DEVICE = range(9)
PAGES = (("home", "Accueil"), ("light", "Éclairage"), ("act", "Actuation"), ("keys", "Touches"), ("macro", "Macros"),
         ("oled", "Écran OLED"), ("apps", "Applis"), ("games", "Jeux"), ("device", "Clavier"))
SWATCHES = ("#ffffff", "#ff3b30", "#ffa21f", "#35e06a", "#22d3ee", "#4f8cff", "#a855f7", "#ff5fa2", "#000000")
EFFECT_NAMES = (
    ("static", "Couleur unique"), ("gradient", "Dégradé fixe"), ("shift", "Dégradé animé"), ("breathing", "Respiration"),
    ("reflect", "Reflet"), ("wave", "Vague arc-en-ciel"), ("spectrum", "Spectre"), ("ripple", "Onde"),
    ("pressure", "Pression des touches"), ("audio", "Visualiseur audio"), ("image", "Image ou GIF"), ("off", "Éteint"),
    ("onboard", "Éclairage du clavier"))
EFFECT_HINTS = {
    "onboard": "Le clavier affiche l'éclairage qu'il a en mémoire. Choisis un effet pour le changer.",
    "pressure": "Une touche s'éclaire à mesure que tu l'enfonces. Échap, F1 à F12 et les flèches n'ont pas de capteur.",
    "image": "Choisis le fichier dans la page Applis.",
    "audio": "Les touches suivent le son joué par le PC, des graves à gauche aux aigus à droite.",
    "wave": "Cet effet choisit lui-même ses couleurs.", "spectrum": "Cet effet choisit lui-même ses couleurs.",
}
SPECIAL_ACTIONS = (
    ("Rien", (0, 0)), ("Vol. +", (CONSUMER, 0xE9)), ("Vol. -", (CONSUMER, 0xEA)), ("Muet", (CONSUMER, 0xE2)),
    ("Lecture", (CONSUMER, 0xCD)), ("Suivant", (CONSUMER, 0xB5)), ("Précédent", (CONSUMER, 0xB6)),
    ("Clic gauche", (1, 0)), ("Clic droit", (2, 0)), ("Clic milieu", (3, 0)), ("Souris 4", (4, 0)), ("Souris 5", (5, 0)),
    ("Molette haut", (0x31, 0)), ("Molette bas", (0x32, 0)),
    ("Impr. écran", (KEYBOARD, 0x46)), ("Arrêt défil.", (KEYBOARD, 0x47)), ("Pause", (KEYBOARD, 0x48)),
    *((f"F{n}", (KEYBOARD, 0x5B + n)) for n in range(13, 25)),
)
KEY_NAMES = {0x2A: "Retour arrière", 0x2C: "Espace", 0x4B: "Page préc.", 0x4E: "Page suiv.",
             0x4F: "Flèche droite", 0x50: "Flèche gauche", 0x51: "Flèche bas", 0x52: "Flèche haut",
             0xE0: "Ctrl gauche", 0xE1: "Maj gauche", 0xE3: "Super gauche",
             0xE4: "Ctrl droit", 0xE5: "Maj droite", 0xE7: "Super droit"}
WASD = (0x1A, 0x04, 0x16, 0x07)
PRESETS = (  # (nom, réglage de base, réglage de ZQSD)
    ("Jeu de tir : ZQSD très sensibles", {"act": 18, "mode": 0, "sens": 2}, {"act": 4, "mode": 2, "sens": 2}),
    ("Tout réactif", {"act": 8, "mode": 2, "sens": 3}, None),
    ("Saisie de texte, moins de fautes", {"act": 22, "mode": 0, "sens": 2}, None),
    ("Réglage d'usine, 1,8 mm", {"act": 18, "mode": 0, "sens": 2}, None),
)
IDLE_DELAYS = ((0, "Jamais"), (1, "1 min"), (5, "5 min"), (10, "10 min"), (30, "30 min"), (60, "1 h"), (300, "5 h"))
OLED_NAMES = {"off": "Affichage habituel", "monitor": "Infos système", "clock": "Horloge", "media": "Musique",
              "text": "Texte", "image": "Image ou GIF", "rotate": "Pages alternées"}
# Cadrage du clavier 3D : en vedette sur l'accueil, en retrait derrière les réglages.
POSES = {HOME: scene.Pose(pitch=27, dist=27.5, x=0.16, y=0.05, light=1.12, shade=0.25)}
BACKDROP = scene.Pose(pitch=36, dist=21, x=0.16, y=-0.05, light=0.62, shade=0.35, sway=1.0, soft=1.0)
PAGE_NAMES = {"monitor": "Système", "clock": "Horloge", "media": "Musique", "text": "Texte"}


class Recorder(QPushButton):
    """Bouton d'enregistrement : capte les touches tant qu'il est actif."""

    def __init__(self, done) -> None:
        super().__init__("Enregistrer des touches")
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self._done = done
        self._steps: list[list[int]] = []
        self._last = 0.0
        self.clicked.connect(self._toggle)

    def _toggle(self) -> None:
        if self.isChecked():
            self._steps, self._last = [], 0.0
            self.setText("Terminer l'enregistrement")
            self.grabKeyboard()
        else:
            self.finish()

    def finish(self) -> None:
        if self.text().startswith("Terminer"):
            self.releaseKeyboard()
            self.setChecked(False)
            self.setText("Enregistrer des touches")
            if self._steps:
                self._done(self._steps)

    def add(self, code: int, down: bool) -> None:
        now = time.monotonic()
        delay = min(10000, round((now - self._last) * 1000)) if self._last else 0
        self._last = now
        if 1 <= code <= 248 and len(self._steps) < 500:
            self._steps.append([code, int(down), delay])

    def keyPressEvent(self, e) -> None:
        if not self.isChecked():
            super().keyPressEvent(e)
        elif not e.isAutoRepeat():
            self.add(e.nativeScanCode() - 8, True)  # X11 et Wayland : code evdev + 8

    def keyReleaseEvent(self, e) -> None:
        if not self.isChecked():
            super().keyReleaseEvent(e)
        elif not e.isAutoRepeat():
            self.add(e.nativeScanCode() - 8, False)


class Window(QMainWindow):
    def __init__(self, store: Store | None = None, open_keyboard=None, demo: bool = False) -> None:
        super().__init__()
        self.setWindowTitle("apexctl by Azog")
        self.resize(1280, 820)
        self.store = store or Store()
        self.demo = demo
        self._open_keyboard = open_keyboard
        self._engine: Engine | None = None
        self._thread: threading.Thread | None = None
        self.sampler, self.live = Sampler(), Live()
        self._loading = True
        self._start = time.monotonic()
        self._oled_key, self._oled_frames = None, []
        self._sensors_ok = self._flash = True
        self._tick, self._shown, self._before_app = False, None, "static"
        self._request: Request | None = None
        self._request_end = 0.0
        self._slots_asked = False
        self._save = QTimer(self, singleShot=True, interval=120)
        self._save.timeout.connect(self._write)
        self._commit = QTimer(self, singleShot=True, interval=180)
        self._commit.timeout.connect(self._apply_analog)
        self._undo: list[dict] = []
        self._build()
        self._load()
        self._page(HOME)
        self._start_engine()
        self._refresh_service()
        self._poll()
        for ms, slot in ((25, self._animate), (400, self._poll)):
            t = QTimer(self, interval=ms)
            t.timeout.connect(slot)
            t.start()

    # --- construction -----------------------------------------------------------------------------
    def _build(self) -> None:
        root = QWidget()
        root.setObjectName("root")
        self.setCentralWidget(root)
        body = QWidget()
        outer = QHBoxLayout(body)
        outer.setContentsMargins(14, 14, 0, 14)
        outer.setSpacing(0)
        self.scene: scene.Scene | None = None
        self.root = root
        self._set_scene(self.store.state()["scene"])
        # Un gestionnaire en mosaïque impose sa taille : on fait défiler plutôt que de couper les réglages.
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(body)
        whole = QVBoxLayout(root)
        whole.setContentsMargins(0, 0, 0, 0)
        whole.addWidget(scroll)
        self.setMinimumSize(420, 320)
        outer.addWidget(self._sidebar())
        main = QVBoxLayout()
        main.setContentsMargins(22, 6, 20, 4)
        main.setSpacing(12)
        outer.addLayout(main, 1)

        self.title = label("", "page")
        self.profiles = Combo(slot=self._switch)
        self.profiles.setMinimumWidth(170)
        more = button("•••", tip="Actions sur le profil")
        menu = QMenu(more)
        for text, slot in (("Dupliquer…", self._new_profile), ("Importer…", self._import), ("Exporter…", self._export)):
            menu.addAction(text, slot)
        self.delete_action = menu.addAction("Supprimer", self._delete_profile)
        more.setMenu(menu)
        self.lead = label("", "lead")
        main.addLayout(row(self.title, None, label("Profil", "muted"), self.profiles, more))
        main.addWidget(self.lead)

        self.alert = Card(name="alert")
        self.alert.box.setContentsMargins(14, 8, 10, 8)
        self.alert_text = label("", "warn")
        self.alert_button = button("Reprendre la main", self._resume)
        self.alert.add(row(self.alert_text, self.alert_button))
        self.alert_text.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        main.addWidget(self.alert)

        self.hero = Hero()
        self.hero.dragged.connect(self._spin)
        main.addWidget(self.hero, 1)

        self.board, self.gauge, self.preview = Board(), SwitchView(), ScreenPreview()
        self.gauge.picked.connect(self._pick_actuation)
        self.board.changed.connect(self._selection_changed)
        self.stage = QWidget()
        stage = QHBoxLayout(self.stage)
        stage.setContentsMargins(0, 0, 0, 0)
        stage.setSpacing(12)
        for w in (self.board, self.preview):
            stage.addWidget(w, 1)
        stage.addWidget(self.gauge)
        main.addWidget(self.stage, 1)

        self.selection = label("", "muted")
        self.quick = []
        for text, hids in (("Tout", MAPPING_KEYS), ("ZQSD", WASD), ("Lettres", range(0x04, 0x1E)),
                           ("F1 à F12", range(0x3A, 0x46)), ("Flèches", range(0x4F, 0x53)), ("Aucune", ())):
            self.quick.append(button(text, lambda hids=hids: self.board.select(hids), "quiet"))
        self.selectors = QWidget()
        self.selectors.setLayout(row(self.selection, *self.quick, spacing=2))
        self.selectors.layout().setContentsMargins(0, 0, 0, 0)
        self.selectors.layout().setStretch(0, 1)
        main.addWidget(self.selectors)

        self.pages = Stack()
        for build in (self._page_home, self._page_light, self._page_analog, self._page_keys, self._page_macros, self._page_oled,
                      self._page_apps, self._page_games, self._page_device):
            self.pages.addWidget(build())
        main.addWidget(self.pages)
        self.layout_main = main

    def _sidebar(self) -> QWidget:
        side = QWidget()
        side.setObjectName("side")
        side.setFixedWidth(206)
        v = QVBoxLayout(side)
        v.setContentsMargins(14, 18, 14, 16)
        v.setSpacing(3)
        v.addWidget(Logo())
        v.addSpacing(18)
        self.nav = QButtonGroup(self)
        for i, (icon, text) in enumerate(PAGES):
            b = button("  " + text, name="nav", checkable=True)
            b.setIcon(nav_icon(icon))
            self.nav.addButton(b, i)
            v.addWidget(b)
        self.nav.idClicked.connect(self._page)
        v.addStretch()
        self.dot, self.state, self.detail = label("●"), label("", "h"), label("", "muted")
        self.dot.setFixedWidth(16)
        v.addLayout(row(self.dot, self.state, None, spacing=4))
        v.addWidget(self.detail)
        return side

    def _cards(self, *cards, stretch=()) -> QWidget:
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(12)
        for i, c in enumerate(cards):
            h.addWidget(c, stretch[i] if stretch else 1)
        return w

    def _choices(self, items, slot) -> tuple[QHBoxLayout, dict]:
        h, group, out = QHBoxLayout(), QButtonGroup(self), {}
        h.setSpacing(6)
        for value, text in items:
            b = button(text, lambda v=value: slot(v), checkable=True)
            group.addButton(b)
            h.addWidget(b)
            out[value] = b
        h.addStretch()
        return h, out

    @staticmethod
    def _form(*lines) -> QGridLayout:
        g = QGridLayout()
        g.setHorizontalSpacing(14)
        g.setVerticalSpacing(10)
        for y, (name, *items) in enumerate(lines):
            name = name if isinstance(name, QWidget) else label(name, "muted")
            name.setWordWrap(False)
            g.addWidget(name, y, 0)
            for x, w in enumerate(items):
                g.addWidget(w, y, x + 1) if isinstance(w, QWidget) else g.addLayout(w, y, x + 1)
        g.setColumnStretch(1, 1)
        return g

    def _set_scene(self, on: bool) -> None:
        if on and self.scene is None and scene.available():
            self.scene = scene.Scene(self.root, self.store.state()["layout"])
            self.scene.refresh = self._feed_scene
            self.scene.setGeometry(self.root.rect())
            self.scene.lower()
            self.scene.show()
        elif not on and self.scene is not None:
            self.scene.shutdown()
            self.scene.hide()
            self.scene.deleteLater()
            self.scene = None

    def _toggle_scene(self, on: bool) -> None:
        if not self._loading:
            self.store.set_state(scene=on)
            self._stamp = self.store.stamp()
            self._set_scene(on)
            self._aim(self.pages.currentIndex())

    def _aim(self, page: int) -> None:
        if self.scene:
            self.scene.aim(POSES.get(page, BACKDROP), 60 if page == HOME else 30)

    def _spin(self, dx: float) -> None:
        if self.scene:
            self.scene.angle += dx * 0.009

    def _feed_scene(self) -> None:
        """Couleurs, enfoncement et écran du moment, juste avant chaque image."""
        li, s = self.profile["lighting"], self.scene
        s.depth = self.board.depth
        if li["effect"] == "onboard":  # couleurs inconnues : un éclairage neutre
            li = {**li, "effect": "gradient", "brightness": 80, "stops": [[0, "#9db8ff"], [50, "#ffffff"]],
                  "direction": "right", "size": 60, "keys": {}}
        glow = {h: d / 40 for h, d in s.depth.items()}
        s.colors = effects.frame(li, self.pos, time.monotonic(), glow, bands=self._fake_bands(li))
        s.oled = self._screen()

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        if self.scene:
            self.scene.setGeometry(self.root.rect())

    def _page_home(self) -> QWidget:
        light = Tile("Éclairage")
        self.home_effect = label("", "lead")
        self.home_bright = slider(0, 100, lambda v: self._light(brightness=v))
        self.home_bright.setToolTip("Luminosité")
        colors = row(*[Swatch(c, self._paint) for c in SWATCHES[:8]], None, spacing=5)
        light.add(self.home_effect, colors, self.home_bright)
        act = Tile("Actuation")
        self.home_act, self.home_act_text = label("", "value"), label("", "muted")
        act.add(self.home_act, self.home_act_text)
        act.box.addStretch()
        screen = Tile("Écran OLED")
        self.home_screen, self.home_screen_text = ScreenPreview(small=True), label("", "muted")
        screen.add(self.home_screen_text, self.home_screen)
        screen.box.addStretch()
        run = Tile("Clavier")
        self.home_service = Switch("Démarrage auto")
        self.home_service.clicked.connect(self._toggle_service)
        self.home_run = label("", "muted")
        run.add(self.home_service, self.home_run)
        run.box.addStretch()
        for tile, page in ((light, LIGHT), (act, ACTUATION), (screen, SCREEN), (run, DEVICE)):
            tile.opened.connect(lambda page=page: self._page(page))
        return self._cards(light, act, screen, run, stretch=(8, 6, 7, 7))

    def _page_light(self) -> QWidget:
        base = Card()
        self.effect = Combo(EFFECT_NAMES, lambda v: self._light(effect=v))
        ready = button("Ambiances")
        menu = QMenu(ready)
        for name, values in effects.PRESETS:
            menu.addAction(name, lambda values=values: self._light(**{"direction": "right", "keys": {}, **values}))
        ready.setMenu(menu)
        self.direction = Combo((("right", "Vers la droite"), ("left", "Vers la gauche"), ("down", "Vers le bas"),
                                ("up", "Vers le haut"), ("out", "Depuis le centre"), ("in", "Vers le centre")),
                               lambda v: self._light(direction=v))
        self.size_ = slider(1, 100, lambda v: self._light(size=v))
        self.speed = slider(1, 100, lambda v: self._light(speed=v))
        self.bright = slider(0, 100, lambda v: self._light(brightness=v))
        self.direction_label, self.size_label = label("Direction", "muted"), label("Taille", "muted")
        self.speed_label = label("Vitesse", "muted")
        base.add(row(label("Effet", "h"), None, ready), self.effect)
        base.add(self._form((self.direction_label, self.direction), (self.size_label, self.size_),
                            (self.speed_label, self.speed), ("Luminosité", self.bright)))
        base.box.addStretch()

        color = Card()
        self.color_title = label("", "h")
        self.colors = ColorEditor(MAX_STOPS)
        self.colors.changed.connect(self._edit_colors)
        self.hex = QLineEdit(maxLength=7)
        self.hex.setFixedWidth(92)
        self.hex.setAccessibleName("Code couleur")
        self.hex.editingFinished.connect(self._type_color)
        self.color_remove = button("Retirer", self.colors.remove, tip="Retire la couleur choisie du dégradé")
        self.swatches = [Swatch(c, self._swatch) for c in SWATCHES]
        self.light_hint = label("", "muted")
        color.add(row(self.color_title, None, self.color_remove, self.hex), self.colors,
                  row(*self.swatches, None, spacing=5), self.light_hint)
        color.box.addStretch()

        more = Card("Réactions")
        self.react = Combo((("none", "Aucune"), ("flash", "Flash"), ("ripple", "Onde")),
                           lambda v: self._layer("reactive", effect=v))
        self.react_color = Well("Couleur de la réaction", lambda c: self._layer("reactive", color=c))
        self.idle_after = Combo(IDLE_DELAYS, lambda v: self._layer("idle", after=v))
        self.idle_effect = Combo((("off", "Éteindre"), ("static", "Fixe"), ("breathing", "Respiration"),
                                  ("spectrum", "Spectre"), ("wave", "Vague")), lambda v: self._layer("idle", effect=v))
        self.idle_color = Well("Couleur au repos", lambda c: self._layer("idle", color=c))
        self.screen_off = Combo(((100, "Ne rien changer"), (50, "Luminosité 50 %"), (20, "Luminosité 20 %"), (0, "Éteindre")),
                                lambda v: self._light(screen_off=v))
        self.caps = Switch("Colorer Verr Maj", lambda on: self._light(caps="#ff3b30" if on else ""))
        self.caps_color = Well("Couleur de Verr Maj activé", lambda c: self._light(caps=c))
        for w in (self.react, self.idle_after, self.idle_effect):
            w.setMinimumContentsLength(4)
        typed, idle = row(self.react, self.react_color), row(self.idle_effect, self.idle_color)
        typed.setStretch(0, 1)
        idle.setStretch(0, 1)
        more.add(self._form(("À la frappe", typed), ("Au repos après", self.idle_after), ("", idle),
                            ("Écran en veille", self.screen_off)), row(self.caps, None, self.caps_color))
        more.box.addStretch()
        return self._cards(base, color, more, stretch=(6, 7, 6))

    def _page_analog(self) -> QWidget:
        c = Card()
        self.act = slider(1, 40, lambda v: self._analog(act=v))
        self.act_value = label("", "value")
        self.act_value.setMinimumWidth(92)
        modes, self.mode = self._choices((
            (MODE_NORMAL, "Normal"), (MODE_RAPID_TRIGGER, "Rapid Trigger"), (MODE_PROTECTION, "Protection")),
            lambda v: self._analog(mode=v))
        self.mode[MODE_RAPID_TRIGGER].setToolTip("La touche se réarme dès qu'elle remonte un peu")
        self.mode[MODE_PROTECTION].setToolTip("Limite les appuis accidentels sur les touches voisines")
        self.sens = slider(1, 40, lambda v: self._analog(sens=v))
        self.sens_value, self.sens_label = label(), label("Sensibilité", "muted")
        g = self._form(("Actuation", self.act, self.act_value), ("Relâchement",),
                       (self.sens_label, self.sens, self.sens_value))
        g.addLayout(modes, 1, 1, 1, 2)
        c.add(g)
        c.box.addStretch()
        self.apply = button("Appliquer", self._apply_analog, "primary")
        self.revert = button("Annuler", self._revert_analog)
        presets = button("Préréglages")
        menu = QMenu(presets)
        for name, base, wasd in PRESETS:
            menu.addAction(name, lambda base=base, wasd=wasd: self._preset(base, wasd))
        presets.setMenu(menu)
        self.unmanage = button("Ne plus gérer", self._unmanage, "quiet",
                               tip="apexctl n'enverra plus ces réglages. Rebranche le clavier pour retrouver les siens.")
        self.analog_hint = label("", "muted")
        self.instant = Switch("Aperçu instantané", self._set_instant)
        self.instant.setToolTip("Chaque changement part aussitôt dans le clavier")
        c.add(row(self.instant, None, self.unmanage), self.analog_hint, row(self.apply, self.revert, presets, None))

        t = Card()
        self.tap = Switch("Rapid Tap", lambda on: self._draft(rapid_tap=on))
        self.tap.setToolTip("Quand deux touches opposées sont enfoncées, décide laquelle compte")
        self.add_pair = button("Ajouter", self._add_pair, tip="Ajouter une paire")
        self.pairs_box = QVBoxLayout()
        self.pairs_box.setSpacing(5)
        t.add(row(self.tap, None, self.add_pair), self.pairs_box)
        t.box.addStretch()
        t.add(label("Certains jeux en ligne interdisent le Rapid Tap, CS2 par exemple.", "warn"))
        return self._cards(c, t, stretch=(7, 6))

    def _page_keys(self) -> QWidget:
        c = Card()
        self.tap_action = Combo(slot=lambda v: self._remap(tap=v))
        self.fn_action = Combo(slot=lambda v: self._remap(fn=v))
        self.deep_action = Combo(slot=lambda v: self._remap(deep=v))
        self.deep_at = slider(1, 40, lambda v: self._remap(deep_at=v))
        self.deep_value = label()
        self.deep_value.setMinimumWidth(54)
        for w in (self.tap_action, self.fn_action, self.deep_action):
            w.setMinimumWidth(170)
        g = self._form(("Appui", self.tap_action), ("Fn + touche", self.fn_action),
                       ("Appui profond", self.deep_action, self.deep_at, self.deep_value))
        g.setColumnStretch(1, 0)
        g.setColumnStretch(2, 1)
        self.keys_hint = label("", "muted")
        c.add(g, self.keys_hint)
        c.box.addStretch()
        d = Card("Mode jeu")
        self.no_super = Switch("Désactiver les touches Super", self._set_no_super)
        self.reset_key = button("Rétablir la sélection", lambda: self._remap(clear=True))
        self.reset_all = button("Tout rétablir", self._remap_reset)
        d.add(self.no_super)
        d.box.addStretch()
        d.add(row(self.reset_key, self.reset_all, None))
        return self._cards(c, d, stretch=(8, 4))

    def _page_macros(self) -> QWidget:
        self.access = Card(name="alert")
        self.access_text = label("", "warn")
        self.access.add(self.access_text, row(button("Ouvrir l'accès", self._open_access), None))
        left = Card("Macros du profil")
        self.macro_list = QListWidget()
        self.macro_list.setMinimumHeight(220)
        self.macro_list.currentTextChanged.connect(lambda _: self._sync())
        self.macro_remove = button("Supprimer", self._remove_macro)
        left.add(self.macro_list, row(button("Nouvelle macro", self._new_macro, "primary"), self.macro_remove, None))
        right = Card()
        self.macro_title = label("", "h")
        self.macro_kind = Combo((("keys", "Jouer des touches"), ("command", "Lancer un programme")),
                                lambda v: self._macro(kind=v))
        self.macro_repeat = Combo((("once", "Une fois"), ("hold", "Tant que la touche est enfoncée"),
                                   ("toggle", "En boucle, jusqu'au prochain appui")), lambda v: self._macro(repeat=v))
        self.macro_command = QLineEdit(maxLength=500)
        self.macro_command.setPlaceholderText("firefox https://archlinux.org")
        self.macro_command.textEdited.connect(lambda v: self._macro(command=v))
        self.recorder = Recorder(lambda steps: self._macro(steps=steps))
        self.macro_flat = button("Délais fixes de 20 ms", self._flatten, tip="Remplace les délais enregistrés")
        self.macro_steps = label("", "muted")
        self.macro_steps.setAlignment(Qt.AlignTop)
        steps = QScrollArea()
        steps.setWidgetResizable(True)
        steps.setWidget(self.macro_steps)
        steps.setMinimumHeight(110)
        self.macro_steps_area = steps
        self.macro_repeat_label, self.macro_command_label = label("Répétition", "muted"), label("Commande", "muted")
        self.macro_kind_label = label("Action", "muted")
        self.macro_hint = label("", "muted")
        right.add(self.macro_title, self._form((self.macro_kind_label, self.macro_kind),
                                               (self.macro_repeat_label, self.macro_repeat),
                                               (self.macro_command_label, self.macro_command)),
                  row(self.recorder, self.macro_flat, None), steps)
        right.box.addStretch()
        right.add(self.macro_hint)
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(12)
        v.addWidget(self.access)
        v.addWidget(self._cards(left, right, stretch=(4, 7)))
        return w

    def _page_oled(self) -> QWidget:
        c = Card()
        modes, self.oled_mode = self._choices((
            ("off", "Écran du clavier"), ("monitor", "Système"), ("clock", "Horloge"), ("media", "Musique"),
            ("text", "Texte"), ("image", "Image ou GIF"), ("rotate", "Alterner")), self._oled_choice)
        c.add(modes)
        self.oled_text = QLineEdit(maxLength=200, placeholderText="Écris ici le texte à afficher sur le clavier")
        self.oled_text.textEdited.connect(lambda v: self._oled(text=v))
        self.oled_file = button("Choisir un fichier…", self._choose_image)
        self.oled_path = label("", "muted")
        self.oled_file_row = QWidget()
        self.oled_file_row.setLayout(row(self.oled_file, self.oled_path))
        self.oled_file_row.layout().setContentsMargins(0, 0, 0, 0)
        self.oled_file_row.layout().setStretch(1, 1)
        self.oled_pages = {p: Switch(PAGE_NAMES[p], lambda on, p=p: self._oled_page(p, on)) for p in OLED_PAGES}
        self.oled_seconds = Combo(((5, "5 s"), (8, "8 s"), (15, "15 s"), (30, "30 s")), lambda v: self._oled(seconds=v))
        self.oled_rotate = QWidget()
        self.oled_rotate.setLayout(row(*self.oled_pages.values(), label("Chaque page dure", "muted"), self.oled_seconds,
                                       None, spacing=16))
        self.oled_rotate.layout().setContentsMargins(0, 0, 0, 0)
        self.invert = Switch("Inverser le noir et le blanc", lambda on: self._oled(invert=on))
        self.oled_hint = label("", "muted")
        c.add(self.oled_text, self.oled_file_row, self.oled_rotate, self.invert, self.oled_hint)
        return self._cards(c)

    def _app(self, icon: str, title: str, text: str, slot, *more) -> tuple[Card, Switch, object]:
        c = Card()
        picture = label()
        picture.setPixmap(nav_icon(icon).pixmap(30, 30, QIcon.Normal, QIcon.On))
        switch = Switch("", slot)
        note = label(text, "muted")
        c.add(row(picture, label(title, "h"), None, switch, spacing=10), note)
        c.box.addStretch()
        if more:
            c.add(row(*more, None))
        return c, switch, note

    def _page_apps(self) -> QWidget:
        audio, self.app_audio, _ = self._app(
            "wave", "Visualiseur audio", "Les touches dansent au rythme du son joué par le PC.",
            lambda on: self._app_effect("audio", on), button("Couleurs", lambda: self._page(LIGHT)))
        image, self.app_image, self.app_image_text = self._app(
            "picture", "Image sur les touches", "", self._app_picture, button("Choisir un fichier…", self._choose_light_image))
        music, self.app_music, _ = self._app(
            "music", "Musique en cours", "Titre et artiste sur l'écran : Spotify, Tidal, Deezer, navigateur…",
            lambda on: self._loading or self._oled(mode="media" if on else "off"))
        self.notify_color = Well("Couleur du clignotement", lambda c: self._set_app(notify_color=c))
        self.notify_apps = QLineEdit(maxLength=200)
        self.notify_apps.setPlaceholderText("toutes les applis")
        self.notify_apps.setToolTip("Noms séparés par des virgules, par exemple : discord, signal")
        self.notify_apps.editingFinished.connect(lambda: self._set_app(notify_apps=self.notify_apps.text().strip()))
        self.notify_text = Switch("Titre à l'écran", lambda on: self._set_app(notify_text=on))
        notes, self.app_notify, _ = self._app(
            "bell", "Discord et notifications", "Le clavier clignote quand un message arrive.",
            lambda on: self._set_app(notify=on), self.notify_color, self.notify_apps)
        notes.add(self.notify_text)
        cs2, self.app_cs2, self.app_cs2_text = self._app(
            "target", "Counter-Strike 2", "Vie sur F1 à F12, balles sur les chiffres, bombe posée et flash.",
            lambda on: self._valve("cs2", on))
        dota, self.app_dota2, self.app_dota2_text = self._app(
            "shield", "Dota 2", "Vie et mana du héros. Ajoute -gamestateintegration aux options de lancement.",
            lambda on: self._valve("dota2", on))
        w = QWidget()
        g = QGridLayout(w)
        g.setContentsMargins(0, 0, 0, 0)
        g.setSpacing(12)
        for i, c in enumerate((audio, image, music, notes, cs2, dota)):
            g.addWidget(c, i // 3, i % 3)
        for n in range(3):
            g.setColumnStretch(n, 1)
        g.setRowStretch(2, 1)
        return w

    def _set_app(self, **changes) -> None:
        if not self._loading:
            self.store.set_state(**changes)
            self._stamp = self.store.stamp()

    def _app_effect(self, effect: str, on: bool) -> None:
        """Allume un effet, ou rend celui d'avant."""
        if self._loading:
            return
        now = self.profile["lighting"]["effect"]
        if on and now != effect:
            self._before_app = now
        self._light(effect=effect if on else self._before_app if self._before_app != effect else "static")

    def _app_picture(self, on: bool) -> None:
        if self._loading:
            return
        if on and not self.profile["lighting"]["image"]:
            self._choose_light_image()
        else:
            self._app_effect("image", on)

    def _choose_light_image(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Image ou GIF pour les touches", "",
                                              "Images (*.png *.jpg *.jpeg *.gif *.bmp *.webp)")
        if path:
            if effects.picture(path, 0) is None:
                QMessageBox.warning(self, "apexctl", "Ce fichier n'est pas une image lisible.")
            else:
                self.profile["lighting"]["image"] = path
                self._app_effect("image", True)
        self._sync()

    def _valve(self, game: str, on: bool) -> None:
        if self._loading:
            return
        note, token = getattr(self, f"app_{game}_text"), self.store.state()["gsi_token"]
        try:
            if on:
                on = install_valve(game, token)
                note.setText("Prêt. Relance le jeu s'il est ouvert." if on else "Jeu introuvable dans tes bibliothèques Steam.")
            else:
                remove_valve(game)
                note.setText("Fichier retiré du jeu.")
        except OSError as e:
            note.setText(f"Impossible d'écrire dans le dossier du jeu : {e.strerror}")
            on = False
        self._set_app(**{game: on, "gsi_token": token})
        self._sync()

    def _sync_apps(self) -> None:
        li, state = self.profile["lighting"], self.store.state()
        self.app_audio.setChecked(li["effect"] == "audio")
        self.app_image.setChecked(li["effect"] == "image")
        self.app_image_text.setText(Path(li["image"]).name if li["image"] else "Un GIF ou une image devient un éclairage.")
        self.app_music.setChecked(self.profile["oled"]["mode"] == "media")
        self.app_notify.setChecked(state["notify"])
        self.notify_color.show_color(state["notify_color"])
        self.notify_text.setChecked(state["notify_text"])
        if not self.notify_apps.hasFocus():
            self.notify_apps.setText(state["notify_apps"])
        self.app_cs2.setChecked(state["cs2"])
        self.app_dota2.setChecked(state["dota2"])

    def _page_games(self) -> QWidget:
        c = Card("Un profil par programme")
        c.add(label("Le profil s'active quand le programme démarre, et l'ancien revient quand il se ferme. "
                    "Indique le nom de l'exécutable, par exemple cs2 ou eldenring.exe.", "muted"))
        self.rules_box = QVBoxLayout()
        self.rules_box.setSpacing(6)
        c.add(self.rules_box, row(button("Ajouter un programme", self._add_rule), None))
        c.box.addStretch()
        d = Card("GameSense")
        self.gamesense = Switch("Laisser les jeux piloter le clavier", self._set_gamesense)
        self.gamesense_link = button("Déclarer aux jeux Steam", self._link_games)
        self.gamesense_text = label("Les jeux compatibles affichent vie, munitions ou alertes sur les touches et l'écran. "
                                    "Sous Proton, déclare apexctl aux jeux installés, puis relance-les.", "muted")
        d.add(self.gamesense, self.gamesense_text, row(self.gamesense_link, None))
        d.box.addStretch()
        return self._cards(c, d, stretch=(7, 5))

    def _page_device(self) -> QWidget:
        c = Card("Configurations enregistrées dans le clavier")
        c.add(label("Elles marchent sans apexctl, sur n'importe quel PC. « Enregistrer ici » y copie l'actuation, les "
                    "touches et l'écran du profil affiché en haut. L'éclairage et les macros restent sur le PC.", "muted"))
        self.slot_rows = []
        for i in range(SLOTS):
            name = label("…")
            use = button("Activer", lambda i=i: self._ask("activate", slot=i))
            save = button("Enregistrer ici", lambda i=i: self._save_slot(i))
            num = label(str(i + 1), "h")
            num.setFixedWidth(18)
            line = row(num, name, use, save)
            line.setStretch(1, 1)
            c.add(line)
            self.slot_rows.append((name, use, save))
        self.slot_hint = label("", "muted")
        self.slot_note = label("Écriture bloquée tant qu'elle n'est pas vérifiée sur ton clavier : lance « apexctl memoire » dans un "
                               "terminal. Lire et activer restent possibles.", "warn")
        self.slot_note.hide()
        self.backups = Combo()
        self.backup_slot = Combo([(i, f"dans la {i + 1}") for i in range(SLOTS)])
        self.restore = button("Restaurer", self._restore_slot)
        c.box.addSpacing(6)
        c.add(self.slot_hint, self.slot_note, row(label("Sauvegardes", "muted"), self.backups, self.backup_slot, self.restore))
        c.box.itemAt(c.box.count() - 1).layout().setStretch(1, 1)
        c.box.addStretch()
        d = Card("Application")
        self.service = Switch("Rester actif en arrière-plan et au démarrage")
        self.service.setToolTip("Active le service systemd utilisateur « apexctl »")
        self.service.clicked.connect(self._toggle_service)
        self.layouts = Combo([(k, v[0]) for k, v in LAYOUTS.items()], self._set_layout)
        self.about = label("", "muted")
        self.scene_switch = Switch("Clavier 3D en arrière-plan", self._toggle_scene)
        d.add(self.service, self.scene_switch, self._form(("Disposition", self.layouts)), self.about)
        d.box.addStretch()
        d.add(label("Le firmware se met à jour avec SteelSeries GG sous Windows : apexctl n'y touche pas.", "muted"))
        return self._cards(c, d, stretch=(8, 5))

    # --- données ----------------------------------------------------------------------------------
    def _load(self) -> None:
        state = self.store.state()
        self.name, self.layout_name = state["profile"], state["layout"]
        self.profile = self.store.load()
        self.draft = copy.deepcopy(self.profile["analog"])
        self.pos = positions(self.layout_name)
        self._stamp = self.store.stamp()
        self._loading = True
        self.board.set_layout(self.layout_name)
        self.layouts.choose(self.layout_name)
        self.quick[1].setText("ZQSD" if self.layout_name == "azerty" else "WASD")
        self.profiles.clear()
        for n in self.store.names():
            self.profiles.addItem(n, n)
        self.profiles.choose(self.name)
        self.delete_action.setEnabled(self.profiles.count() > 1)
        li, o = self.profile["lighting"], self.profile["oled"]
        self.bright.setValue(li["brightness"])
        self.colors.current = 0
        self.speed.setValue(li["speed"])
        self.oled_text.setText(o["text"])
        self.gamesense.setChecked(state["gamesense"])
        self.scene_switch.setChecked(state["scene"])
        self.instant.setChecked(state["instant"])
        self._undo = []
        if self.scene:
            self.scene.set_layout(self.layout_name)
        self._fill_macros()
        self._fill_actions()
        self._loading = False
        self._sync_rules()
        self._sync()

    def _fill_actions(self) -> None:
        _, keys, names = layout(self.layout_name)
        items = [(KEY_NAMES.get(k.hid, names[k.hid]), (KEYBOARD, k.hid)) for k in keys if k.hid != 0xF0]
        items.sort(key=lambda i: (len(i[0]) > 1, i[0].casefold()))
        for combo, first in ((self.tap_action, "Fonction normale"), (self.fn_action, "Raccourci d'origine"),
                             (self.deep_action, "Aucun")):
            combo.clear()
            combo.addItem(first, None)
            for name in self.profile["macros"]:
                combo.addItem(f"Macro : {name}", [MACRO, name])
            for text, action in (*SPECIAL_ACTIONS, *items):
                combo.addItem(text, list(action))
        self.action_names = {a: text for text, a in SPECIAL_ACTIONS}
        self.action_names |= {(KEYBOARD, k.hid): names[k.hid] or "Espace" for k in keys}

    def _action_name(self, action) -> str:
        return action[1] if action[0] == MACRO else self.action_names.get(tuple(action), "?")

    def _write(self) -> None:
        self.store.save(self.profile, self.name)
        if self.store.state()["paused"]:  # régler quelque chose, c'est vouloir le voir sur le clavier
            self.store.set_state(paused=False)
        self._stamp = self.store.stamp()

    def _flush(self) -> None:
        if self._save.isActive():
            self._save.stop()
            self._write()

    def _touch(self) -> None:
        self._save.start()
        self._sync()

    def _light(self, **changes) -> None:
        if not self._loading:
            self.profile["lighting"].update(changes)
            self._touch()

    def _layer(self, name: str, **changes) -> None:
        if not self._loading:
            self.profile["lighting"][name].update(changes)
            if self.profile["lighting"]["effect"] == "onboard":
                self.profile["lighting"]["effect"] = "static"
            self._touch()

    def _oled(self, **changes) -> None:
        if not self._loading:
            self.profile["oled"].update(changes)
            self._touch()

    def _oled_page(self, page: str, on: bool) -> None:
        pages = [p for p in OLED_PAGES if (on if p == page else p in self.profile["oled"]["pages"])]
        if pages:
            self._oled(pages=pages)
        else:
            self._sync()

    def _editing(self) -> str:
        """Ce que règle l'éditeur de couleurs : la sélection, le dégradé ou la couleur unique."""
        return "keys" if self.board.selected else "stops" if self.profile["lighting"]["effect"] in effects.STOPS else "base"

    def _edit_colors(self, stops: list) -> None:
        if self._loading:
            return
        if self._editing() == "stops":
            self._light(stops=stops)
        else:
            self._paint(stops[0][1])

    def _type_color(self) -> None:
        try:
            color = "#%02x%02x%02x" % rgb(self.hex.text().strip())
        except ValueError:
            self._sync()
            return
        if color != self.colors.color:
            self.colors.set_color(color)

    def _swatch(self, color: str) -> None:
        self.colors.set_color(color)

    def _paint(self, color: str) -> None:
        """Colorie la sélection, sinon tout le clavier."""
        li, chosen = self.profile["lighting"], self.board.selected
        alone = li["effect"] in ("wave", "spectrum", "image", "off", *effects.STOPS)
        changes = {"effect": "static"} if li["effect"] in ("onboard", "off") or (alone and not chosen) else {}
        if chosen:
            changes["keys"] = {**li["keys"], **{str(h): color for h in chosen}}
        else:
            changes.update(base=color, keys={})
        self._light(**changes)

    def _key(self, hid: int) -> dict:
        return self.draft["keys"].get(str(hid), self.draft["default"])

    def _analog(self, **changes) -> None:
        if self._loading:
            return
        if self.board.selected:
            for h in self.board.selected:
                self.draft["keys"][str(h)] = {**self._key(h), **changes}
        else:
            for k in (self.draft["default"], *self.draft["keys"].values()):
                k.update(changes)
        self._draft_changed()

    def _pick_actuation(self, tenths: int) -> None:
        """Repère glissé sur la règle : règle la sélection, sinon la touche montrée, sinon tout."""
        if self.board.selected or self._shown is None:
            self._analog(act=tenths)
        else:
            self.draft["keys"][str(self._shown)] = {**self._key(self._shown), "act": tenths}
            self._draft_changed()

    def _draft_changed(self) -> None:
        if self.instant.isChecked():
            self._commit.start()
        self._sync()

    def _set_instant(self, on: bool) -> None:
        if not self._loading:
            self.store.set_state(instant=on)
            self._stamp = self.store.stamp()
            if self.draft != self.profile["analog"]:
                self._draft_changed()
            self._sync()

    def _clash(self) -> bool:
        pairs = self.draft["pairs"]
        return len({h for a, b, _ in pairs for h in (a, b)}) != 2 * len(pairs)

    def _preset(self, base: dict, wasd: dict | None) -> None:
        self._draft(default=dict(base), keys={str(h): dict(wasd) for h in WASD} if wasd else {})

    def _draft(self, **changes) -> None:
        if not self._loading:
            self.draft.update(changes)
            self._draft_changed()

    def _apply_analog(self) -> None:
        self._commit.stop()
        if self._clash() or (self.draft == self.profile["analog"] and self.draft["managed"]):
            return
        self._undo = [*self._undo[-49:], copy.deepcopy(self.profile["analog"])]
        self.draft["managed"] = True
        self.profile["analog"] = copy.deepcopy(self.draft)
        self._write()
        self._sync()

    def _revert_analog(self) -> None:
        """Abandonne ce qui n'est pas appliqué, sinon revient au réglage précédent."""
        self._commit.stop()
        if self.draft == self.profile["analog"] and self._undo:
            self.profile["analog"] = self._undo.pop()
            self._write()
        self.draft = copy.deepcopy(self.profile["analog"])
        self._sync()

    def _unmanage(self) -> None:
        self._commit.stop()
        self.profile["analog"]["managed"] = self.draft["managed"] = False
        self._write()
        self._sync()

    def _add_pair(self) -> None:
        used = {h for a, b, _ in self.draft["pairs"] for h in (a, b)}
        free = [h for h in (0x04, 0x07, 0x1A, 0x16, *ANALOG_KEYS) if h not in used]
        self._draft(pairs=[*self.draft["pairs"], [free[0], free[1], 0]])

    def _set_pair(self, i: int, j: int, value: int) -> None:
        pairs = copy.deepcopy(self.draft["pairs"])
        pairs[i][j] = value
        self._draft(pairs=pairs)

    # --- touches et macros ----------------------------------------------------------------------------
    def _remap(self, clear: bool = False, **changes) -> None:
        if self._loading or not self.board.selected:
            return
        remap = self.profile["remap"]
        remap["managed"] = True
        for h in map(str, self.board.selected):
            entry = {"tap": None, "fn": None, "deep": None, "deep_at": 32, **remap["keys"].get(h, {}), **changes}
            if int(h) not in ANALOG_KEYS:
                entry["deep"] = None
            if clear or not (entry["tap"] or entry["fn"] or entry["deep"]):
                remap["keys"].pop(h, None)
            else:
                remap["keys"][h] = entry
        self._touch()

    def _remap_reset(self) -> None:
        self.profile["remap"] = {"managed": True, "no_super": False, "keys": {}}
        self._touch()

    def _set_no_super(self, on: bool) -> None:
        if not self._loading:
            self.profile["remap"].update(managed=True, no_super=on)
            self._touch()

    def _fill_macros(self, choose: str = "") -> None:
        loading, self._loading = self._loading, True
        self.macro_list.clear()
        self.macro_list.addItems(list(self.profile["macros"]))
        names = list(self.profile["macros"])
        if names:
            self.macro_list.setCurrentRow(names.index(choose) if choose in names else 0)
        self._loading = loading

    def _current_macro(self) -> str:
        item = self.macro_list.currentItem()
        return item.text() if item else ""

    def _new_macro(self) -> None:
        name, ok = QInputDialog.getText(self, "Nouvelle macro", "Nom :")
        if ok:
            self._create_macro(name.strip())

    def _create_macro(self, name: str) -> None:
        if not 0 < len(name) <= 30 or name in self.profile["macros"]:
            QMessageBox.warning(self, "apexctl", "Choisis un nom nouveau, de 30 caractères au plus.")
            return
        self.profile["macros"][name] = {"kind": "keys", "steps": [], "command": "", "repeat": "once"}
        self._macros_changed(name)

    def _remove_macro(self) -> None:
        name = self._current_macro()
        if name:
            del self.profile["macros"][name]
            self.profile["remap"]["keys"] = clean(self.profile)["remap"]["keys"]  # retire les touches qui l'utilisaient
            self._macros_changed()

    def _macros_changed(self, choose: str = "") -> None:
        self._fill_macros(choose)
        self._loading = True
        self._fill_actions()
        self._loading = False
        self._touch()

    def _macro(self, **changes) -> None:
        name = self._current_macro()
        if name and not self._loading:
            self.profile["macros"][name].update(changes)
            self._touch()

    def _flatten(self) -> None:
        name = self._current_macro()
        if name:
            self._macro(steps=[[c, d, 20 if i else 0] for i, (c, d, _) in enumerate(self.profile["macros"][name]["steps"])])

    def _step_text(self, steps) -> str:
        parts = []
        for code, down, delay in steps:
            hid = CODE_TO_HID.get(code)
            name = KEY_NAMES.get(hid, self.board.labels.get(hid, "")) or f"touche {code}"
            parts.append((f"{delay} ms  " if delay else "") + name + (" ↓" if down else " ↑"))
        return "   ".join(parts)

    @staticmethod
    def _macro_access() -> bool:
        nodes = event_nodes()
        return os.access("/dev/uinput", os.W_OK) and (not nodes or any(os.access(n, os.R_OK) for n in nodes))

    def _open_access(self) -> None:
        text = ("apexctl va demander ton mot de passe pour ajouter une règle udev.\n\nTout programme lancé dans ta session "
                "pourra alors lire la frappe de ce clavier et simuler des touches. C'est nécessaire pour les macros.\n\n"
                "Continuer ?")
        if QMessageBox.question(self, "Accès des macros", text) != QMessageBox.Yes:
            return
        try:
            r = subprocess.run(["pkexec", ACCESS_TOOL, "enable"], capture_output=True, text=True, timeout=120)
            problem = r.stderr.strip() if r.returncode else ""
        except (OSError, subprocess.TimeoutExpired) as e:
            problem = str(e)
        if problem:
            QMessageBox.warning(self, "apexctl", f"Accès non ouvert.\n{problem}\n\nEn terminal : sudo {ACCESS_TOOL} enable")
        self._sync()

    # --- écran, jeux ---------------------------------------------------------------------------------
    def _oled_choice(self, mode: str) -> None:
        if mode == "image" and not self.profile["oled"]["image"]:
            self._choose_image()
        else:
            self._oled(mode=mode)
        if mode == "text":
            self.oled_text.setFocus()
            self.oled_text.selectAll()

    def _choose_image(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Image pour l'écran", "",
                                              "Images (*.png *.jpg *.jpeg *.gif *.bmp *.webp)")
        if path:
            try:
                oled.load_image(path)
            except (OSError, ValueError, SyntaxError):
                QMessageBox.warning(self, "apexctl", "Ce fichier n'est pas une image lisible.")
            else:
                self._oled(mode="image", image=path)
        self._sync()

    def _save_rules(self) -> None:
        if not self._loading:
            rules = [[edit.text().strip(), combo.currentData()] for edit, combo in self._rule_rows]
            self.store.set_state(rules=[r for r in rules if r[0]])
            self._stamp = self.store.stamp()

    def _add_rule(self) -> None:
        self._rule_row("", self.name)
        self._rule_rows[-1][0].setFocus()

    def _remove_rule(self, line: QWidget, pair) -> None:
        self._rule_rows.remove(pair)
        line.hide()
        line.deleteLater()
        self._save_rules()

    def _rule_row(self, program: str, profile: str) -> None:
        line = QWidget()
        edit, combo = QLineEdit(program), Combo([(n, n) for n in self.store.names()], lambda _: self._save_rules())
        edit.setPlaceholderText("nom du programme")
        combo.choose(profile)
        edit.editingFinished.connect(self._save_rules)
        pair = (edit, combo)
        line.setLayout(row(edit, combo, button("Retirer", lambda: self._remove_rule(line, pair))))
        line.layout().setContentsMargins(0, 0, 0, 0)
        line.layout().setStretch(0, 2)
        line.layout().setStretch(1, 1)
        self._rule_rows.append(pair)
        self.rules_box.addWidget(line)

    def _sync_rules(self) -> None:
        self._empty(self.rules_box)
        self._rule_rows: list = []
        for program, profile in self.store.state()["rules"]:
            self._rule_row(program, profile)

    @staticmethod
    def _empty(box) -> None:
        while box.count():
            old = box.takeAt(0).widget()
            old.hide()
            old.deleteLater()

    def _set_gamesense(self, on: bool) -> None:
        if not self._loading:
            self.store.set_state(gamesense=on)
            self._stamp = self.store.stamp()

    def _link_games(self) -> None:
        done = 0
        for prefix in steam_prefixes():
            try:
                link(prefix)
                done += 1
            except OSError:
                continue
        self.gamesense.setChecked(True)
        self.gamesense_text.setText(f"Déclaré à {done} jeu(x). Relance-les pour qu'ils trouvent apexctl." if done else
                                    "Aucun jeu Proton trouvé dans Steam.")

    # --- configurations internes ------------------------------------------------------------------------
    def _ask(self, op: str, **args) -> None:
        self._flush()
        if self._request is None:
            self._request, self._request_end = Request(op, **args), time.monotonic() + 25
            self.slot_hint.setText("Lecture du clavier…" if op == "slots" else "En cours, ne débranche pas le clavier…")
            self._slot_buttons(False)

    def _slot_buttons(self, on: bool) -> None:
        for _, use, save in self.slot_rows:
            use.setEnabled(on)
            save.setEnabled(on and self._flash)
        self.restore.setEnabled(on and self._flash and self.backups.count() > 0)

    def _save_slot(self, slot: int) -> None:
        old = self.slot_rows[slot][0].text()
        if QMessageBox.question(self, "apexctl", f"Remplacer la configuration {slot + 1} (« {old} ») par le profil "
                                f"« {self.name} » dans la mémoire du clavier ?\n\nL'ancienne est d'abord sauvegardée "
                                "sur le PC. Ne débranche pas le clavier.") == QMessageBox.Yes:
            self._ask("save", slot=slot, profile=self.name)

    def _restore_slot(self) -> None:
        slot, file = self.backup_slot.currentData(), self.backups.currentData()
        if file and QMessageBox.question(self, "apexctl", f"Écrire cette sauvegarde dans la configuration {slot + 1} ?") \
                == QMessageBox.Yes:
            self._ask("restore", slot=slot, file=file)

    def _check_answer(self) -> None:
        if self._request is None:
            return
        a = self._request.answer()
        if a is None:
            if time.monotonic() < self._request_end:
                return
            a = {"error": "Le moteur n'a pas répondu."}
        self._request = None
        if "names" in a:
            for (name, *_), text in zip(self.slot_rows, a["names"], strict=True):
                name.setText(text or "illisible")
            self.backups.clear()
            for b in a["backups"]:
                day, clock, config = b.removesuffix(".bin").split("_", 2)
                self.backups.addItem(f"{day} {clock.replace('-', ':')}, {config.replace('config', 'config ')}", b)
        self.slot_hint.setText(a.get("error") or a.get("done") or "")
        self._slot_buttons(True)
        if a.get("done"):
            message = a["done"]
            self._ask("slots")
            self.slot_hint.setText(message)

    def _resume(self) -> None:
        self.store.set_state(paused=False)
        self._stamp = self.store.stamp()
        self._poll()

    # --- profils, disposition, service --------------------------------------------------------------
    def _leave_draft(self) -> bool:
        if self._commit.isActive():
            self._apply_analog()
        if self.draft == self.profile["analog"]:
            return True
        return QMessageBox.question(self, "apexctl", "Des réglages d'actuation ne sont pas appliqués. Les abandonner ?") \
            == QMessageBox.Yes

    def _switch(self, name: str) -> None:
        if name != self.name and self._leave_draft():
            self._flush()
            self.store.set_state(profile=name)
            self._load()
        self.profiles.choose(self.name)

    def _add_profile(self, name: str, profile: dict) -> None:
        if not self.store.valid_name(name) or name in self.store.names():
            QMessageBox.warning(self, "apexctl", "Ce nom est déjà pris ou contient un caractère interdit (/ ou \\).")
            return
        self._flush()
        self.store.save(profile, name)
        self.store.set_state(profile=name)
        self._load()

    def _new_profile(self) -> None:
        name, ok = QInputDialog.getText(self, "Dupliquer le profil", "Nom du nouveau profil :")
        if ok:
            self._add_profile(name.strip(), {**self.profile, "analog": self.draft})

    def _export(self) -> None:
        self._flush()
        path, _ = QFileDialog.getSaveFileName(self, "Exporter le profil", f"{self.name}.json", "Profil apexctl (*.json)")
        if path:
            try:
                Path(path).write_text(json.dumps(self.profile, ensure_ascii=False, indent=1), encoding="utf-8")
            except OSError as e:
                QMessageBox.warning(self, "apexctl", f"Export impossible : {e.strerror}")

    def _import(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Importer un profil", "", "Profil apexctl (*.json)")
        if path:
            self._import_file(path)

    def _import_file(self, path: str) -> None:
        try:
            raw = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raw = None
        if not isinstance(raw, dict) or not {"lighting", "analog"} <= set(raw):
            QMessageBox.warning(self, "apexctl", "Ce fichier n'est pas un profil apexctl.")
            return
        commands = [m["command"] for m in clean(raw)["macros"].values() if m["kind"] == "command" and m["command"]]
        if commands and QMessageBox.question(self, "apexctl", "Ce profil peut lancer ces programmes :\n\n"
                                             + "\n".join(commands) + "\n\nL'importer quand même ?") != QMessageBox.Yes:
            return
        stem, n = Path(path).stem[:34] or "Import", 2
        name = stem
        while name in self.store.names():
            name, n = f"{stem} {n}", n + 1
        self._add_profile(name, raw)

    def _delete_profile(self) -> None:
        if QMessageBox.question(self, "apexctl", f"Supprimer le profil « {self.name} » ?") != QMessageBox.Yes:
            return
        self._save.stop()
        old, state = self.name, self.store.state()
        self.store.set_state(profile=next(n for n in self.store.names() if n != old),
                             rules=[r for r in state["rules"] if r[1] != old])
        self.store.delete(old)
        self._load()

    def _set_layout(self, name: str) -> None:
        self._flush()
        self.store.set_state(layout=name)
        self._load()

    @staticmethod
    def _systemctl(*args: str) -> subprocess.CompletedProcess | None:
        try:
            return subprocess.run(["systemctl", "--user", *args], capture_output=True, text=True, timeout=15)
        except (OSError, subprocess.TimeoutExpired):
            return None

    def _refresh_service(self) -> None:
        r = None if self.demo else self._systemctl("is-enabled", SERVICE)
        answer = r.stdout.strip() if r else ""
        for w in (self.service, self.home_service):
            w.setEnabled(answer in ("enabled", "disabled", "masked"))
            w.setChecked(answer == "enabled")

    def _toggle_service(self, on: bool) -> None:
        self._flush()
        self._stop_engine()
        # Le paquet active le service pour tous : « mask » est la façon de le refuser pour soi.
        if on:
            self._systemctl("unmask", SERVICE)
        r = self._systemctl("enable" if on else "mask", "--now", SERVICE)
        if r is None or r.returncode:
            QMessageBox.warning(self, "apexctl", "systemd a refusé :\n" + (r.stderr.strip() if r else "pas de réponse"))
        self._start_engine()
        self._refresh_service()

    def _start_engine(self) -> None:
        more = {"open_keyboard": self._open_keyboard} if self._open_keyboard else {}
        self._engine = Engine(Store(self.store.root), role="gui", **more)
        self._thread = threading.Thread(target=self._engine.run, daemon=True)
        self._thread.start()

    def _stop_engine(self) -> None:
        if self._engine:
            self._engine.stop()
            self._thread.join(5)
            self._engine = None

    # --- affichage ----------------------------------------------------------------------------------
    def _page(self, i: int) -> None:
        self.recorder.finish()
        self.nav.button(i).setChecked(True)
        home = i == HOME
        self.title.setText("Apex Pro TKL" if home else PAGES[i][1])
        self.title.setObjectName("hero" if home else "page")
        self.title.style().unpolish(self.title)
        self.title.style().polish(self.title)
        self.lead.setVisible(home)
        self.hero.setVisible(home)
        self._aim(i)
        self.pages.setCurrentIndex(i)
        selectable = {LIGHT: LIGHT_KEYS, ACTUATION: ANALOG_KEYS, KEYS: set(MAPPING_KEYS) - {0xF0}}
        self.board.selectable = set(selectable.get(i, ()))
        self.board.select(self.board.selected)
        self.board.setVisible(i in selectable)
        self.preview.setVisible(i == SCREEN)
        self.gauge.setVisible(i == ACTUATION)
        self.stage.setVisible(i in (*selectable, SCREEN))
        self.selectors.setVisible(i in selectable)
        for n in (3, 4):
            self.quick[n].setVisible(i != ACTUATION)
        whole = i in (MACROS, APPS, GAMES, DEVICE)
        self.layout_main.setStretchFactor(self.pages, int(whole))
        self.pages.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Expanding if whole else QSizePolicy.Maximum)
        if i == DEVICE and not self._slots_asked:
            self._slots_asked = True
            self._ask("slots")
        self._ask_live()
        self._sync()

    def _selection_changed(self) -> None:
        n, page = len(self.board.selected), self.pages.currentIndex()
        self.selection.setText("Sélectionne une ou plusieurs touches à réaffecter." if page == KEYS and not n else
                               "Aucune sélection : le réglage vaut pour toutes les touches." if not n else
                               f"{n} touche{'s' * (n > 1)} sélectionnée{'s' * (n > 1)}")
        self._sync()

    def _sync(self) -> None:
        """Met tous les contrôles en accord avec les données."""
        if self._loading:
            return
        self._loading = True
        first = min(self.board.selected, default=None)
        self._sync_home()
        self._sync_light(first)
        self._sync_analog(first)
        self._sync_keys(first)
        self._sync_macros()
        self._sync_oled()
        self._sync_apps()
        self._loading = False
        self._repaint()

    def _sync_home(self) -> None:
        li, an = self.profile["lighting"], self.profile["analog"]
        self.home_effect.setText(dict(EFFECT_NAMES)[li["effect"]])
        self.home_bright.setValue(li["brightness"])
        self.home_bright.setEnabled(li["effect"] != "onboard")
        base = an["default"]
        apart = sum(k != base for k in an["keys"].values())
        self.home_act.setText(f"{mm(base['act'])} mm" if an["managed"] else "D'origine")
        self.home_act_text.setText("Le clavier garde ses propres réglages." if not an["managed"] else
                                   ("Rapid Tap actif. " if an["rapid_tap"] else "")
                                   + (f"{apart} touche{'s' * (apart > 1)} réglée{'s' * (apart > 1)} à part." if apart else
                                      "Même réglage pour toutes les touches."))
        self.home_screen_text.setText(OLED_NAMES[self.profile["oled"]["mode"]])

    def _sync_light(self, first: int | None) -> None:
        li = self.profile["lighting"]
        effect, lit = li["effect"], li["effect"] != "onboard"
        self.effect.choose(effect)
        what = self._editing()
        color = li["keys"].get(str(first), li["base"])
        self.colors.show_stops(li["stops"] if what == "stops" else [[0, color]], what != "stops")
        self.color_title.setText({"keys": "Couleur de la sélection", "stops": "Couleurs du dégradé"}.get(what, "Couleur"))
        self.colors.setEnabled(what != "base" or effect not in ("wave", "spectrum", "image", "off", "onboard"))
        if not self.hex.hasFocus():
            self.hex.setText(self.colors.color)
        self.hex.setEnabled(self.colors.isEnabled())
        self.color_remove.setVisible(what == "stops")
        self.color_remove.setEnabled(len(li["stops"]) > 1)
        self.direction.choose(li["direction"])
        self.size_.setValue(li["size"])
        self.bright.setEnabled(lit and effect != "off")
        moving = ("gradient", "shift", "reflect", "wave")
        for w, on in ((self.speed, effect in ("breathing", "shift", "reflect", "wave", "spectrum", "ripple")),
                      (self.size_, effect in moving), (self.direction, effect in moving)):
            w.setEnabled(on)
        self.speed_label.setEnabled(self.speed.isEnabled())
        self.screen_off.choose(li["screen_off"])
        self.screen_off.setEnabled(lit)
        self.light_hint.setText(EFFECT_HINTS.get(effect) or (
            "Clique dans la bande pour ajouter une couleur, glisse un repère pour le déplacer." if what == "stops" else
            "Sélectionne des touches pour leur donner une couleur à part."))
        self.react.choose(li["reactive"]["effect"])
        self.react_color.show_color(li["reactive"]["color"])
        self.react_color.setEnabled(li["reactive"]["effect"] != "none")
        self.caps.setChecked(bool(li["caps"]))
        self.caps_color.show_color(li["caps"])
        for w in (self.caps, self.react):
            w.setEnabled(lit or w is self.react)
        self.caps_color.setEnabled(bool(li["caps"]) and lit)
        self.idle_after.choose(li["idle"]["after"])
        self.idle_effect.choose(li["idle"]["effect"])
        self.idle_color.show_color(li["idle"]["color"])
        on = li["idle"]["after"] > 0
        self.idle_effect.setEnabled(on)
        self.idle_color.setEnabled(on and li["idle"]["effect"] in ("static", "breathing"))

    def _sync_analog(self, first: int | None) -> None:
        d = self.draft
        k = self._key(first) if first is not None else d["default"]
        self.act.setValue(k["act"])
        self.act_value.setText(f"{mm(k['act'])} mm")
        self.mode[k["mode"]].setChecked(True)
        self.sens.setValue(k["sens"])
        self.sens_value.setText(f"{mm(k['sens'])} mm")
        for w in (self.sens, self.sens_label, self.sens_value):
            w.setEnabled(k["mode"] == MODE_RAPID_TRIGGER)
        self.tap.setChecked(d["rapid_tap"])
        self._sync_pairs()
        clash, instant = self._clash(), self.instant.isChecked()
        dirty = d != self.profile["analog"]
        self.apply.setVisible(not instant)
        self.apply.setEnabled((dirty or not d["managed"]) and not clash)
        self.revert.setEnabled(dirty or bool(self._undo))
        self.unmanage.setEnabled(self.profile["analog"]["managed"])
        self.analog_hint.setText(
            "Une touche ne peut servir que dans une seule paire." if clash else
            "Envoi au clavier…" if dirty and instant else
            "Modifications non appliquées." if dirty else
            "Appliqué, et renvoyé au clavier à chaque branchement." if d["managed"] else
            "Rien n'a encore été changé : le clavier garde ses propres réglages.")

    def _sync_pairs(self) -> None:
        """Reconstruit les lignes seulement si leur nombre ou la disposition change."""
        pairs, names = self.draft["pairs"], self.board.labels
        shape = (len(pairs), id(names))
        if getattr(self, "_pair_shape", None) != shape:
            self._pair_shape, self._pair_rows = shape, []
            self._empty(self.pairs_box)
            present = {k.hid for k in self.board.keys}
            keys = [(h, KEY_NAMES.get(h, names.get(h, ""))) for h in ANALOG_KEYS if h in present]
            for i in range(len(pairs)):
                combos = [Combo(keys, lambda v, i=i, j=j: self._set_pair(i, j, v)) for j in range(2)]
                combos.append(Combo(enumerate(("Dernière gagne", "1re prioritaire", "2e prioritaire", "Neutre")),
                                    lambda v, i=i: self._set_pair(i, 2, v)))
                for c in combos[:2]:
                    c.setMinimumContentsLength(3)
                line = QWidget()
                remove = button("✕", lambda i=i: self._draft(
                    pairs=[p for n, p in enumerate(self.draft["pairs"]) if n != i]), "quiet", tip="Retirer cette paire")
                line.setLayout(row(*combos, remove, spacing=6))
                line.layout().setContentsMargins(0, 0, 0, 0)
                for n, s in enumerate((1, 1, 2)):
                    line.layout().setStretch(n, s)
                self.pairs_box.addWidget(line)
                self._pair_rows.append(combos)
        for combos, pair in zip(self._pair_rows, pairs, strict=True):
            for c, v in zip(combos, pair, strict=True):
                c.choose(v)
                c.setEnabled(self.draft["rapid_tap"])
        self.add_pair.setEnabled(self.draft["rapid_tap"] and len(pairs) < MAX_PAIRS)

    def _sync_keys(self, first: int | None) -> None:
        remap, chosen = self.profile["remap"], self.board.selected
        e = remap["keys"].get(str(first), {})
        self.tap_action.choose(e.get("tap"))
        self.fn_action.choose(e.get("fn"))
        self.deep_action.choose(e.get("deep"))
        at = e.get("deep_at", 32)
        self.deep_at.setValue(at)
        self.deep_value.setText(f"{mm(at)} mm")
        self.tap_action.setEnabled(bool(chosen))
        self.fn_action.setEnabled(bool(chosen))
        self.deep_action.setEnabled(bool(chosen & set(ANALOG_KEYS)))
        for w in (self.deep_at, self.deep_value):
            w.setEnabled(bool(e.get("deep")))
        self.no_super.setChecked(remap["no_super"])
        self.reset_key.setEnabled(any(str(h) in remap["keys"] for h in chosen))
        self.reset_all.setEnabled(bool(remap["keys"]) or remap["no_super"])
        early = first is not None and e.get("deep") and at <= self._key(first)["act"]
        self.keys_hint.setText("L'appui profond doit être réglé plus bas que l'actuation de la touche." if early else
                               "Appui profond : une deuxième action quand la touche va plus loin.")

    def _sync_macros(self) -> None:
        name = self._current_macro()
        m = self.profile["macros"].get(name)
        used = {a[1] for e in self.profile["remap"]["keys"].values() for f in ("tap", "fn", "deep")
                if (a := e.get(f)) and a[0] == MACRO}
        self.macro_title.setText(name or "Aucune macro")
        self.macro_remove.setEnabled(bool(m))
        keys = bool(m) and m["kind"] == "keys"
        for w in (self.macro_kind, self.macro_kind_label):
            w.setVisible(bool(m))
        for w in (self.macro_repeat, self.macro_repeat_label, self.recorder, self.macro_flat, self.macro_steps_area):
            w.setVisible(keys)
        for w in (self.macro_command, self.macro_command_label):
            w.setVisible(bool(m) and not keys)
        if m:
            self.macro_kind.choose(m["kind"])
            self.macro_repeat.choose(m["repeat"])
            if self.macro_command.text() != m["command"]:
                self.macro_command.setText(m["command"])
            self.macro_steps.setText(self._step_text(m["steps"]) or "Clique sur « Enregistrer des touches », tape ta "
                                     "séquence, puis termine à la souris.")
            self.macro_flat.setEnabled(bool(m["steps"]))
        self.macro_hint.setText(
            "Crée une macro, puis donne-la à une touche dans la page Touches." if not m else
            "Déjà donnée à une touche." if name in used else
            f"Pour l'utiliser, choisis-la dans la page Touches ({MAX_MACROS} macros utilisables à la fois).")
        self.access.setVisible(not self.demo and not self._macro_access())
        self.access_text.setText("Pour marcher, les macros doivent lire la frappe de ce clavier et simuler des touches. Cet "
                                 "accès est fermé par défaut, car il profite à tous les programmes de ta session.")

    def _sync_oled(self) -> None:
        o = self.profile["oled"]
        mode = o["mode"]
        self.oled_mode[mode].setChecked(True)
        self.oled_text.setVisible(mode == "text" or (mode == "rotate" and "text" in o["pages"]))
        self.oled_file_row.setVisible(mode == "image")
        self.oled_rotate.setVisible(mode == "rotate")
        self.oled_path.setText(Path(o["image"]).name)
        for p, w in self.oled_pages.items():
            w.setChecked(p in o["pages"])
        self.oled_seconds.choose(o["seconds"])
        self.invert.setChecked(o["invert"])
        self.invert.setEnabled(mode != "off")
        self.oled_hint.setText({
            "off": "Le clavier garde son affichage habituel.",
            "monitor": "Charge et température du processeur et de la carte graphique, mémoire utilisée.",
            "media": "Morceau en cours dans Spotify, Firefox, VLC… (paquet playerctl).",
            "text": "Le texte s'affiche sur le clavier pendant que tu l'écris.",
            "rotate": "Les pages cochées défilent l'une après l'autre.",
        }.get(mode, "Une image fixe affichée pendant des mois peut marquer un écran OLED."))

    def _repaint(self) -> None:
        b, page, li = self.board, self.pages.currentIndex(), self.profile["lighting"]
        b.captions, b.marks = {}, {}
        depth = self.live.read() if page in (ACTUATION, LIGHT) else {}
        b.depth = depth if page == ACTUATION else {}
        if page == KEYS:
            b.colors = {}
            for h, e in self.profile["remap"]["keys"].items():
                b.colors[int(h)] = QColor(ACCENT).getRgb()[:3]
                b.captions[int(h)] = "/".join(self._action_name(a) for f in ("tap", "fn", "deep") if (a := e.get(f)))
            if self.profile["remap"]["no_super"]:
                b.captions |= {0xE3: "Rien", 0xE7: "Rien"}
        elif page == ACTUATION:
            low, high = (91, 140, 255), (38, 46, 66)
            b.colors = {}
            for h in ANALOG_KEYS:
                k = self._key(h)
                f = min(1.0, ((k["act"] - 1) / 30) ** 0.6)
                b.colors[h] = tuple(round(x + (y - x) * f) for x, y in zip(low, high, strict=True))
                b.marks[h] = k["act"]
                b.captions[h] = mm(k["act"]) + {MODE_RAPID_TRIGGER: " R", MODE_PROTECTION: " P"}.get(k["mode"], "")
        elif li["effect"] == "onboard":
            b.colors = {}
        else:
            glow = {h: d / 40 for h, d in depth.items()}
            b.colors = effects.frame(li, self.pos, time.monotonic(), glow, bands=self._fake_bands(li))
            if li["caps"] and page == LIGHT and self.caps.underMouse():
                b.colors[0x39] = rgb(li["caps"])
        b.screen = self.preview.image = self.home_screen.image = self._screen()
        self._show_gauge()
        {SCREEN: self.preview, HOME: self.home_screen}.get(page, b).update()

    def _fake_bands(self, li: dict):
        """Le son est lu par le moteur ; s'il tourne ici on montre le vrai niveau, sinon un exemple."""
        if li["effect"] != "audio":
            return None
        if self._engine and any(self._engine.audio.bands):
            return self._engine.audio.bands
        return [0.75, 0.9, 0.8, 0.6, 0.7, 0.5, 0.55, 0.4, 0.5, 0.35, 0.45, 0.3, 0.35, 0.25, 0.3, 0.2, 0.2, 0.1]

    def _show_gauge(self) -> None:
        b = self.board
        hid = max(b.depth, key=b.depth.get, default=None)
        if hid is None or b.depth[hid] < 1:
            hid = None
        self._shown = hid
        message = "" if b.depth else ("Pression en attente" if self._sensors_ok else "Pression indisponible")
        name = KEY_NAMES.get(hid, b.labels.get(hid, "")) if hid is not None else ""
        self.gauge.show_key(name, b.depth[hid] if hid is not None else 0.0,
                            self._key(hid)["act"] if hid is not None else self.draft["default"]["act"], message)

    def _ask_live(self) -> None:
        """La pression n'est transmise que pendant qu'elle est affichée, fenêtre au premier plan."""
        page = self.pages.currentIndex()
        wanted = page == ACTUATION or (page == LIGHT and self.profile["lighting"]["effect"] == "pressure")
        if wanted and self.isVisible() and self.isActiveWindow():
            self.live.request()
        else:
            self.live.cancel()

    def _screen(self) -> QImage | None:
        o = self.profile["oled"]
        mode = o["mode"]
        if mode == "rotate":
            mode = o["pages"][int(time.monotonic() / o["seconds"]) % len(o["pages"])]
        self.sampler.want(mode)
        if mode == "off":
            return None
        now = time.localtime()
        key = (mode, o["text"], o["image"], o["invert"], self.sampler.version, now.tm_min)
        if key != self._oled_key:
            self._oled_key = key
            try:
                frames = {"monitor": lambda: [(oled.monitor(self.sampler.stats), 1)],
                          "media": lambda: [(oled.media(self.sampler.track), 1)],
                          "clock": lambda: [(oled.clock(now), 1)], "text": lambda: [(oled.text(o["text"]), 1)],
                          "image": lambda: oled.load_image(o["image"])}[mode]()
            except (OSError, ValueError, SyntaxError):
                frames = [(oled.text("Image illisible"), 1)]
            self._oled_frames = [(self._image(im, o["invert"]), d) for im, d in frames]
        at = (time.monotonic() - self._start) % sum(d for _, d in self._oled_frames)
        for im, d in self._oled_frames:
            if at < d:
                return im
            at -= d
        return self._oled_frames[-1][0]

    @staticmethod
    def _image(im, invert: bool) -> QImage:
        q = QImage(im.convert("L").tobytes(), 128, 40, 128, QImage.Format_Grayscale8).copy()
        if invert:
            q.invertPixels()
        return q

    def _animate(self) -> None:
        page, li = self.pages.currentIndex(), self.profile["lighting"]
        if not self.isVisible():
            return
        self._tick = not self._tick
        if page == ACTUATION:
            if self.live.read() != self.board.depth:
                self._repaint()
        elif self._tick:
            return
        elif (page == LIGHT and li["effect"] in effects.ANIMATED) \
                or (page in (HOME, LIGHT, SCREEN) and self.profile["oled"]["mode"] not in ("off", "text")):
            self._repaint()

    def _poll(self) -> None:
        st = read_status()
        self._ask_live()
        self._check_answer()
        self._sensors_ok = st.get("sensors", True)
        if st.get("flash", True) != self._flash:
            self._flash = st.get("flash", True)
            self._slot_buttons(self._request is None)
            self.slot_note.setVisible(not self._flash)
        self._show_gauge()
        connected, fw, paused = bool(st.get("connected")), st.get("firmware"), self.store.state()["paused"]
        self.dot.setStyleSheet(f"color: {OK if connected else BAD if st.get('error') else WARN};")
        self.state.setText("Connecté" if connected else "Non connecté")
        other = st.get("profile")
        self.detail.setText(
            (st.get("error") or "Recherche du clavier…") if not connected else
            ("Clavier simulé" if self.demo else f"Firmware {fw or 'inconnu'}")
            + (f"\nProfil {other} actif (jeu)" if other and other != self.name and not paused else ""))
        new = connected and fw and not st.get("tested", True)
        alert = ("Configuration interne active. Au premier réglage, apexctl reprend la main." if paused else
                 st.get("warning") or (f"Firmware {fw} : version pas encore essayée avec apexctl, vérifie avec "
                                       "`apexctl test`." if new else ""))
        self.alert_text.setText(alert or "")
        self.alert.setVisible(bool(alert))
        self.alert_button.setVisible(paused)
        self.lead.setText("Clavier simulé" if self.demo else f"{st.get('model')}, connecté, firmware {fw or 'inconnu'}" if connected else
                          st.get("error") or "Recherche du clavier…")
        self.home_run.setText("Le service tourne en arrière-plan." if st.get("role") == "service" else
                              "Réglages actifs tant que cette fenêtre est ouverte.")
        self.about.setText(f"Moteur : {'service' if st.get('role') == 'service' else 'cette fenêtre'}. "
                           + ("" if st.get("role") == "service" else "Sans le service, les effets animés et les macros "
                              "s'arrêtent quand tu fermes la fenêtre."))
        if not self._save.isActive() and self.store.stamp() != self._stamp and self.draft == self.profile["analog"]:
            self._load()

    def closeEvent(self, e) -> None:
        if not self._leave_draft():
            e.ignore()
            return
        self.recorder.finish()
        self._flush()
        self.live.cancel()
        self.sampler.stop()
        if self.scene:
            self.scene.shutdown()
        self._stop_engine()
        e.accept()


def main(demo: bool = False) -> int:
    QSurfaceFormat.setDefaultFormat(scene.surface_format())
    app = QApplication(sys.argv[:1])
    app.setApplicationName("apexctl")
    app.setDesktopFileName("apexctl")
    app.setWindowIcon(QIcon.fromTheme("apexctl"))
    app.setStyle("Fusion")
    app.setStyleSheet(QSS)
    opener, folder = None, None
    if demo:
        from .device import Keyboard
        from .sim import DemoPort
        folder = tempfile.TemporaryDirectory(prefix="apexctl-demo-")
        os.environ["XDG_CONFIG_HOME"] = os.environ["XDG_RUNTIME_DIR"] = folder.name
        store = Store()
        store.save(clean({"lighting": {"effect": "shift"}, "oled": {"mode": "rotate"}}))
        port = DemoPort()
        opener = lambda: Keyboard(port)  # noqa: E731
    w = Window(open_keyboard=opener, demo=demo)
    w.show()
    code = app.exec()
    if folder:
        folder.cleanup()
    return code
