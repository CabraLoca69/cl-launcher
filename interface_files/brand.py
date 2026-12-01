"""Lenguaje visual de la marca cl/ (ver MARCA.md) pintado a mano.

Lo que QSS no alcanza a hacer: las fuentes empaquetadas, el fondo con grano y el
brillo que sigue al mouse, las tarjetas con resplandor violeta y lima, la nube de
puntos de la landing, el botón lima que brilla y el rombo que late.

Los colores salen del tema activo (`set_palette`), así que los demás temas también
se ven bien. Las animaciones se frenan solas cuando la ventana no está activa (por
ejemplo, mientras se juega) para no gastar CPU.
"""

import logging
import math
import random
from collections.abc import Callable
from pathlib import Path

import shiboken6
from PySide6.QtCore import (
    QEasingCurve,
    QEvent,
    QObject,
    QPointF,
    QRectF,
    Qt,
    QTimer,
    QVariantAnimation,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QCursor,
    QFont,
    QFontDatabase,
    QGuiApplication,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QRadialGradient,
)
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QWidget,
)

# --------- imports internos -------
from data_access.datafiles import THEMES_DIR

logger = logging.getLogger(__name__)

FONTS_DIR = THEMES_DIR / "fonts"
FRAME_MS = 33  # ~30 cuadros por segundo para todo lo animado

_palette: dict[str, str] = {
    "bg": "#0a0a0b",
    "surface": "#161619",
    "text": "#f2f1ec",
    "text_muted": "#8b8b92",
    "accent": "#c8ff3d",
    "accent2": "#7c5cff",
}


# ── Paleta y fuentes ─────────────────────────────────────────────────────
def set_palette(colors: dict[str, str]) -> None:
    """La paleta del tema activo, para lo que se pinta a mano."""
    _palette.update(colors)


def color(name: str, alpha: int = 255) -> QColor:
    c = QColor(_palette[name])
    c.setAlpha(alpha)
    return c


def load_fonts(fonts_dir: Path = FONTS_DIR) -> list[str]:
    """Registra las fuentes de la marca. Sin ellas, Qt usa las del sistema."""
    families: set[str] = set()
    for path in sorted(fonts_dir.glob("*.[ot]tf")):
        font_id = QFontDatabase.addApplicationFont(str(path))
        if font_id == -1:
            logger.warning("No se pudo cargar la fuente %s", path.name)
            continue
        families.update(QFontDatabase.applicationFontFamilies(font_id))
    return sorted(families)


def tracked(widget: QWidget, spacing_percent: float, upper: bool = False) -> None:
    """Espaciado entre letras (QSS no tiene `letter-spacing`) y, si se pide, mayúsculas."""
    font = widget.font()
    font.setLetterSpacing(QFont.SpacingType.PercentageSpacing, 100 + spacing_percent)
    if upper:
        font.setCapitalization(QFont.Capitalization.AllUppercase)
    widget.setFont(font)


# ── Piezas de texto ──────────────────────────────────────────────────────
def logo(name: str = "launcher") -> QWidget:
    """`cl/ launcher`: cl en lima, la barra en gris y el nombre en blanco hueso."""
    box = QWidget()
    box.setObjectName("brandLogo")
    layout = QHBoxLayout(box)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(0)
    for text, object_name in (
        ("cl", "brandMark"),
        ("/", "brandSlash"),
        (f" {name}", "brandName"),
    ):
        label = QLabel(text)
        label.setObjectName(object_name)
        tracked(label, -3)
        layout.addWidget(label)
    return box


def eyebrow(number: str, text: str) -> QWidget:
    """Etiqueta técnica de la marca: `01 · FAVORITOS`, con el número en lima."""
    box = QWidget()
    layout = QHBoxLayout(box)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(0)
    num = QLabel(number)
    num.setObjectName("eyebrowNum")
    label = QLabel(f"  ·  {text}")
    label.setObjectName("eyebrow")
    for part in (num, label):
        tracked(part, 14, upper=True)
        layout.addWidget(part)
    layout.addStretch()
    box.text_label = label  # type: ignore[attr-defined]
    return box


