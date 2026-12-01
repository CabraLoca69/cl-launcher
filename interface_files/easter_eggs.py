"""Easter eggs del launcher (los mismos que la landing, adaptados).

- `search_joke`: escribir `sudo …` o `rm -rf` en el buscador.
- `ClickRage` + `Swarm`: muchos clicks seguidos en zonas vacías enojan a los puntos;
  sale un enjambre que persigue al mouse unos 3 segundos y se calma solo.
"""

import getpass
import math
import random
import time

from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, Qt, Signal
from PySide6.QtGui import QColor, QCursor, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractButton,
    QAbstractItemView,
    QAbstractSpinBox,
    QApplication,
    QComboBox,
    QLineEdit,
    QPlainTextEdit,
    QScrollBar,
    QTabBar,
    QTextEdit,
    QWidget,
)

from . import brand

# ── Buscador ─────────────────────────────────────────────────────────────


def search_joke(text: str) -> str | None:
    """Respuesta de consola si en el buscador escriben un comando peligroso."""
    command = " ".join(text.lower().split())
    if command.startswith("sudo"):
        return (
            f"✗ {_user()} no está en el archivo sudoers. Este incidente será reportado."
        )
    if command.startswith(("rm -rf", "rm -fr")):
        return "✗ rm: permiso denegado. Tus horas están a salvo."
    return None


def _user() -> str:
    try:
        return getpass.getuser()
    except (OSError, KeyError):
        return "usuario"


# ── Clicks de más ────────────────────────────────────────────────────────

RAGE_CLICKS = 8  # clicks en zonas vacías…
RAGE_WINDOW_S = 3.0  # …dentro de esta ventana de tiempo
RAGE_WARNING = 5  # al llegar a estos, avisa
TAP_MAX_MOVE = 12  # más que esto es un arrastre, no un click
TAP_MAX_S = 0.35

RAGE_MESSAGES = (
    "enojaste a los puntos",
    "PuntosEnojadosError: dejá de clickear",
    "los puntos pidieron que no los toques más",
    "segmentation fault (los puntos se cansaron)",
)
WARNING_MESSAGE = "! los puntos se están poniendo nerviosos"
CALM_MESSAGE = "✓ los puntos se calmaron"

# Clickear estos no cuenta: el usuario está usando la app, no molestando
_INTERACTIVE = (
    QAbstractButton,
    QAbstractItemView,
    QAbstractSpinBox,
    QComboBox,
    QLineEdit,
    QPlainTextEdit,
    QScrollBar,
    QTabBar,
    QTextEdit,
)


def is_interactive(widget: QWidget | None) -> bool:
    while widget is not None:
        if isinstance(widget, _INTERACTIVE):
            return True
        widget = widget.parentWidget()
    return False


class ClickRage(QObject):
    """Cuenta los clicks en zonas vacías de `window`.

    `warned()` al llegar a RAGE_WARNING y `angry(punto)` al llegar a RAGE_CLICKS
    dentro de RAGE_WINDOW_S. El punto está en coordenadas de `window`.
    """

    warned = Signal()
    angry = Signal(QPoint)

    def __init__(self, window: QWidget):
        super().__init__(window)
        self._window = window
        self._clicks: list[float] = []
        self._warned = False
        self._press: tuple[QPointF, float] | None = None
        # El mismo click llega a cada padre que no lo acepta: se cuenta una vez
        self._last: tuple[int, QEvent.Type] | None = None
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self)

    def eventFilter(self, obj, event) -> bool:
        kind = event.type()
        if kind not in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease):
            return False
        if not isinstance(obj, QWidget) or obj.window() is not self._window:
            return False
        if event.button() != Qt.MouseButton.LeftButton:
            return False
        if self._last == (event.timestamp(), kind):
            return False
        self._last = (event.timestamp(), kind)
        if kind == QEvent.Type.MouseButtonPress:
            self._press = (event.globalPosition(), time.monotonic())
            if is_interactive(obj):
                self._press = None
        else:
            self._release(event.globalPosition())
        return False

    def _release(self, pos: QPointF) -> None:
        press, self._press = self._press, None
        if press is None:
            return
        start, t0 = press
        moved = math.hypot(pos.x() - start.x(), pos.y() - start.y())
        now = time.monotonic()
        if moved > TAP_MAX_MOVE or now - t0 > TAP_MAX_S:
            return
        self.click(pos.toPoint(), now)

    def click(self, global_pos: QPoint, now: float) -> None:
        """Un click en zona vacía (separado del filtro para poder probarlo)."""
        self._clicks = [t for t in self._clicks if now - t < RAGE_WINDOW_S]
        self._clicks.append(now)
        if len(self._clicks) >= RAGE_CLICKS:
            self._clicks.clear()
            self._warned = False
            self.angry.emit(self._window.mapFromGlobal(global_pos))
        elif len(self._clicks) >= RAGE_WARNING and not self._warned:
            self._warned = True
            self.warned.emit()


