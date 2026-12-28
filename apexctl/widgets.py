"""Style et composants dessinés de la fenêtre."""

from __future__ import annotations

import math
import time

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor, QFont, QIcon, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QRadialGradient,
)
from PySide6.QtWidgets import (
    QCheckBox, QColorDialog, QComboBox, QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QSlider, QVBoxLayout,
    QWidget,
)

from .keys import LIGHT_KEYS, layout

BG, CARD, FIELD, LINE = "#07080c", "#12151d", "#1e222d", "#303645"
GLASS, GLASS_FIELD, EDGE = "rgba(13, 15, 22, 200)", "rgba(255, 255, 255, 16)", "rgba(255, 255, 255, 26)"
TEXT, MUTED, FAINT = "#f1f3f8", "#a4acbf", "#687087"
ACCENT, OK, WARN, BAD = "#5b8cff", "#3ecf8e", "#f5b14c", "#ff6b6b"

QSS = f"""
* {{ color: {TEXT}; font-size: 13px; font-family: "Inter", "Noto Sans", sans-serif; }}
QWidget#root, QDialog, QMessageBox, QInputDialog, QColorDialog {{ background: {BG}; }}
QWidget#side {{ background: {GLASS}; border: 1px solid {EDGE}; border-radius: 18px; }}
QToolTip {{ background: {FIELD}; border: 1px solid {LINE}; padding: 5px; }}
QFrame#card {{ background: {GLASS}; border: 1px solid {EDGE}; border-radius: 16px; }}
QFrame#tile {{ background: {GLASS}; border: 1px solid {EDGE}; border-radius: 16px; }}
QFrame#tile:hover {{ background: rgba(28, 32, 45, 215); border-color: rgba(255, 255, 255, 60); }}
QFrame#alert {{ background: rgba(58, 44, 14, 225); border: 1px solid #6d5522; border-radius: 12px; }}
QLabel#page {{ font-size: 25px; font-weight: 600; }}
QLabel#hero {{ font-size: 44px; font-weight: 600; }}
QLabel#lead {{ font-size: 15px; color: {MUTED}; }}
QLabel#h {{ font-size: 14px; font-weight: 600; }}
QLabel#muted {{ color: {MUTED}; }}
QLabel#warn {{ color: {WARN}; }}
QLabel#value {{ font-size: 26px; font-weight: 600; }}
QPushButton, QComboBox, QLineEdit {{ background: {GLASS_FIELD}; border: 1px solid {EDGE}; border-radius: 9px;
  padding: 6px 13px; min-height: 20px; }}
QPushButton:hover, QComboBox:hover {{ background: rgba(255, 255, 255, 28); }}
QPushButton:focus, QComboBox:focus, QLineEdit:focus {{ border-color: {ACCENT}; }}
QPushButton:disabled, QComboBox:disabled, QLineEdit:disabled {{ color: {FAINT}; background: rgba(255, 255, 255, 7); border-color: rgba(255, 255, 255, 14); }}
QPushButton:checked {{ background: {TEXT}; border-color: {TEXT}; color: #0b0d13; font-weight: 600; }}
QPushButton#primary {{ background: {TEXT}; border-color: {TEXT}; color: #0b0d13; font-weight: 600; }}
QPushButton#primary:hover {{ background: #ffffff; }}
QPushButton#primary:disabled {{ background: rgba(255, 255, 255, 12); color: {FAINT}; border-color: rgba(255, 255, 255, 14); }}
QPushButton#nav {{ background: transparent; border: none; border-radius: 10px; padding: 10px 12px; text-align: left;
  color: {MUTED}; font-size: 14px; }}
QPushButton#nav:hover, QPushButton#nav:focus {{ background: rgba(255, 255, 255, 12); color: {TEXT}; }}
QPushButton#nav:checked {{ background: rgba(255, 255, 255, 26); color: {TEXT}; font-weight: 600; }}
QPushButton#quiet {{ background: transparent; border-color: transparent; color: {MUTED}; }}
QPushButton#quiet:hover, QPushButton#quiet:focus {{ color: {TEXT}; border-color: {LINE}; }}
QPushButton::menu-indicator {{ width: 0; }}
QMenu {{ background: {FIELD}; border: 1px solid {LINE}; padding: 5px; }}
QMenu::item {{ padding: 6px 18px; border-radius: 6px; }}
QMenu::item:selected {{ background: {LINE}; }}
QMenu::item:disabled {{ color: {FAINT}; }}
QComboBox {{ padding-right: 26px; }}
QComboBox::drop-down {{ border: none; width: 0; }}
QComboBox QAbstractItemView {{ background: {FIELD}; selection-background-color: {LINE}; border: 1px solid {LINE}; }}
QListWidget {{ background: {GLASS_FIELD}; border: 1px solid {EDGE}; border-radius: 8px; padding: 4px; outline: none; }}
QListWidget::item {{ padding: 7px 8px; border-radius: 6px; }}
QListWidget::item:selected {{ background: rgba(255, 255, 255, 32); color: {TEXT}; }}
QCheckBox {{ spacing: 9px; }}
QCheckBox:disabled {{ color: {FAINT}; }}
QCheckBox::indicator {{ width: 0; height: 0; }}
QSlider::groove:horizontal {{ height: 4px; background: rgba(255, 255, 255, 34); border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {TEXT}; border-radius: 2px; }}
QSlider::handle:horizontal {{ width: 16px; height: 16px; margin: -6px 0; border-radius: 8px; background: {TEXT}; }}
QSlider::handle:horizontal:focus {{ background: #ffffff; border: 2px solid {ACCENT}; width: 14px; height: 14px; }}
QSlider::sub-page:horizontal:disabled {{ background: rgba(255, 255, 255, 40); }}
QSlider::handle:horizontal:disabled {{ background: {FAINT}; }}
QScrollArea, QScrollArea > QWidget, QScrollArea > QWidget > QWidget {{ border: none; background: transparent; }}
QScrollBar:vertical {{ background: transparent; width: 10px; }}
QScrollBar::handle:vertical {{ background: {LINE}; border-radius: 5px; min-height: 30px; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; }}
QScrollBar::handle:horizontal {{ background: {LINE}; border-radius: 5px; min-width: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{ background: none; height: 0; width: 0; }}
"""