def duration_text(seconds: float) -> str:
    """`1 h 32 min`, `45 min` o `menos de 1 min`."""
    minutes = int(seconds // 60)
    if minutes < 1:
        return "menos de 1 min"
    hours, minutes = divmod(minutes, 60)
    return f"{hours} h {minutes:02d} min" if hours else f"{minutes} min"


def progress_bar(fraction: float, width: int = 12) -> tuple[str, str]:
    """Barra de consola `████░░░░`, en dos partes para pintarlas de distinto color."""
    filled = round(max(0.0, min(1.0, fraction)) * width)
    return "█" * filled, "░" * (width - filled)


# ── Animación que se pausa sola ──────────────────────────────────────────
class ActiveTimer(QObject):
    """Llama a `tick` cada cuadro, solo mientras el widget se ve y su ventana está activa."""

    def __init__(self, widget: QWidget, tick: Callable[[], None]):
        super().__init__(widget)
        self._widget = widget
        self._timer = QTimer(self)
        self._timer.setInterval(FRAME_MS)
        self._timer.timeout.connect(tick)
        self._watched: QWidget | None = None
        widget.installEventFilter(self)
        # Al abrir o cerrar un diálogo la ventana principal pierde o recupera el foco
        app = QGuiApplication.instance()
        if isinstance(app, QGuiApplication):
            app.focusWindowChanged.connect(self._sync)

    def eventFilter(self, obj, event):
        kind = event.type()
        if obj is self._widget and kind == QEvent.Type.Show:
            window = self._widget.window()
            if window is not self._watched:
                if self._watched is not None:
                    self._watched.removeEventFilter(self)
                window.installEventFilter(self)
                window.destroyed.connect(self._forget_window)
                self._watched = window
        if obj is self._widget and kind == QEvent.Type.Hide and self._watched:
            if shiboken6.isValid(self._watched):  # al cerrar, la ventana muere primero
                self._watched.removeEventFilter(self)
            self._watched = None
        if kind in (
            QEvent.Type.Show,
            QEvent.Type.Hide,
            QEvent.Type.ActivationChange,
            QEvent.Type.WindowStateChange,
        ):
            self._sync()
        return False

    def _forget_window(self) -> None:
        """La ventana se destruyó antes que el widget: no hay filtro que quitar."""
        self._watched = None

    def _sync(self, *_args) -> None:
        if not shiboken6.isValid(self._widget):
            return
        window = self._widget.window()
        running = (
            self._widget.isVisible()
            and _owns_active_window(window)
            and not window.isMinimized()
        )
        if running and not self._timer.isActive():
            self._timer.start()
        elif not running:
            self._timer.stop()

    @property
    def running(self) -> bool:
        return self._timer.isActive()


def _owns_active_window(window: QWidget) -> bool:
    """True si la ventana activa es esta o un diálogo que cuelga de ella (pedir el
    nombre de una plataforma, confirmar...). Con otra app al frente, como el juego, no."""
    active = QApplication.activeWindow()
    while active is not None:
        if active is window:
            return True
        active = active.parentWidget()
    return False


# ── Fondo: grano, resplandores y brillo que sigue al mouse ───────────────
_grain: QPixmap | None = None


def grain_pixmap(size: int = 160, alpha: int = 13) -> QPixmap:
    """Ruido de película al ~5 % (MARCA.md §5.1), generado una sola vez."""
    global _grain
    if _grain is None:
        rnd = random.Random(69)
        data = bytearray()
        for _ in range(size * size):
            v = rnd.randrange(256)
            data += bytes((v, v, v, alpha))
        image = QImage(bytes(data), size, size, QImage.Format.Format_RGBA8888)
        _grain = QPixmap.fromImage(image.copy())
    return _grain


def paint_glow(painter: QPainter, center: QPointF, radius: float, c: QColor) -> None:
    """Un degradé radial que se apaga al 60 % del radio, como en la landing."""
    gradient = QRadialGradient(center, radius)
    gradient.setColorAt(0.0, c)
    transparent = QColor(c)
    transparent.setAlpha(0)
    gradient.setColorAt(0.6, transparent)
    painter.fillRect(
        QRectF(center.x() - radius, center.y() - radius, radius * 2, radius * 2),
        gradient,
    )


class Backdrop(QWidget):
    """Fondo de la ventana. Los widgets de encima son transparentes y dejan verlo."""

    MOVE_THRESHOLD = 6  # px que tiene que moverse el mouse para repintar

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("backdrop")
        self._mouse: QPointF | None = None
        self._anim = ActiveTimer(self, self._follow_mouse)

    def _follow_mouse(self) -> None:
        pos = QPointF(self.mapFromGlobal(QCursor.pos()))
        inside = QRectF(self.rect()).contains(pos)
        new = pos if inside else None
        old = self._mouse
        if new is None and old is None:
            return
        if (
            new is not None
            and old is not None
            and (new - old).manhattanLength() < self.MOVE_THRESHOLD
        ):
            return
        self._mouse = new
        self.update()

    def paintEvent(self, _event):
        p = QPainter(self)
        r = self.rect()
        p.fillRect(r, color("bg"))
        paint_glow(p, QPointF(r.width(), 0), 820, color("accent2", 34))
        paint_glow(p, QPointF(0, r.height()), 700, color("accent", 14))
        if self._mouse is not None:
            paint_glow(p, self._mouse, 600, color("accent", 13))
        p.drawTiledPixmap(r, grain_pixmap())


# ── Tarjeta con brillo (violeta arriba a la derecha, lima abajo a la izquierda) ─
class GlowCard(QFrame):
    RADIUS = 22

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("glowCard")

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = QPainterPath()
        path.addRoundedRect(r, self.RADIUS, self.RADIUS)
        p.setClipPath(path)

        base = QLinearGradient(r.topLeft(), r.bottomRight())
        base.setColorAt(0.0, color("surface").lighter(118))
        base.setColorAt(1.0, color("surface").darker(135))
        p.fillRect(r, base)
        paint_glow(p, r.topRight(), max(r.width(), 600), color("accent2", 56))
        paint_glow(p, r.bottomLeft(), max(r.width() * 0.8, 500), color("accent", 30))

        p.setClipping(False)
        p.setPen(QPen(color("text", 36), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)


# ── Botón lima con resplandor al pasar el mouse ──────────────────────────
class GlowButton(QPushButton):
    """`box-shadow: 0 10px 40px -8px rgba(200,255,61,.55)` hecho con un efecto de Qt.

    Se anima la intensidad (desenfoque y opacidad juntos): con el color apagado no
    queda una sombra dura debajo del botón cuando no hay brillo.
    """

    GLOW_BLUR = 30
    GLOW_ALPHA = 150

    def __init__(self, text: str, parent: QWidget | None = None):
        super().__init__(text, parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._shadow = QGraphicsDropShadowEffect(self)
        self._shadow.setOffset(0, 8)
        self.setGraphicsEffect(self._shadow)
        self._glow = 0.0
        self._apply(0.0)
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(300)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(self._apply)

    def _apply(self, glow: float) -> None:
        self._glow = glow
        self._shadow.setEnabled(glow > 0.01)
        self._shadow.setBlurRadius(self.GLOW_BLUR * glow)
        self._shadow.setColor(color("accent", int(self.GLOW_ALPHA * glow)))

    def _glow_to(self, target: float) -> None:
        self._anim.stop()
        self._anim.setStartValue(self._glow)
        self._anim.setEndValue(target)
        self._anim.start()

    def enterEvent(self, event):
        if self.isEnabled():
            self._glow_to(1.0)
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._glow_to(0.0)
        super().leaveEvent(event)


# ── Rombo que late (juego en curso) ──────────────────────────────────────
class PulseDiamond(QWidget):
    def __init__(self, size: int = 12, parent: QWidget | None = None):
        super().__init__(parent)
        self.setFixedSize(size * 2, size * 2)
        self._size = size
        self._phase = 0.0
        self._anim = ActiveTimer(self, self._tick)

    def _tick(self) -> None:
        self._phase = (self._phase + FRAME_MS / 1400) % 1.0
        self.update()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        c = QPointF(self.width() / 2, self.height() / 2)
        pulse = 0.5 + 0.5 * math.sin(self._phase * 2 * math.pi)
        paint_glow(p, c, self._size * 1.6, color("accent", int(40 + 90 * pulse)))
        p.translate(c)
        p.rotate(45)
        half = self._size / 2.6
        p.fillRect(QRectF(-half, -half, half * 2, half * 2), color("accent"))


# ── Nube de puntos (la de la landing, en chico) ──────────────────────────
GOLDEN_ANGLE = math.pi * (3 - math.sqrt(5))
PARTY = ("accent", "accent2", "text")
ANGRY = 6  # índice de color de los puntos enojados (después de los 3 de PARTY)
ANGRY_RED = "#ff6b6b"
# Enojo: cuánto tarda en enojarse, cuánto dura y cuánto en calmarse (ms)
RAGE_IN_MS, RAGE_HOLD_MS, RAGE_OUT_MS = 250, 2000, 800
RAGE_GROW = 1.25  # cuánto más grande que la forma es la bola enojada


def _smooth(x: float) -> float:
    x = min(max(x, 0.0), 1.0)
    return x * x * (3 - 2 * x)


def sphere_points(n: int) -> list[tuple[float, float, float]]:
    points = []
    for i in range(n):
        y = 1 - 2 * (i + 0.5) / n
        r = math.sqrt(1 - y * y)
        t = i * GOLDEN_ANGLE
        points.append((math.cos(t) * r, y, math.sin(t) * r))
    return points


def rounded_rect_point(rect: QRectF, radius: float, s: float) -> tuple[float, float]:
    """Punto a `s` px recorriendo el borde de un rectángulo redondeado (horario,
    desde la esquina de arriba a la izquierda). Da la vuelta sola: `s` puede ser grande."""
    r = max(0.0, min(radius, rect.width() / 2, rect.height() / 2))
    straight = (rect.width() - 2 * r, rect.height() - 2 * r)
    arc = math.pi * r / 2
    s %= 2 * (straight[0] + straight[1]) + 4 * arc or 1.0
    left, top, right, bottom = rect.left(), rect.top(), rect.right(), rect.bottom()
    starts = (
        (left + r, top),
        (right, top + r),
        (right - r, bottom),
        (left, bottom - r),
    )
    corners = (
        (right - r, top + r),
        (right - r, bottom - r),
        (left + r, bottom - r),
        (left + r, top + r),
    )
    dirs = ((1, 0), (0, 1), (-1, 0), (0, -1))
    for side in range(4):
        length = straight[side % 2]
        if s <= length:
            return starts[side][0] + dirs[side][0] * s, starts[side][1] + dirs[side][
                1
            ] * s
        s -= length
        if r and s <= arc:
            a = (side - 1) * math.pi / 2 + s / r
            return corners[side][0] + r * math.cos(a), corners[side][1] + r * math.sin(
                a
            )
        s -= arc
    return starts[0]


def text_points(text: str, n: int, gray_from: int) -> tuple[list, list[int]] | None:
    """Puntos que dibujan un texto (el logo `cl/`); los del final van en gris."""
    w, h = 700, 300
    image = QImage(w, h, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    p = QPainter(image)
    font = QFont("Cabinet Grotesk", 1)
    font.setPixelSize(230)
    font.setWeight(QFont.Weight.ExtraBold)
    p.setFont(font)
    p.setPen(Qt.GlobalColor.white)
    p.drawText(image.rect(), Qt.AlignmentFlag.AlignCenter, text)
    metrics = p.fontMetrics()
    start_x = (w - metrics.horizontalAdvance(text)) / 2
    gray_x = start_x + metrics.horizontalAdvance(text[:gray_from])
    p.end()

    pixels = [
        (x, y)
        for y in range(0, h, 3)
        for x in range(0, w, 3)
        if image.pixelColor(x, y).alpha() > 128
    ]
    if not pixels:
        return None
    xs = [x for x, _ in pixels]
    ys = [y for _, y in pixels]
    cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    scale = 2.2 / max(max(xs) - min(xs), (max(ys) - min(ys)) * 1.2)
    rnd = random.Random(7)
    points, colors = [], []
    for i in range(n):
        x, y = pixels[int(((i * 0.6180339) % 1) * len(pixels))]
        points.append(
            (
                (x - cx) * scale + rnd.uniform(-0.006, 0.006),
                -(y - cy) * scale + rnd.uniform(-0.006, 0.006),
                rnd.uniform(-0.08, 0.08),
            )
        )
        colors.append(2 if x >= gray_x else (1 if i % 9 == 0 else 0))
    return points, colors


class DotField(QWidget):
    """Puntos que arman una forma (`sphere` o `logo`), giran despacio y el mouse los empuja.

    Con `orbit` dan vueltas alrededor del rectángulo que devuelve `orbit_rect` (en
    coordenadas de este widget); mientras no haya rectángulo, arman la esfera.
    No recibe clicks: se pone detrás del contenido y lee el mouse por su cuenta.
    `burst()` los dispersa y los pinta de colores un rato (al lanzar un juego);
    `scatter()` solo los dispersa y vuelven a armarse (al cambiar de pestaña).
    `rage()` los enoja: la forma crece, se pone roja y persigue al mouse unos
    segundos; después vuelve sola y avisa con `calmed()`.
    """

    calmed = Signal()

    MOUSE_RADIUS = 90
    ORBIT_LANES = 4  # carriles alrededor de la tarjeta, de adentro hacia afuera
    PALETTE = ("accent", "accent2", "text_muted")

    def __init__(
        self,
        shape: str = "sphere",
        count: int = 520,
        center: tuple[float, float] = (0.5, 0.5),
        scale: float = 0.36,
        alpha: float = 0.8,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.center, self.scale, self.alpha = center, scale, alpha
        self._goal = (center, scale, alpha)  # a dónde va con morph()
        self.shape = shape
        self._n = count
        rnd = random.Random(3)
        self._target, self._colors = self._build_shape(shape)
        self._pos = [
            [rnd.uniform(-3, 3), rnd.uniform(-3, 3), rnd.uniform(-3, 3)]
            for _ in range(count)
        ]
        self._ease = [0.03 + rnd.random() * 0.06 for _ in range(count)]
        self._off = [[0.0, 0.0] for _ in range(count)]
        self._vel = [[0.0, 0.0] for _ in range(count)]
        self._t = 0.0
        self._party = 0.0
        self._mouse_s = [0.0, 0.0]  # mouse suavizado (-1..1), inclina la forma
        self.orbit_rect: Callable[[], QRectF | None] = lambda: None
        self.orbit_radius = 22.0
        # Por punto: dónde arranca en la vuelta (0..1), carril y fase del vaivén
        per_lane = math.ceil(count / self.ORBIT_LANES)
        self._orbit = [
            (
                (i // self.ORBIT_LANES + rnd.uniform(-0.35, 0.35)) / per_lane,
                i % self.ORBIT_LANES,
                rnd.uniform(0, math.tau),
            )
            for i in range(count)
        ]
        # Enojo: por punto, frecuencias y fase de su curva por la pantalla
        self._wild = [
            (0.5 + rnd.random() * 1.6, 0.5 + rnd.random() * 1.6, rnd.uniform(0, 6.3))
            for _ in range(count)
        ]
        self._rage_t0: float | None = None
        self._rage = 0.0  # 0 tranquilos, 1 enojados del todo
        self._rage_center = [0.0, 0.0]  # sigue al mouse con retraso
        self._buckets: dict[tuple[int, int], list[QPointF]] = {}
        self._anim = ActiveTimer(self, self._tick)

    def _build_shape(self, shape: str) -> tuple[list, list[int]]:
        if shape == "logo":
            built = text_points("cl/", self._n, gray_from=2)
            if built:
                return built
        return sphere_points(self._n), [1 if i % 6 == 0 else 0 for i in range(self._n)]

    def morph(
        self, shape: str, center: tuple[float, float], scale: float, alpha: float
    ) -> None:
        """Pasa a otra forma y a otro lugar: los puntos viajan solos hasta allá."""
        if shape != self.shape:
            self.shape = shape
            self._target, _colors = self._build_shape(shape)
        self._goal = (center, scale, alpha)

    def _approach(self) -> bool:
        """Acerca lugar, tamaño y opacidad a los de morph(). True si todavía se mueve."""
        (gx, gy), gs, ga = self._goal
        (cx, cy), s, a = self.center, self.scale, self.alpha
        k = 0.08
        self.center = (cx + (gx - cx) * k, cy + (gy - cy) * k)
        self.scale = s + (gs - s) * k
        self.alpha = a + (ga - a) * k
        return abs(gx - cx) + abs(gy - cy) + abs(gs - s) + abs(ga - a) > 0.002

    def burst(self) -> None:
        """Festejo: los puntos salen disparados y se pintan de colores."""
        self._party = 1.0
        self._push(14)

    def scatter(self) -> None:
        """Los puntos se desarman hacia afuera y vuelven a armar la forma (sin colores)."""
        self._push(24)

    def rage(self) -> bool:
        """Los enoja. False si ya estaban enojados."""
        if self._rage_t0 is not None:
            return False
        self._rage_t0 = self._t
        self._rage_center = [
            self.width() * self.center[0],
            self.height() * self.center[1],
        ]
        self._push(18)
        return True

    @property
    def angry(self) -> bool:
        return self._rage_t0 is not None

    def _update_rage(self) -> None:
        if self._rage_t0 is None:
            return
        e = self._t - self._rage_t0
        if e < RAGE_IN_MS:
            self._rage = _smooth(e / RAGE_IN_MS)
        elif e < RAGE_IN_MS + RAGE_HOLD_MS:
            self._rage = 1.0
        else:
            self._rage = 1 - _smooth((e - RAGE_IN_MS - RAGE_HOLD_MS) / RAGE_OUT_MS)
        if e > RAGE_IN_MS + RAGE_HOLD_MS + RAGE_OUT_MS:
            self._rage, self._rage_t0 = 0.0, None
            self.calmed.emit()

    def _push(self, force: float) -> None:
        """Empuja cada punto desde el centro; el resorte de `step` lo trae de vuelta."""
        for i, (x, y, _z) in enumerate(self._pos):
            dx, dy = x, -y
            d = math.hypot(dx, dy) or 1.0
            f = force + (i % 7) * 2
            self._vel[i][0] += dx / d * f
            self._vel[i][1] += dy / d * f

    def _tick(self) -> None:
        self._t += FRAME_MS
        self._party = max(0.0, self._party - FRAME_MS / 2600)
        self._update_rage()
        moving = self._approach()
        if self.step() or moving:
            self.update()

    def _orbit_target(
        self, i: int, rect: QRectF, cx: float, cy: float, size: float
    ) -> tuple[float, float, float]:
        """Dónde va el punto `i` dando vueltas a `rect`, en las unidades de la forma.
        Los carriles de adentro van más rápido y más brillantes; todos respiran un poco."""
        start, lane, phase = self._orbit[i]
        gap = 5 + lane * 5 + math.sin(self._t * 0.0015 + phase) * 1.6
        ring = rect.adjusted(-gap, -gap, gap, gap)
        radius = self.orbit_radius + gap
        perimeter = 2 * (ring.width() + ring.height())
        px, py = rounded_rect_point(
            ring, radius, start * perimeter + self._t * (0.05 - lane * 0.009)
        )
        z = (0.45, 0.0, 0.0, -0.55)[lane]
        per = 3.2 / (3.2 - z)
        return (px - cx) / (size * per), -(py - cy) / (size * per), z

    def step(self) -> bool:
        """Avanza un cuadro: los puntos van hacia la forma y el mouse los empuja.
        Devuelve si algo se movió (si no, no hace falta repintar)."""
        w, h = self.width(), self.height()
        if w < 10 or h < 10:
            return False
        cx, cy = w * self.center[0], h * self.center[1]
        size = min(w, h) * self.scale

        mouse = QPointF(self.mapFromGlobal(QCursor.pos()))
        inside = QRectF(self.rect()).contains(mouse)
        nx = (mouse.x() / w * 2 - 1) if inside else 0.0
        ny = (mouse.y() / h * 2 - 1) if inside else 0.0
        self._mouse_s[0] += (nx - self._mouse_s[0]) * 0.05
        self._mouse_s[1] += (ny - self._mouse_s[1]) * 0.05

        spin = self.shape != "logo"
        rect = self.orbit_rect() if self.shape == "orbit" else None
        if rect is not None and rect.isEmpty():
            rect = None
        ay = (self._t * 0.00012 if spin else 0.0) + self._mouse_s[0] * 0.35
        tilt = 0.0 if self.shape == "logo" else 0.3
        ax = tilt + self._mouse_s[1] * 0.18
        sa, ca, sb, cb = math.sin(ay), math.cos(ay), math.sin(ax), math.cos(ax)

        mx, my = mouse.x(), mouse.y()
        radius = self.MOUSE_RADIUS
        focal = 3.2
        buckets: dict[tuple[int, int], list[QPointF]] = {}
        party = self._party
        flick = int(self._t / 140)
        moved = 0.0
        rage = self._rage
        rc = self._rage_center
        # La bola crece y persigue al mouse (el centro lo sigue con retraso),
        # sin salirse del panel: si no, la mitad de los puntos no se ve
        grown = size * RAGE_GROW
        if rage > 0 and inside:
            rc[0] += (min(max(mx, grown), w - grown) - rc[0]) * 0.06
            rc[1] += (min(max(my, grown), h - grown) - rc[1]) * 0.06
        spread = grown * rage
        t = self._t
        jitter = random.random
        for i in range(self._n):
            if rect is not None:
                x1, y2, z2 = self._orbit_target(i, rect, cx, cy, size)
            else:
                tx, ty, tz = self._target[i]
                x1 = tx * ca + tz * sa
                z1 = -tx * sa + tz * ca
                y2 = ty * cb - z1 * sb
                z2 = ty * sb + z1 * cb
            pos = self._pos[i]
            # En órbita siguen más de cerca, si no se comen las esquinas de la tarjeta
            k = self._ease[i] * (3 if rect is not None else 1)
            moved += abs(x1 - pos[0]) + abs(y2 - pos[1])
            pos[0] += (x1 - pos[0]) * k
            pos[1] += (y2 - pos[1]) * k
            pos[2] += (z2 - pos[2]) * k
            per = focal / (focal - pos[2])
            sx = cx + pos[0] * size * per
            sy = cy - pos[1] * size * per

            off, vel = self._off[i], self._vel[i]
            if inside:
                dx, dy = sx + off[0] - mx, sy + off[1] - my
                d2 = dx * dx + dy * dy
                if d2 < radius * radius:
                    d = math.sqrt(d2) or 1.0
                    f = (1 - d / radius) * 2.2
                    vel[0] += dx / d * f
                    vel[1] += dy / d * f
            vel[0] = (vel[0] - off[0] * 0.05) * 0.87
            vel[1] = (vel[1] - off[1] * 0.05) * 0.87
            off[0] += vel[0]
            off[1] += vel[1]
            moved += abs(vel[0]) + abs(vel[1])
            sx += off[0]
            sy += off[1]
            if rage > 0:  # cada uno da vueltas a su velocidad y a su radio, temblando
                fx, fy, phase = self._wild[i]
                angle = t * 0.0016 * fx + phase
                reach = 0.3 + 0.7 * abs(math.sin(t * 0.0019 * fy + phase * 1.7))
                tx = rc[0] + spread * reach * math.cos(angle)
                ty = rc[1] + spread * reach * math.sin(angle)
                sx += (tx + (jitter() - 0.5) * 6 - sx) * rage
                sy += (ty + (jitter() - 0.5) * 6 - sy) * rage
            if sx < -4 or sx > w + 4 or sy < -4 or sy > h + 4:
                continue

            ci = self._colors[i]
            if party > 0.05:
                ci = 3 + (i + flick) % 3
            if rage > 0.2 and i % 6:
                ci = ANGRY
            depth = 0 if per < 0.9 else (1 if per < 1.05 else 2)
            buckets.setdefault((ci, depth), []).append(QPointF(sx, sy))
        self._buckets = buckets
        return spin or party > 0 or rage > 0 or moved > 0.5

    def _color(self, ci: int, alpha: int) -> QColor:
        if ci == ANGRY:
            c = QColor(ANGRY_RED)
            c.setAlpha(alpha)
            return c
        return color(self.PALETTE[ci] if ci < 3 else PARTY[ci - 3], alpha)

    def paintEvent(self, _event):
        p = QPainter(self)
        boost = self._party * 0.4 + self._rage
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        for (ci, depth), points in self._buckets.items():
            alpha = (0.28, 0.55, 0.95)[depth] * min(1.0, self.alpha + boost)
            pen = QPen(self._color(ci, int(255 * alpha)), (1.4, 1.8, 2.3)[depth])
            pen.setCapStyle(Qt.PenCapStyle.SquareCap)
            p.setPen(pen)
            p.drawPoints(points)