# ── El enjambre ──────────────────────────────────────────────────────────

SWARM_SIZE = 1200
SWARM_IN_S, SWARM_HOLD_S, SWARM_OUT_S = 0.25, 2.0, 0.8
SWARM_MAX_SPEED = 15.0
ANGRY_RED = "#ff6b6b"


class Swarm(QWidget):
    """Puntos que salen del click, tiemblan, persiguen al mouse y rebotan en los
    bordes. Tapa toda la ventana sin recibir clicks; `calmed()` al terminar."""

    calmed = Signal()

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._pos: list[list[float]] = []
        self._vel: list[list[float]] = []
        self._t0 = 0.0
        self._alpha = 0.0
        self._anim = brand.ActiveTimer(self, self._tick)
        self._host = parent
        parent.installEventFilter(self)
        self.hide()

    @property
    def active(self) -> bool:
        return self.isVisible()

    def eventFilter(self, obj, event) -> bool:
        if obj is self._host and event.type() == QEvent.Type.Resize:
            self.resize(event.size())
        return False

    def start(self, at: QPoint) -> bool:
        """Larga el enjambre desde `at`. False si ya había uno andando."""
        if self.active:
            return False
        rnd = random.random
        self._pos = [[float(at.x()), float(at.y())] for _ in range(SWARM_SIZE)]
        self._vel = []
        for _ in range(SWARM_SIZE):
            angle, speed = rnd() * math.tau, 4 + rnd() * 14
            self._vel.append([math.cos(angle) * speed, math.sin(angle) * speed])
        self._t0 = time.monotonic()
        self._alpha = 0.0
        self.resize(self._host.size())
        self.raise_()
        self.show()
        return True

    def _tick(self) -> None:
        elapsed = time.monotonic() - self._t0
        self._alpha = self._mood(elapsed)
        if elapsed > SWARM_IN_S + SWARM_HOLD_S + SWARM_OUT_S:
            self.hide()
            self.calmed.emit()
            return
        self.step(brand.FRAME_MS / 16)
        self.update()

    @staticmethod
    def _mood(elapsed: float) -> float:
        """Opacidad: entra, se queda y se apaga."""
        if elapsed < SWARM_IN_S:
            return elapsed / SWARM_IN_S
        fading = elapsed - SWARM_IN_S - SWARM_HOLD_S
        return 1.0 if fading < 0 else max(0.0, 1 - fading / SWARM_OUT_S)

    def step(self, k: float) -> None:
        w, h = self.width(), self.height()
        mouse = QPointF(self.mapFromGlobal(QCursor.pos()))
        chase = 0 <= mouse.x() <= w and 0 <= mouse.y() <= h
        mx, my = mouse.x(), mouse.y()
        rnd = random.random
        cap = SWARM_MAX_SPEED
        for pos, vel in zip(self._pos, self._vel, strict=True):
            vx = vel[0] + (rnd() - 0.5) * 2.4 * k
            vy = vel[1] + (rnd() - 0.5) * 2.4 * k
            if chase:
                vx += (mx - pos[0]) * 0.0009 * k
                vy += (my - pos[1]) * 0.0009 * k
            speed = math.hypot(vx, vy)
            if speed > cap:
                vx, vy = vx * cap / speed, vy * cap / speed
            x, y = pos[0] + vx * k, pos[1] + vy * k
            if x < 0 or x > w:
                vx, x = -vx, min(max(x, 0), w)
            if y < 0 or y > h:
                vy, y = -vy, min(max(y, 0), h)
            pos[0], pos[1] = x, y
            vel[0], vel[1] = vx * 0.99, vy * 0.99

    def paintEvent(self, _event) -> None:
        if self._alpha <= 0:
            return
        p = QPainter(self)
        colors = [brand.color(n) for n in ("accent", "accent2", "text_muted", "text")]
        colors.append(QColor(ANGRY_RED))
        buckets: list[list[QPointF]] = [[] for _ in colors]
        for i, (x, y) in enumerate(self._pos):
            buckets[i % len(colors)].append(QPointF(x, y))
        for i, (c, points) in enumerate(zip(colors, buckets, strict=True)):
            red = i == len(colors) - 1
            c.setAlphaF(self._alpha * (0.85 if red else 0.7))
            pen = QPen(c, 1.4 + (i % 3) * 0.6)
            pen.setCapStyle(Qt.PenCapStyle.SquareCap)
            p.setPen(pen)
            p.drawPoints(points)