def mm(tenths: int) -> str:
    return f"{tenths / 10:.1f}".replace(".", ",")


def label(text: str = "", name: str = "") -> QLabel:
    w = QLabel(text)
    w.setObjectName(name)
    if name in ("muted", "warn"):
        w.setWordWrap(True)
    return w


def button(text: str, slot=None, name: str = "", checkable: bool = False, tip: str = "") -> QPushButton:
    b = QPushButton(text)
    b.setObjectName(name)
    b.setCheckable(checkable)
    b.setToolTip(tip)
    b.setCursor(Qt.PointingHandCursor)
    if slot:
        b.clicked.connect(lambda *_: slot())
    return b


def slider(low: int, high: int, slot) -> QSlider:
    s = QSlider(Qt.Horizontal)
    s.setRange(low, high)
    s.valueChanged.connect(slot)
    s.setMinimumWidth(80)
    return s


def row(*items, spacing: int = 8) -> QHBoxLayout:
    """Ligne de composants ; None ajoute un espace élastique."""
    h = QHBoxLayout()
    h.setSpacing(spacing)
    for w in items:
        if w is None:
            h.addStretch()
        elif isinstance(w, QWidget):
            h.addWidget(w)
        else:
            h.addLayout(w)
    return h


class Card(QFrame):
    def __init__(self, title: str = "", name: str = "card") -> None:
        super().__init__()
        self.setObjectName(name)
        self.box = QVBoxLayout(self)
        self.box.setContentsMargins(18, 16, 18, 16)
        self.box.setSpacing(10)
        if title:
            self.box.addWidget(label(title, "h"))

    def add(self, *items) -> None:
        for w in items:
            self.box.addWidget(w) if isinstance(w, QWidget) else self.box.addLayout(w)


class Stack(QWidget):
    """Pile de pages qui ne prend que la place de la page affichée (QStackedWidget prend la plus grande)."""

    def __init__(self) -> None:
        super().__init__()
        self._box = QVBoxLayout(self)
        self._box.setContentsMargins(0, 0, 0, 0)
        self._current = 0

    def addWidget(self, page: QWidget) -> None:
        page.setVisible(self._box.count() == self._current)
        self._box.addWidget(page)

    def currentIndex(self) -> int:
        return self._current

    def setCurrentIndex(self, i: int) -> None:
        self._box.itemAt(self._current).widget().hide()  # d'abord : deux pages visibles agrandiraient la fenêtre
        self._current = i
        self._box.itemAt(i).widget().show()


class Tile(Card):
    """Carte de l'accueil : un clic hors de ses réglages ouvre la page correspondante."""

    opened = Signal()

    def __init__(self, title: str) -> None:
        super().__init__(name="tile")
        self.setCursor(Qt.PointingHandCursor)
        go = button("Ouvrir", self.opened.emit, "quiet", tip=f"Ouvrir la page {title}")
        self.add(row(label(title, "h"), None, go))

    def mouseReleaseEvent(self, e) -> None:
        if e.button() == Qt.LeftButton and self.rect().contains(e.position().toPoint()):
            self.opened.emit()


class Hero(QWidget):
    """Zone libre de l'accueil : on y attrape le clavier 3D pour le faire tourner."""

    dragged = Signal(float)

    def __init__(self) -> None:
        super().__init__()
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setCursor(Qt.OpenHandCursor)
        self._x: float | None = None

    def mousePressEvent(self, e) -> None:
        self._x = e.position().x()
        self.setCursor(Qt.ClosedHandCursor)

    def mouseMoveEvent(self, e) -> None:
        if self._x is not None:
            self.dragged.emit(e.position().x() - self._x)
            self._x = e.position().x()

    def mouseReleaseEvent(self, _) -> None:
        self._x = None
        self.setCursor(Qt.OpenHandCursor)


class Combo(QComboBox):
    def __init__(self, items=(), slot=None) -> None:
        super().__init__()
        self.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.setMinimumContentsLength(6)
        for value, text in items:
            self.addItem(text, value)
        if slot:
            self.activated.connect(lambda _: slot(self.currentData()))

    def choose(self, value) -> None:
        self.setCurrentIndex(max(0, self.findData(value)))

    def paintEvent(self, e) -> None:
        super().paintEvent(e)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor(MUTED if self.isEnabled() else FAINT), 1.6))
        x, y = self.width() - 16, self.height() / 2 - 2
        p.drawPolyline([QPointF(x - 4, y), QPointF(x, y + 4), QPointF(x + 4, y)])

    def wheelEvent(self, e) -> None:  # évite de changer une valeur en faisant défiler la page
        e.ignore()


