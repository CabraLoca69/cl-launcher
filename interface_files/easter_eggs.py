"""Easter eggs del launcher (los mismos que la landing, adaptados).

- `search_joke`: escribir `sudo …` o `rm -rf` en el buscador.
- `ClickRage`: muchos clicks seguidos en zonas vacías enojan a los puntos (la
  nube de fondo, `DotField.rage()`): persiguen al mouse unos 3 segundos y se calman.
"""

import getpass
import math
import time

from PySide6.QtCore import QEvent, QObject, QPointF, Qt, Signal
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

    `warned()` al llegar a RAGE_WARNING y `angry()` al llegar a RAGE_CLICKS
    dentro de RAGE_WINDOW_S.
    """

    warned = Signal()
    angry = Signal()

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
        self.click(now)

    def click(self, now: float) -> None:
        """Un click en zona vacía (separado del filtro para poder probarlo)."""
        self._clicks = [t for t in self._clicks if now - t < RAGE_WINDOW_S]
        self._clicks.append(now)
        if len(self._clicks) >= RAGE_CLICKS:
            self._clicks.clear()
            self._warned = False
            self.angry.emit()
        elif len(self._clicks) >= RAGE_WARNING and not self._warned:
            self._warned = True
            self.warned.emit()