class Switch(QCheckBox):
    """Interrupteur."""

    def __init__(self, text: str, slot=None) -> None:
        super().__init__(text)
        self.setCursor(Qt.PointingHandCursor)
        if slot:
            self.toggled.connect(slot)

    def sizeHint(self) -> QSize:
        return QSize(self.fontMetrics().horizontalAdvance(self.text()) + 48, 26)

    minimumSizeHint = sizeHint

    def hitButton(self, pos) -> bool:
        return self.rect().contains(pos)

    def paintEvent(self, _) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        y, on, live = self.height() / 2, self.isChecked(), self.isEnabled()
        p.setPen(QPen(QColor(ACCENT if self.hasFocus() else LINE), 1.4))
        p.setBrush(QColor((ACCENT if live else "#34446e") if on else FIELD))
        p.drawRoundedRect(QRectF(1, y - 10, 36, 20), 10, 10)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(TEXT if live else FAINT))
        p.drawEllipse(QPointF(27 if on else 11, y), 6.5, 6.5)
        p.setPen(QColor(TEXT if live else FAINT))
        p.drawText(self.rect().adjusted(46, 0, 0, 0), Qt.AlignVCenter, self.text())


class Well(QPushButton):
    """Pastille de couleur ; un clic ouvre le sélecteur."""

    picked = Signal(str)

    def __init__(self, tip: str, slot, size: int = 30) -> None:
        super().__init__()
        self.setFixedSize(size, size)
        self.setToolTip(tip)
        self.setAccessibleName(tip)
        self.setCursor(Qt.PointingHandCursor)
        self.color = "#ffffff"
        self.picked.connect(slot)
        self.clicked.connect(self._open)

    def show_color(self, color: str) -> None:
        self.color = color or "#ffffff"
        self.update()

    def _open(self) -> None:
        c = QColorDialog.getColor(QColor(self.color), self, self.toolTip())
        if c.isValid():
            self.picked.emit(c.name())

    def paintEvent(self, _) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(2, 2, -2, -2)
        p.setPen(QPen(QColor(TEXT if self.hasFocus() or self.underMouse() else FAINT), 1.5))
        c = QColor(self.color)
        c.setAlpha(255 if self.isEnabled() else 60)
        p.setBrush(c)
        p.drawRoundedRect(r, 8, 8)


class Swatch(Well):
    """Pastille qui applique directement sa couleur."""

    def __init__(self, color: str, slot) -> None:
        super().__init__(color, slot, 26)
        self.color = color

    def _open(self) -> None:
        self.picked.emit(self.color)


def nav_icon(kind: str) -> QIcon:
    """Icônes au trait de la barre latérale, sur une grille de 20."""
    icon = QIcon()
    for color, state in ((MUTED, QIcon.Off), (TEXT, QIcon.On)):
        pm = QPixmap(40, 40)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        p.scale(2, 2)
        p.setPen(QPen(QColor(color), 1.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))

        def line(*pts, p=p):
            p.drawPolyline([QPointF(x, y) for x, y in pts])
        if kind == "home":
            line((3, 9.5), (10, 3.5), (17, 9.5))
            line((5, 8.5), (5, 16.5), (15, 16.5), (15, 8.5))
        elif kind == "light":
            p.drawEllipse(QPointF(10, 10), 3.4, 3.4)
            for a, b in (((10, 2), (10, 4)), ((10, 16), (10, 18)), ((2, 10), (4, 10)), ((16, 10), (18, 10)),
                         ((4.4, 4.4), (5.8, 5.8)), ((14.2, 14.2), (15.6, 15.6)), ((4.4, 15.6), (5.8, 14.2)),
                         ((14.2, 5.8), (15.6, 4.4))):
                line(a, b)
        elif kind == "act":
            line((3, 17), (17, 17))
            line((10, 3), (10, 12.5))
            line((6.5, 9.2), (10, 12.7), (13.5, 9.2))
        elif kind == "keys":
            p.drawRoundedRect(QRectF(3, 3, 14, 14), 3.5, 3.5)
            line((7.5, 13), (10, 6.8), (12.5, 13))
            line((8.4, 11), (11.6, 11))
        elif kind == "macro":
            line((7, 5), (2.5, 10), (7, 15))
            line((13, 5), (17.5, 10), (13, 15))
        elif kind == "oled":
            p.drawRoundedRect(QRectF(2, 5, 16, 10), 2.5, 2.5)
            line((5.5, 11.5), (8, 8.5), (10.5, 11), (14.5, 8.5))
        elif kind == "apps":
            for x, y in ((3, 3), (11, 3), (3, 11), (11, 11)):
                p.drawRoundedRect(QRectF(x, y, 6, 6), 1.8, 1.8)
        elif kind == "wave":
            for x, h in ((3, 4), (6.5, 9), (10, 14), (13.5, 7), (17, 11)):
                line((x, 10 - h / 2), (x, 10 + h / 2))
        elif kind == "picture":
            p.drawRoundedRect(QRectF(2.5, 3.5, 15, 13), 2.5, 2.5)
            p.drawEllipse(QPointF(7, 8), 1.4, 1.4)
            line((4, 14.5), (8.5, 10.5), (11, 12.8), (14, 9), (17, 12.5))
        elif kind == "music":
            line((7, 15), (7, 4.5), (16, 3), (16, 13))
            p.drawEllipse(QPointF(5, 15), 2, 1.8)
            p.drawEllipse(QPointF(14, 13), 2, 1.8)
        elif kind == "bell":
            line((4, 14), (5.5, 12), (5.5, 8.5), (7, 5.5), (10, 4.2), (13, 5.5), (14.5, 8.5), (14.5, 12), (16, 14), (4, 14))
            line((8.6, 16.5), (11.4, 16.5))
        elif kind == "target":
            p.drawEllipse(QPointF(10, 10), 6, 6)
            for a, b in (((10, 2), (10, 7)), ((10, 13), (10, 18)), ((2, 10), (7, 10)), ((13, 10), (18, 10))):
                line(a, b)
        elif kind == "shield":
            line((10, 2.5), (16.5, 5), (16, 11), (10, 17.5), (4, 11), (3.5, 5), (10, 2.5))
        elif kind == "games":
            p.drawRoundedRect(QRectF(2, 5.5, 16, 9.5), 4.7, 4.7)
            line((5.2, 10.2), (8.4, 10.2))
            line((6.8, 8.6), (6.8, 11.8))
            p.drawPoint(QPointF(12.4, 11.2))
            p.drawPoint(QPointF(14.4, 9.2))
        else:
            p.drawRoundedRect(QRectF(2, 5, 16, 10), 2.5, 2.5)
            for x in (5.4, 8.5, 11.5, 14.6):
                p.drawPoint(QPointF(x, 8.4))
            line((7, 11.8), (13, 11.8))
        p.end()
        icon.addPixmap(pm, QIcon.Normal, state)
    return icon


class Logo(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setFixedHeight(46)

    def paintEvent(self, _) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(TEXT))
        p.drawRoundedRect(QRectF(4, 5, 36, 36), 10, 10)
        p.setBrush(QColor("#0b0d13"))
        p.drawRoundedRect(QRectF(8, 7, 28, 28), 7, 7)
        p.setPen(QPen(QColor(TEXT), 2.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawPolyline([QPointF(15, 27), QPointF(22, 14), QPointF(29, 27)])
        f = QFont(self.font())
        f.setPixelSize(18)
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor(TEXT))
        p.drawText(QRectF(50, 3, 130, 22), Qt.AlignVCenter, "apexctl")
        f.setPixelSize(12)
        f.setBold(False)
        p.setFont(f)
        p.setPen(QColor(MUTED))
        p.drawText(QRectF(50, 24, 130, 16), Qt.AlignVCenter, "by Azog")


class Board(QWidget):
    """Clavier dessiné. Clic, Ctrl ou Maj + clic, ou cadre à la souris pour sélectionner."""

    changed = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.setMinimumSize(700, 262)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.selected: set[int] = set()
        self.colors: dict[int, tuple[int, int, int]] = {}
        self.captions: dict[int, str] = {}
        self.selectable = set(LIGHT_KEYS)
        self.screen = None
        self.depth: dict[int, float] = {}
        self.marks: dict[int, int] = {}
        self._press = self._drag = None
        self._before: set[int] = set()
        self._caps: QPixmap | None = None
        self.set_layout("azerty")

    def set_layout(self, name: str) -> None:
        _, self.keys, self.labels = layout(name)
        self.selected &= {k.hid for k in self.keys}
        self._caps = None
        self.update()

    def resizeEvent(self, _) -> None:
        self._caps = None

    def _geometry(self) -> tuple[float, float, float]:
        u = min((self.width() - 36) / 18.25, (self.height() - 36) / 6.25)
        return u, (self.width() - 18.25 * u) / 2, (self.height() - 6.25 * u) / 2

    def _rect(self, x, y, w, h, gap=0.06) -> QRectF:
        u, ox, oy = self._geometry()
        g = u * gap
        return QRectF(ox + x * u + g, oy + y * u + g, w * u - 2 * g, h * u - 2 * g)

    def _path(self, k, gap=0.06, radius=0.15) -> QPainterPath:
        r = self._geometry()[0] * radius
        p = QPainterPath()
        if k.hid == 0x28 and k.h == 2:  # Entrée ISO, en L renversé
            p.addRoundedRect(self._rect(k.x, k.y, 1.5, 1, gap), r, r)
            q = QPainterPath()
            q.addRoundedRect(self._rect(k.x + 0.25, k.y, 1.25, 2, gap), r, r)
            return p.united(q).simplified()
        p.addRoundedRect(self._rect(k.x, k.y, k.w, k.h, gap), r, r)
        return p

    def _draw_caps(self) -> QPixmap:
        """Corps des touches : ne change qu'avec la taille ou la disposition."""
        ratio = self.devicePixelRatioF()
        pm = QPixmap((self.size() * ratio))
        pm.setDevicePixelRatio(ratio)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        for k in self.keys:
            body, top = self._path(k), self._path(k, 0.13, 0.11)
            b = body.boundingRect()
            side = QLinearGradient(b.topLeft(), b.bottomLeft())
            side.setColorAt(0, QColor("#2c3343"))
            side.setColorAt(1, QColor("#151923"))
            p.setPen(Qt.NoPen)
            p.setBrush(side)
            p.drawPath(body)
            face = QLinearGradient(b.topLeft(), b.bottomLeft())
            face.setColorAt(0, QColor("#262c3a"))
            face.setColorAt(1, QColor("#1f2431"))
            p.setBrush(face)
            p.drawPath(top.translated(0, -b.height() * (0.02 if k.h == 1 else 0.01)))
        p.end()
        return pm

    def paintEvent(self, _) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        u, ox, oy = self._geometry()
        deck = QRectF(ox - 16, oy - 16, 18.25 * u + 32, 6.25 * u + 32)
        metal = QLinearGradient(deck.topLeft(), deck.bottomLeft())
        metal.setColorAt(0, QColor("#1b202b"))
        metal.setColorAt(1, QColor("#0d1017"))
        p.setPen(QPen(QColor(LINE), 1))
        p.setBrush(metal)
        p.drawRoundedRect(deck, 14, 14)
        p.setPen(Qt.NoPen)
        for k in self.keys:  # lumière qui déborde autour des touches
            c = self.colors.get(k.hid)
            if c and k.hid in self.selectable and max(c) > 8:
                for grow, alpha in ((-0.05, 60), (0.0, 150), (0.035, 235)):
                    p.setBrush(QColor(*c, alpha))
                    p.drawPath(self._path(k, grow, 0.17))
        if self._caps is None:
            self._caps = self._draw_caps()
        p.drawPixmap(0, 0, self._caps)
        for k in self.keys:
            self._draw_key(p, k, u)
        r = self._rect(15.25, 0, 3, 1)
        p.setPen(QPen(QColor(LINE), 1))
        p.setBrush(QColor("#000"))
        p.drawRoundedRect(r, 5, 5)
        if self.screen is not None:
            w = min(r.width() - 8, (r.height() - 6) * 3.2)
            p.drawImage(QRectF(r.center().x() - w / 2, r.center().y() - w / 6.4, w, w / 3.2), self.screen)
        if self._drag is not None:
            p.setPen(QPen(QColor(ACCENT), 1))
            p.setBrush(QColor(91, 140, 255, 35))
            p.drawRect(QRectF(self._press, self._drag).normalized())

    def _draw_key(self, p: QPainter, k, u: float) -> None:
        usable, top = k.hid in self.selectable, self._path(k, 0.13, 0.11)
        pressed = self.depth.get(k.hid, 0.0) if usable else 0.0
        active = pressed >= self.marks.get(k.hid, 41)
        if pressed >= 0.5:  # la touche se remplit de haut en bas, comme elle s'enfonce
            box = top.boundingRect()
            box.setHeight(box.height() * min(1.0, pressed / 40))
            p.save()
            p.setClipPath(top)
            p.fillRect(box, QColor(ACCENT if active else "#4a546c"))
            p.restore()
        if k.hid in self.selected:
            p.setBrush(QColor(91, 140, 255, 45))
            p.setPen(QPen(QColor("#ffffff"), 2))
            p.drawPath(self._path(k, 0.05, 0.16))
        c = self.colors.get(k.hid)
        if not usable:
            ink = QColor("#434b5e")
        elif pressed >= 14:
            ink = QColor("#ffffff")
        elif c:
            light = max(c)
            ink = QColor(*(round(v + (255 - v) * 0.35) for v in c)) if light > 60 else QColor("#69728a")
        else:
            ink = QColor("#c3cada")
        p.setPen(ink)
        stem = 0.25 if k.hid == 0x28 and k.h == 2 else 0
        box = self._rect(k.x + stem, k.y, k.w - stem, k.h, 0.14)
        name, note = self.labels.get(k.hid, ""), self.captions.get(k.hid) if usable else None
        f = QFont(self.font())
        f.setPixelSize(max(8, round(u * (0.30 if len(name) <= 2 else 0.20))))
        f.setWeight(QFont.Medium)
        p.setFont(f)
        if not note:
            p.drawText(box, Qt.AlignCenter, name)
            return
        p.drawText(box, Qt.AlignHCenter | Qt.AlignTop, name)
        f.setPixelSize(max(8, round(u * (0.25 if len(note) < 6 else 0.18))))
        f.setBold(True)
        p.setFont(f)
        if pressed < 34:
            p.setPen(QColor(TEXT))
        p.drawText(box, Qt.AlignHCenter | Qt.AlignBottom,
                   p.fontMetrics().elidedText(note, Qt.ElideRight, int(box.width()) + 2))

    def _hit(self, area) -> set[int]:
        test = QPainterPath.contains if isinstance(area, QPointF) else QPainterPath.intersects
        return {k.hid for k in self.keys if k.hid in self.selectable and test(self._path(k, 0.0), area)}

    def select(self, hids) -> None:
        self.selected = set(hids) & self.selectable & {k.hid for k in self.keys}
        self.update()
        self.changed.emit()

    def mousePressEvent(self, e) -> None:
        if e.button() != Qt.LeftButton:
            return
        self._press, add = e.position(), e.modifiers() & (Qt.ControlModifier | Qt.ShiftModifier)
        hit = self._hit(self._press)
        if not add and hit and hit == self.selected:
            hit = set()
        self._before = set(self.selected) if add else set()
        self.select(self._before ^ hit)

    def mouseMoveEvent(self, e) -> None:
        if self._press is None:
            return
        if self._drag is None and (e.position() - self._press).manhattanLength() < 8:
            return
        self._drag = e.position()
        self.select(self._before | self._hit(QRectF(self._press, self._drag).normalized()))

    def mouseReleaseEvent(self, _) -> None:
        self._press = self._drag = None
        self.update()


class ColorEditor(QWidget):
    """Dégradé à repères déplaçables, teinte et clarté.

    Clic dans la bande : nouveau repère. Glisser : le déplacer. Avec un seul repère fixe, c'est un simple sélecteur.
    """

    changed = Signal(list)  # [[position, couleur], …]

    def __init__(self, most: int) -> None:
        super().__init__()
        self.setMinimumWidth(250)
        self.setFixedHeight(128)
        self.setFocusPolicy(Qt.StrongFocus)
        self.most, self.single = most, False
        self.stops: list[list] = [[0, "#ffffff"]]
        self.current, self._grab, self._hue = 0, "", 0.6

    def show_stops(self, stops: list, single: bool) -> None:
        if self._grab:
            return  # ne pas perturber un geste en cours
        self.single = single
        self.stops = [list(s) for s in stops]
        self.current = min(self.current, len(self.stops) - 1)
        if QColor(self.color).hslHueF() >= 0:
            self._hue = QColor(self.color).hslHueF()
        self.update()

    @property
    def color(self) -> str:
        return self.stops[self.current][1]

    def set_color(self, color: str) -> None:
        self.stops[self.current][1] = color
        if QColor(color).hslHueF() >= 0:
            self._hue = QColor(color).hslHueF()
        self._emit()

    def remove(self) -> None:
        if len(self.stops) > 1 and not self.single:
            self.stops.pop(self.current)
            self.current = max(0, self.current - 1)
            self._emit()

    def _emit(self) -> None:
        self.update()
        self.changed.emit([list(s) for s in self.stops])

    def _bar(self, name: str) -> QRectF:
        y, h = {"gradient": (2, 24), "hue": (66, 16), "light": (100, 16)}[name]
        return QRectF(9, y, self.width() - 18, h)

    def _fraction(self, x: float) -> float:
        r = self._bar("hue")
        return min(1.0, max(0.0, (x - r.x()) / r.width()))

    def _spectrum(self, f) -> QLinearGradient:
        r = self._bar("hue")
        g = QLinearGradient(r.left(), 0, r.right(), 0)
        for i in range(13):
            g.setColorAt(i / 12, f(i / 12))
        return g

    def paintEvent(self, _) -> None:
        from .config import rgb
        from .effects import sample
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        if not self.isEnabled():
            p.setOpacity(0.35)
        r, c = self._bar("gradient"), QColor(self.color)
        p.setPen(QPen(QColor(255, 255, 255, 40), 1))
        if self.single:
            p.setBrush(c)
            p.drawRoundedRect(r.adjusted(0, 0, 0, 22), 8, 8)
        else:
            marks = [(s[0], rgb(s[1])) for s in self.stops]
            g = QLinearGradient(r.left(), 0, r.right(), 0)
            for i in range(33):
                g.setColorAt(i / 32, QColor(*(round(v) for v in sample(marks, i / 32 * 0.9999))))
            p.setBrush(g)
            p.drawRoundedRect(r, 7, 7)
            for i, (at, color) in enumerate(self.stops):
                x = r.x() + r.width() * at / 100
                chosen = i == self.current
                p.setPen(QPen(QColor(TEXT if chosen else FAINT), 2.4 if chosen else 1.4))
                p.setBrush(QColor(color))
                mark = QPainterPath()
                mark.moveTo(x, r.bottom() + 1)
                mark.lineTo(x + 8, r.bottom() + 9)
                mark.lineTo(x + 8, r.bottom() + 24)
                mark.lineTo(x - 8, r.bottom() + 24)
                mark.lineTo(x - 8, r.bottom() + 9)
                mark.closeSubpath()
                p.drawPath(mark)
        p.setPen(QPen(QColor(255, 255, 255, 40), 1))
        p.setBrush(self._spectrum(lambda f: QColor.fromHslF(min(f, 0.999), 1.0, 0.5)))
        p.drawRoundedRect(self._bar("hue"), 8, 8)
        p.setBrush(self._spectrum(lambda f: QColor.fromHslF(self._hue, 1.0, f)))
        p.drawRoundedRect(self._bar("light"), 8, 8)
        for name, at, fill in (("hue", self._hue, QColor.fromHslF(self._hue, 1.0, 0.5)), ("light", c.lightnessF(), c)):
            b = self._bar(name)
            p.setPen(QPen(QColor("#ffffff"), 3))
            p.setBrush(fill)
            p.drawEllipse(QPointF(b.x() + b.width() * at, b.center().y()), 9, 9)

    def mousePressEvent(self, e) -> None:
        if e.button() != Qt.LeftButton:
            return
        x, y = e.position().x(), e.position().y()
        for name in ("hue", "light"):
            if self._bar(name).adjusted(-9, -8, 9, 8).contains(e.position()):
                self._grab = name
        if not self._grab and y < 56 and not self.single:
            r = self._bar("gradient")
            at = round(self._fraction(x) * 100)
            near = min(range(len(self.stops)), key=lambda i: abs(self.stops[i][0] - at))
            if abs(self.stops[near][0] - at) * r.width() / 100 <= 11 or len(self.stops) >= self.most:
                self.current = near
            elif y <= r.bottom():
                from .config import rgb
                from .effects import sample
                c = sample([(s[0], rgb(s[1])) for s in self.stops], at / 100 * 0.9999)
                self.stops.append([at, "#%02x%02x%02x" % tuple(round(v) for v in c)])
                self.current = len(self.stops) - 1
                self._sort()
            self._grab = "stop"
            self._hue = max(0.0, QColor(self.color).hslHueF()) if QColor(self.color).hslHueF() >= 0 else self._hue
            self._emit()
        if self._grab in ("hue", "light"):
            self.mouseMoveEvent(e)

    def _sort(self) -> None:
        chosen = self.stops[self.current]
        self.stops.sort(key=lambda s: s[0])
        self.current = next(i for i, s in enumerate(self.stops) if s is chosen)

    def mouseMoveEvent(self, e) -> None:
        f, c = self._fraction(e.position().x()), QColor(self.color)
        if self._grab == "stop":
            self.stops[self.current][0] = round(f * 100)
            self._sort()
        elif self._grab == "hue":
            self._hue = min(f, 0.999)
            light = c.lightnessF() if 0.08 < c.lightnessF() < 0.92 else 0.5
            self.stops[self.current][1] = QColor.fromHslF(self._hue, 1.0, light).name()
        elif self._grab == "light":
            self.stops[self.current][1] = QColor.fromHslF(self._hue, 1.0, f).name()
        else:
            return
        self._emit()

    def mouseReleaseEvent(self, _) -> None:
        self._grab = ""

    def keyPressEvent(self, e) -> None:
        if e.key() in (Qt.Key_Delete, Qt.Key_Backspace):
            self.remove()
        elif e.key() in (Qt.Key_Left, Qt.Key_Right) and not self.single:
            self.current = (self.current + (1 if e.key() == Qt.Key_Right else -1)) % len(self.stops)
            self._emit()
        else:
            super().keyPressEvent(e)


class SwitchView(QWidget):
    """Interrupteur magnétique en coupe, animé par la pression réelle de la touche.

    La règle à droite montre la course ; on y glisse le repère pour régler l'actuation.
    """

    picked = Signal(int)  # nouvelle actuation, en dixièmes de mm

    def __init__(self) -> None:
        super().__init__()
        self.setFixedWidth(232)
        self.setMouseTracking(True)
        self.name, self.act, self.message = "", 18, ""
        self.depth = self.target = self.pulse = 0.0
        self._dragging = False
        self._last = 0.0
        self._timer = QTimer(self, interval=16)
        self._timer.timeout.connect(self._step)

    def show_key(self, name: str, depth: float, act: int, message: str) -> None:
        if depth >= act > self.target:
            self.pulse = 1.0  # la touche vient de se déclencher
        changed = (name, act, message) != (self.name, self.act, self.message)
        self.name, self.act, self.message, self.target = name, act, message, depth
        if abs(self.target - self.depth) > 0.05 or self.pulse > 0:
            if not self._timer.isActive():
                self._last = time.monotonic()
                self._timer.start()
        if changed:
            self.update()

    def _step(self) -> None:
        now = time.monotonic()
        dt, self._last = now - self._last, now
        self.depth += (self.target - self.depth) * (1 - math.exp(-dt * 34))
        self.pulse = max(0.0, self.pulse - dt * 3)
        if abs(self.target - self.depth) < 0.05 and self.pulse <= 0:
            self.depth = self.target
            self._timer.stop()
        self.update()

    # --- règle -------------------------------------------------------------------------------------
    def _track(self) -> QRectF:
        return QRectF(self.width() - 62, 92, 12, self.height() - 122)

    def _on_track(self, p: QPointF) -> bool:
        return self._track().adjusted(-14, -10, 44, 10).contains(p)

    def _pick(self, y: float) -> None:
        t = self._track()
        self.picked.emit(min(40, max(1, round((y - t.y()) / t.height() * 40))))

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.LeftButton and self._on_track(e.position()):
            self._dragging = True
            self._pick(e.position().y())

    def mouseMoveEvent(self, e) -> None:
        if self._dragging:
            self._pick(e.position().y())
        self.setCursor(Qt.SplitVCursor if self._on_track(e.position()) else Qt.ArrowCursor)

    def mouseReleaseEvent(self, _) -> None:
        self._dragging = False

    # --- dessin -----------------------------------------------------------------------------------
    def paintEvent(self, _) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor(255, 255, 255, 26), 1))
        p.setBrush(QColor(13, 15, 22, 200))
        p.drawRoundedRect(QRectF(0.5, 0.5, self.width() - 1, self.height() - 1), 16, 16)
        on = self.depth >= self.act
        f = QFont(self.font())
        f.setPixelSize(13)
        p.setFont(f)
        p.setPen(QColor(MUTED))
        p.drawText(QRectF(18, 12, self.width() - 36, 18), Qt.AlignLeft | Qt.AlignVCenter,
                   self.message or self.name or "Appuie sur une touche")
        f.setPixelSize(28)
        f.setWeight(QFont.DemiBold)
        p.setFont(f)
        p.setPen(QColor(ACCENT if on else TEXT))
        p.drawText(QRectF(18, 32, self.width() - 36, 36), Qt.AlignLeft | Qt.AlignVCenter, f"{mm(round(self.depth))} mm")
        self._draw_ruler(p, on)
        area = QRectF(14, 78, self.width() - 92, self.height() - 92)
        k = min(area.width() / 140, area.height() / 214)
        p.save()
        p.translate(area.center().x() - 70 * k, area.center().y() - 107 * k)
        p.scale(k, k)
        self._draw_switch(p, on)
        p.restore()

    def _draw_ruler(self, p: QPainter, on: bool) -> None:
        t = self._track()
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(255, 255, 255, 26))
        p.drawRoundedRect(t, 6, 6)
        if self.depth > 0.2:
            p.setBrush(QColor(ACCENT if on else "#8b95ab"))
            p.drawRoundedRect(QRectF(t.x(), t.y(), t.width(), max(12.0, t.height() * min(1, self.depth / 40))), 6, 6)
        f = QFont(self.font())
        f.setPixelSize(11)
        p.setFont(f)
        y = t.y() + t.height() * self.act / 40
        p.setPen(QColor(FAINT))
        for n in range(5):
            at = t.y() + t.height() * n / 4
            if abs(at - y) > 13:
                p.drawText(QRectF(t.right() + 12, at - 8, 30, 16), Qt.AlignVCenter, str(n))
        p.setPen(QPen(QColor(TEXT), 2))
        p.drawLine(QPointF(t.x() - 5, y), QPointF(t.right() + 5, y))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(TEXT))
        p.drawRoundedRect(QRectF(t.right() + 7, y - 10, 34, 20), 6, 6)
        p.setPen(QColor("#0b0d13"))
        f.setBold(True)
        p.setFont(f)
        p.drawText(QRectF(t.right() + 7, y - 10, 34, 20), Qt.AlignCenter, mm(self.act))

    def _draw_switch(self, p: QPainter, on: bool) -> None:
        """Repère de 140 x 214 : capuchon, tige et aimant descendent ; ressort et champ magnétique répondent."""
        fall = 44 * min(1.0, self.depth / 40)
        near = min(1.0, self.depth / 40)
        glow = QColor(ACCENT)

        def shade(top: str, bottom: str, y0: float, y1: float) -> QLinearGradient:
            g = QLinearGradient(0, y0, 0, y1)
            g.setColorAt(0, QColor(top))
            g.setColorAt(1, QColor(bottom))
            return g
        # circuit et capteur
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#17352d"))
        p.drawRoundedRect(QRectF(4, 194, 132, 9), 2, 2)
        p.setBrush(QColor("#c9a24a"))
        for x in (16, 30, 102, 116):
            p.drawRect(QRectF(x, 194, 8, 2))
        # champ magnétique, plus dense quand l'aimant approche du capteur
        for i in range(4):
            c = QColor(glow)
            c.setAlphaF(min(1.0, (0.06 + 0.60 * near) * (1 - i * 0.2) + 0.35 * self.pulse))
            p.setPen(QPen(c, 1.8))
            p.setBrush(Qt.NoBrush)
            r = 13 + i * 9 + self.pulse * 5
            p.drawArc(QRectF(70 - r, 190 - r * 0.62, 2 * r, r * 1.24), 20 * 16, 140 * 16)
        p.setPen(Qt.NoPen)
        lit = QColor(glow) if on else QColor("#3a4152")
        p.setBrush(lit)
        p.drawRoundedRect(QRectF(59, 187, 22, 8), 2, 2)
        # boîtier : fond, puis coque translucide coupée au milieu
        p.setBrush(shade("#232936", "#141822", 128, 194))
        shell = QPainterPath()
        shell.addRoundedRect(QRectF(14, 122, 112, 71), 9, 9)
        hollow = QPainterPath()
        hollow.addRoundedRect(QRectF(27, 108, 86, 74), 6, 6)
        p.drawPath(shell.subtracted(hollow))
        p.setBrush(QColor(170, 190, 230, 26))
        p.setPen(QPen(QColor(210, 222, 250, 70), 1.2))
        cover = QPainterPath()
        cover.moveTo(20, 126)
        cover.lineTo(30, 86)
        cover.quadTo(31, 81, 37, 81)
        cover.lineTo(103, 81)
        cover.quadTo(109, 81, 110, 86)
        cover.lineTo(120, 126)
        cover.closeSubpath()
        p.drawPath(cover)
        # ressort, comprimé entre la tige et le fond
        top, bottom, turns = 116 + fall, 180.0, 6
        step = (bottom - top) / turns
        for back in (True, False):
            p.setPen(QPen(QColor("#5d6678" if back else "#d5dcea"), 2.4 if back else 3.0, Qt.SolidLine, Qt.RoundCap))
            for i in range(turns):
                y = top + i * step
                if back:
                    p.drawLine(QPointF(94, y + step * 0.5), QPointF(46, y + step))
                else:
                    p.drawLine(QPointF(46, y), QPointF(94, y + step * 0.5))
        # tige et aimant
        p.setPen(Qt.NoPen)
        p.setBrush(shade("#eef1f8", "#aab3c6", 58 + fall, 118 + fall))
        stem = QPainterPath()
        stem.addRoundedRect(QRectF(58, 52 + fall, 24, 34), 3, 3)
        base = QPainterPath()
        base.addRoundedRect(QRectF(39, 84 + fall, 62, 32), 5, 5)
        leg = QPainterPath()
        leg.addRoundedRect(QRectF(62, 108 + fall, 16, 28), 3, 3)
        p.drawPath(stem.united(base).united(leg))
        halo = QRadialGradient(QPointF(70, 126 + fall), 30)
        c = QColor(glow)
        c.setAlphaF(0.25 + 0.55 * near)
        halo.setColorAt(0, c)
        c.setAlphaF(0)
        halo.setColorAt(1, c)
        p.setBrush(halo)
        p.drawEllipse(QPointF(70, 126 + fall), 30, 30)
        p.setBrush(QColor("#a9c2ff" if near > 0.02 else "#7f95cc"))
        p.drawRoundedRect(QRectF(64, 119 + fall, 12, 14), 2, 2)
        # capuchon en coupe, avec le nom de la touche
        cap = QPainterPath()
        cap.moveTo(12, 58 + fall)
        cap.lineTo(24, 14 + fall)
        cap.quadTo(26, 7 + fall, 34, 7 + fall)
        cap.quadTo(70, 12 + fall, 106, 7 + fall)
        cap.quadTo(114, 7 + fall, 116, 14 + fall)
        cap.lineTo(128, 58 + fall)
        cap.closeSubpath()
        p.setBrush(shade("#343b4b", "#1b202b", 7 + fall, 58 + fall))
        p.setPen(QPen(QColor(ACCENT if on else "#4a5368"), 1.5))
        p.drawPath(cap)
        f = QFont(self.font())
        name = self.name or ""
        f.setPixelSize(21 if len(name) <= 2 else 11)
        f.setWeight(QFont.DemiBold)
        p.setFont(f)
        p.setPen(QColor("#ffffff" if on else "#c9d0de"))
        p.drawText(QRectF(24, 16 + fall, 92, 36), Qt.AlignCenter | Qt.TextWordWrap, name)


class ScreenPreview(QWidget):
    """Écran OLED agrandi."""

    def __init__(self, small: bool = False) -> None:
        super().__init__()
        if small:
            self.setFixedHeight(66)
            self.setAttribute(Qt.WA_TransparentForMouseEvents)
        else:
            self.setMinimumSize(420, 170)
            self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.small = small
        self.image = None

    def paintEvent(self, _) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        n = max(2, int(min((self.width() - 60) / 128, (self.height() - 40) / 40)))
        r = QRectF((self.width() - 128 * n) // 2, (self.height() - 40 * n) // 2, 128 * n, 40 * n)
        if self.small:
            r = QRectF(6, 5, 179, 56)
        p.setPen(QPen(QColor(LINE), 1))
        p.setBrush(QColor("#000"))
        edge = 5 if self.small else 16
        p.drawRoundedRect(r.adjusted(-edge, -edge, edge, edge), 14 if edge > 5 else 8, 14 if edge > 5 else 8)
        if self.image is not None:
            p.drawImage(r, self.image)
        else:
            p.setPen(QColor(MUTED))
            p.drawText(r, Qt.AlignCenter, "Écran du clavier" if self.small else "Le clavier affiche son propre écran")
