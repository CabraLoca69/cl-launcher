import logging
import random
import sys
import threading
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from PySide6.QtCore import (
    QAbstractAnimation,
    QEasingCurve,
    QObject,
    QPoint,
    QPointF,
    QPropertyAnimation,
    QRectF,
    QSize,
    QSizeF,
    Qt,
    QThread,
    QTimer,
    Signal,
)
from PySide6.QtGui import QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFrame,
    QGraphicsOpacityEffect,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QTabWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

# --------- imports internos -------
from data_access.cloudsync import call_merge, login_and_sync
from data_access.datafiles import ICONS, store
from data_access.store import Session
from helpers.data_manager import DataManager
from helpers.file_manager import FileManager
from helpers.games_launcher import GameLauncherController
from helpers.qicon_utils import load_qicon
from helpers.safe_threading import safe_thread
from platform_adapters.platform_handler import PlatformHandler

from . import brand, easter_eggs
from .qt_menus_renderer import QtMenuRenderer
from .qt_popups import CloseOnClickOutside, ConfirmDialog, CustomPopupMenu, InputDialog
from .themes import DEFAULT_THEME, find_theme, list_themes, stylesheet
from .ui_handler import get_event_bus

logger = logging.getLogger(__name__)

LIVE_REFRESH_MS = 5000  # refresco del detalle de un juego que está corriendo
EXTERNAL_POLL_MS = 3000  # búsqueda de juegos lanzados desde accesos directos
FADE_MS = 180  # fundido al cambiar de juego en el panel derecho
STATUS_HIDE_MS = 6000  # cuánto queda a la vista el resultado de un escaneo
PROGRESS_MS = 80  # cada cuánto se refresca la carpeta que se está escaneando
SCAN_CANCELLED = "✗ escaneo cancelado, no se guardó nada"
EMPTY_HINT = "Elegí una carpeta con juegos y el launcher arranca a contar tus horas."
PATH_ROLE = Qt.ItemDataRole.UserRole  # ruta del exe guardada en cada ítem de la lista

# Ruta del exe → ícono ya cargado. Lo comparten las pestañas: al reconstruir una
# (recargar, propiedades) los íconos no se vuelven a extraer.
_ICONS: dict[str, QIcon] = {}
# Archivo de ícono -> QIcon: los juegos sin ícono comparten no_icon.ico y leerlo
# (y convertirlo a png en Linux) por cada uno traba la ventana con miles de juegos.
_ICON_FILES: dict[str, QIcon] = {}


def _icon_from_file(icon_file: str) -> QIcon:
    icon = _ICON_FILES.get(icon_file)
    if icon is None:
        icon = _ICON_FILES[icon_file] = load_qicon(icon_file)
    return icon


# ===========================================================================
# Tareas en segundo plano
# ===========================================================================
class _Worker(QObject):
    done = Signal(object)
    progress = Signal(object)
    failed = Signal()

    def __init__(self, job: Callable, cancelled: Callable[[], bool]):
        super().__init__()
        self._job = job
        self._cancelled = cancelled

    def run(self) -> None:
        try:
            result = self._job(self.progress.emit, self._cancelled)
        except Exception:
            logger.exception("Falló una tarea en segundo plano")
            self.failed.emit()
            return
        self.done.emit(result)


class BackgroundTask(QObject):
    """Corre `job(report, cancelled)` en otro hilo, así la ventana no se congela.

    `done(resultado)`, `progress(lo que se pase a report)` y `failed()` llegan en el
    hilo de la UI: se pueden conectar a cualquier función. La tarea cuelga de la app
    y no de un widget, porque el widget se puede borrar con el hilo andando;
    `cancel()` hace que `cancelled()` dé True para que el job corte cuando pueda.
    """

    done = Signal(object)
    progress = Signal(object)
    failed = Signal()

    def __init__(self, job: Callable[[Callable, Callable[[], bool]], Any]):
        app = QApplication.instance()
        assert app is not None, "las tareas necesitan la QApplication creada"
        super().__init__(app)
        self._stop = threading.Event()
        self._thread = QThread(self)
        self._worker = _Worker(job, self._stop.is_set)
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        # De señal a señal: se vuelven a emitir desde este objeto, en el hilo de la UI
        self._worker.done.connect(self.done)
        self._worker.progress.connect(self.progress)
        self._worker.failed.connect(self.failed)
        self._worker.done.connect(self._thread.quit)
        self._worker.failed.connect(self._thread.quit)
        self._thread.finished.connect(self._finish)
        app.aboutToQuit.connect(self._shutdown)

    def start(self) -> "BackgroundTask":
        _RUNNING_TASKS.add(self)
        self._thread.start()
        return self

    def cancel(self) -> None:
        self._stop.set()

    def is_cancelled(self) -> bool:
        return self._stop.is_set()

    def _finish(self) -> None:
        _RUNNING_TASKS.discard(self)
        self._worker.deleteLater()
        self.deleteLater()

    def _shutdown(self) -> None:
        self.cancel()
        self._thread.quit()
        self._thread.wait()


# Referencia a las tareas en curso, para que Python no las junte con el hilo andando
_RUNNING_TASKS: set[BackgroundTask] = set()


class ScanStatus(QWidget):
    """Línea de consola del escaneo: `◆ $ scan …/common/Valheim  ^C cancelar` mientras
    busca, `✓ 3 juegos · steam` al terminar (y se va sola).

    `run` corre el escaneo en otro hilo y es dueña de la tarea: el botón la cancela.
    El progreso puede llegar miles de veces por segundo: el texto se actualiza a lo
    sumo cada PROGRESS_MS, con la última carpeta que llegó y cuántas van.
    Con `bar=True` es la barra de ancho completo del pie de la ventana.
    """

    def __init__(self, parent: QWidget | None = None, bar: bool = False):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(*((20, 6, 20, 6) if bar else (0, 0, 0, 0)))
        layout.setSpacing(4)
        if bar:
            self.setObjectName("scanBar")
            self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.diamond = brand.PulseDiamond(6)
        self.label = QLabel()
        self.label.setObjectName("scanStatus")
        self.cancel_btn = QPushButton("^C cancelar")
        self.cancel_btn.setObjectName("scanCancel")
        self.cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.cancel_btn.setToolTip("Cortar el escaneo sin guardar nada (Ctrl+C)")
        self.cancel_btn.clicked.connect(self._on_cancel)
        # Ctrl+C como en la terminal, solo mientras escanea. En un campo de texto con
        # foco (buscador, notas) gana el campo y copia como siempre.
        self.cancel_shortcut = QShortcut(QKeySequence("Ctrl+C"), self)
        self.cancel_shortcut.activated.connect(self._on_cancel)
        self.cancel_shortcut.setEnabled(False)
        self.count_label = QLabel()
        self.count_label.setObjectName("scanCount")
        layout.addWidget(self.diamond)
        layout.addWidget(self.label)
        if bar:
            layout.addStretch()
        layout.addSpacing(10)
        layout.addWidget(self.count_label)
        layout.addSpacing(6)
        layout.addWidget(self.cancel_btn)
        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self._rest)
        self._notice = ""
        self._pending: str | None = None
        self._count = 0
        self._progress_timer = QTimer(self)
        self._progress_timer.setInterval(PROGRESS_MS)
        self._progress_timer.timeout.connect(self._show_pending)
        self._task: BackgroundTask | None = None
        self.hide()

    def run(
        self,
        what: str,
        job: Callable[[Callable, Callable[[], bool]], Any],
        on_done: Callable[[Any], None],
        on_end: Callable[[], None],
    ) -> None:
        """Escanea `what` con `job(report, cancelled)`. `on_end()` se llama siempre al
        terminar; `on_done(resultado)` solo si no se canceló ni falló."""
        self.start(what)
        task = self._task = BackgroundTask(job)
        task.progress.connect(self.progress)
        self.cancel_shortcut.setEnabled(True)

        def finished(result) -> None:
            self._task = None
            self.cancel_shortcut.setEnabled(False)
            on_end()
            if task.is_cancelled():
                self.finish(SCAN_CANCELLED)
            else:
                on_done(result)

        def failed() -> None:
            self._task = None
            self.cancel_shortcut.setEnabled(False)
            on_end()
            self.finish("✗ no se pudo escanear (ver el log)")

        task.done.connect(finished)
        task.failed.connect(failed)
        task.start()

    def start(self, text: str) -> None:
        self._hide_timer.stop()
        self._pending = None
        self._count = 0
        self.label.setText(f"$ scan {text}")
        self.count_label.clear()
        self.count_label.show()
        self.diamond.show()
        self.cancel_btn.show()
        self._progress_timer.start()
        self.show()

    def progress(self, folder: str) -> None:
        self._pending = folder
        self._count += 1

    def _show_pending(self) -> None:
        if self._pending is not None:
            self.label.setText(f"$ scan {_short_path(self._pending)}")
            self.count_label.setText(_folders_text(self._count))
            self._pending = None

    def _on_cancel(self) -> None:
        if self._task is None:
            return
        self._task.cancel()
        self._progress_timer.stop()
        self.cancel_btn.hide()
        self.label.setText("^C  cancelando…")

    def finish(self, text: str) -> None:
        self._show_text(text)
        self._hide_timer.start(STATUS_HIDE_MS)

    def set_notice(self, text: str) -> None:
        """Aviso fijo: queda hasta que se cambie (`""` lo saca). Un escaneo o un mensaje
        lo tapan mientras duran, y después vuelve."""
        self._notice = text
        busy = self._task is not None or self._progress_timer.isActive()
        if not busy and not self._hide_timer.isActive():
            self._rest()

    def _rest(self) -> None:
        """Lo que se ve cuando no hay escaneo ni mensaje: el aviso fijo, o nada."""
        if self._notice:
            self._show_text(self._notice)
        else:
            self.hide()

    def _show_text(self, text: str) -> None:
        self._progress_timer.stop()
        self.diamond.hide()
        self.cancel_btn.hide()
        self.count_label.hide()
        self.label.setText(text)
        self.show()


def _short_path(folder: str) -> str:
    """`/home/vos/Games/steam/steamapps` → `…/steam/steamapps`."""
    parts = Path(folder).parts
    return folder if len(parts) <= 3 else "…/" + "/".join(parts[-2:])


def _folders_text(count: int) -> str:
    """`1` → `1 carpeta`, `1234` → `1.234 carpetas`."""
    return f"{count:,}".replace(",", ".") + (" carpeta" if count == 1 else " carpetas")


def _new_games_text(added: int) -> str:
    if added <= 0:
        return "✓ sin juegos nuevos"
    return (
        f"✓ {added} juego{'s' if added != 1 else ''} nuevo{'s' if added != 1 else ''}"
    )


def fade_in(widget: QWidget) -> None:
    """Muestra el widget con un fundido desde transparente."""
    effect = QGraphicsOpacityEffect(widget)
    widget.setGraphicsEffect(effect)
    anim = QPropertyAnimation(effect, b"opacity", widget)
    anim.setDuration(FADE_MS)
    anim.setStartValue(0.0)
    anim.setEndValue(1.0)
    anim.setEasingCurve(QEasingCurve.Type.OutCubic)

    def done():
        # Sin efecto, el widget se dibuja normal (el efecto cuesta en cada repintado).
        # Si arrancó otro fundido mientras tanto, no se lo pisa.
        if widget.graphicsEffect() is effect:
            widget.setGraphicsEffect(None)

    anim.finished.connect(done)
    anim.start(QAbstractAnimation.DeletionPolicy.DeleteWhenStopped)


def apply_theme(theme_id: str) -> None:
    app = QApplication.instance()
    if isinstance(app, QApplication):
        theme = find_theme(theme_id)
        if theme is not None:
            brand.set_palette(theme.colors)  # para lo que se pinta a mano
        app.setStyleSheet(stylesheet(theme_id))
        for widget in app.topLevelWidgets():
            widget.update()


# Barra de juegos en curso, abajo en el mainwindow (como una línea de consola)
class SessionsBar(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("sessionsBar")
        # (plataforma, juego) -> dict con widgets + start_time
        self.sessions: dict[tuple[str, str], dict] = {}
        self.layout_ = QVBoxLayout(self)
        self.layout_.setContentsMargins(20, 6, 20, 6)
        self.layout_.setSpacing(0)
        self.hide()  # arranca oculta, como en tk

        bus = get_event_bus()
        bus.game_started.connect(self.add_session)
        bus.game_closed.connect(self.remove_session)

        self.timer = QTimer(self)
        self.timer.timeout.connect(self._update_labels)
        self.timer.start(30000)

    def add_session(self, platform_name, game_name):
        key = (platform_name, game_name)
        if key in self.sessions:
            return

        frame = QFrame()
        frame.setObjectName("sessionBarFrame")
        frame_layout = QHBoxLayout(frame)
        frame_layout.setContentsMargins(0, 6, 0, 6)
        frame_layout.setSpacing(12)

        frame_layout.addWidget(brand.PulseDiamond(10))

        tag = QLabel(f"[ EN CURSO ]  {platform_name}")
        tag.setObjectName("sessionBarTag")
        brand.tracked(tag, 10, upper=True)
        frame_layout.addWidget(tag)

        name_label = QLabel(game_name)
        name_label.setObjectName("sessionBarName")
        frame_layout.addWidget(name_label)

        frame_layout.addStretch()

        time_label = QLabel()
        time_label.setObjectName("sessionBarTime")
        frame_layout.addWidget(time_label)

        close_btn = QPushButton("Cerrar juego")
        close_btn.setObjectName("btnDanger")
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.clicked.connect(
            lambda: GameLauncherController().force_close_game(platform_name, game_name)
        )
        frame_layout.addWidget(close_btn)

        self.layout_.addWidget(frame)

        session = store.open_session_for(platform_name, game_name)
        start_time = (
            datetime.fromisoformat(session.started_at) if session else datetime.now()
        )

        self.sessions[key] = {
            "start_time": start_time,
            "time_label": time_label,
            "frame": frame,
        }

        if len(self.sessions) == 1:
            self.show()

        self._update_labels()

    def remove_session(self, platform_name, game_name):
        session = self.sessions.pop((platform_name, game_name), None)
        if session:
            session["frame"].deleteLater()
        if not self.sessions:
            self.hide()

    def _update_labels(self):
        for session in self.sessions.values():
            elapsed = datetime.now() - session["start_time"]
            session["time_label"].setText(
                f"$ uptime  {brand.duration_text(elapsed.total_seconds())}"
            )


def _hours_text(seconds: float) -> str:
    return f"{round(seconds / 3600, 2)} hs"


def _hero_title(text: str) -> QWidget:
    """Título grande de la marca con el asterisco lima de remate."""
    box = QWidget()
    layout = QHBoxLayout(box)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(4)
    title = QLabel(text)
    title.setObjectName("heroTitle")
    brand.tracked(title, -4)
    star = QLabel("*")
    star.setObjectName("heroStar")
    star.setAlignment(Qt.AlignmentFlag.AlignTop)
    layout.addWidget(title)
    layout.addWidget(star)
    layout.addStretch()
    return box


def _layered(background: QWidget, content: QWidget) -> QGridLayout:
    """Pone `content` encima de `background`, ocupando el mismo lugar."""
    grid = QGridLayout()
    grid.setContentsMargins(0, 0, 0, 0)
    grid.addWidget(background, 0, 0)
    grid.addWidget(content, 0, 0)
    return grid


# Inicio de una plataforma: favoritos sobre la nube de puntos
class FavoritesPanel(QWidget):
    """
    Muestra los juegos favoritos de la plataforma con ícono, nombre,
    horas totales y botón de play rápido.
    Se refresca llamando a refresh() (ej: al marcar/desmarcar favorito).
    """

    def __init__(self, platform_name: str, parent=None):
        super().__init__(parent)
        self.platform_name = platform_name
        self.setObjectName("favoritesPanel")

        root = QVBoxLayout(self)
        root.setContentsMargins(40, 34, 40, 20)
        root.setSpacing(6)

        root.addWidget(brand.eyebrow("01", f"Favoritos  ·  {platform_name}"))
        root.addSpacing(6)
        root.addWidget(_hero_title("Tus favoritos"))
        sub = QLabel("Lo que más jugás, a un click. Marcá un juego con ★ para sumarlo.")
        sub.setObjectName("heroSub")
        root.addWidget(sub)
        root.addSpacing(18)

        # Área scrolleable para las filas
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setMaximumWidth(560)

        self._container = QWidget()
        self._list_layout = QVBoxLayout(self._container)
        self._list_layout.setContentsMargins(0, 0, 8, 0)
        self._list_layout.setSpacing(8)
        self._list_layout.addStretch()

        scroll.setWidget(self._container)
        root.addWidget(scroll, stretch=1)

        self._icon_labels: dict[str, QLabel] = {}  # ruta del exe -> ícono de su fila
        self.refresh()

    # ------------------------------------------------------------------
    def refresh(self):
        """Limpiar y repoblar la lista de favoritos."""
        # Borrar filas anteriores (respetando el stretch final)
        while self._list_layout.count() > 1:
            item = self._list_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self._icon_labels.clear()

        favorites = store.list_favorites(self.platform_name)

        if not favorites:
            lbl = QLabel("$ ls ~/favoritos  →  todavía no hay nada acá")
            lbl.setObjectName("emptyHint")
            self._list_layout.insertWidget(0, lbl)
            return

        for i, game in enumerate(favorites):
            self._list_layout.insertWidget(i, self._build_row(game.name, game.path))

    def set_icon(self, path: str, icon: QIcon | None) -> None:
        label = self._icon_labels.get(path)
        if label is not None and icon is not None and not icon.isNull():
            label.setPixmap(icon.pixmap(28, 28))

    # ------------------------------------------------------------------
    def _build_row(self, game_name: str, path: str) -> QWidget:
        row = QWidget()
        row.setObjectName("favoriteRow")
        layout = QHBoxLayout(row)
        layout.setContentsMargins(14, 10, 10, 10)
        layout.setSpacing(12)

        # Ícono
        icon_label = QLabel()
        icon_label.setFixedSize(28, 28)
        icon_label.setScaledContents(True)
        self._icon_labels[path] = icon_label
        self.set_icon(path, _ICONS.get(path))  # si falta, llega con los de la pestaña

        layout.addWidget(icon_label)

        # Nombre
        name_lbl = QLabel(game_name)
        name_lbl.setObjectName("favoriteGameName")
        layout.addWidget(name_lbl)

        layout.addStretch()

        # Horas totales
        hours_lbl = QLabel(
            _hours_text(store.total_seconds(self.platform_name, game_name))
        )
        hours_lbl.setObjectName("favoriteGameHours")
        layout.addWidget(hours_lbl)

        # Botón play
        btn_play = QPushButton("▶")
        btn_play.setObjectName("btnPlaySmall")
        btn_play.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_play.setToolTip(f"Jugar {game_name}")
        # Captura del nombre en el closure
        btn_play.clicked.connect(lambda _=False, n=game_name: self._launch(n))
        layout.addWidget(btn_play)

        return row

    def _launch(self, game_name: str):
        GameLauncherController().launch_game(game_name, self.platform_name)


def _stat(label_text: str, value_name: str = "statValue") -> tuple[QWidget, QLabel]:
    """Un número grande con su etiqueta técnica abajo."""
    box = QWidget()
    layout = QVBoxLayout(box)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(0)
    value = QLabel()
    value.setObjectName(value_name)
    brand.tracked(value, -2)
    label = QLabel(label_text)
    label.setObjectName("statLabel")
    brand.tracked(label, 14, upper=True)
    layout.addWidget(value)
    layout.addWidget(label)
    return box, value


def _divider() -> QFrame:
    line = QFrame()
    line.setObjectName("statDivider")
    return line


# Panel de detalles de un juego (panel derecho)
class GameDetailPanel(QWidget):
    context_menu_requested = Signal(QPoint, bool)
    toggle_favorites = Signal(str)  # game_name

    def __init__(self, platform_name: str, parent=None):
        super().__init__(parent)
        self.platform_name = platform_name
        self.current_game: str | None = None
        self.setObjectName("gameDetailPanel")

        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(28, 24, 28, 0)
        root_layout.setSpacing(0)

        # ── Tarjeta principal: nombre, números y acciones ────────────────
        card = self.card = brand.GlowCard()
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(32, 26, 32, 36)
        card_layout.setSpacing(0)

        head = QHBoxLayout()
        head.setSpacing(12)
        self.icon_label = QLabel()
        self.icon_label.setFixedSize(32, 32)
        self.icon_label.setScaledContents(True)
        head.addWidget(self.icon_label)
        head.addWidget(brand.eyebrow("02", f"Juego  ·  {platform_name}"), stretch=1)
        self.steam_tag = QLabel()
        self.steam_tag.setObjectName("steamTag")
        self.steam_tag.setToolTip("Steam ID del juego")
        brand.tracked(self.steam_tag, 14, upper=True)
        self.steam_tag.hide()
        head.addWidget(self.steam_tag)
        card_layout.addLayout(head)
        card_layout.addSpacing(10)

        self.name_label = QLabel()
        self.name_label.setObjectName("gameTitle")
        self.name_label.setWordWrap(True)
        brand.tracked(self.name_label, -4)
        card_layout.addWidget(self.name_label)
        card_layout.addSpacing(18)

        stats = QHBoxLayout()
        stats.setSpacing(24)
        hours_box, self.hours_label = _stat("Horas jugadas")
        last_box, self.last_label = _stat("Última vez")
        self.live_box, live_value = _stat("Estado", "statValueLive")
        live_value.setText("En curso")
        self.live_divider = _divider()
        for widget in (
            hours_box,
            _divider(),
            last_box,
            self.live_divider,
            self.live_box,
        ):
            stats.addWidget(widget)
        stats.addStretch()
        card_layout.addLayout(stats)
        card_layout.addSpacing(24)

        actions = QHBoxLayout()
        actions.setSpacing(10)
        self.btn_play = brand.GlowButton("▶   Jugar")
        self.btn_play.setObjectName("btnPlay")
        self.btn_play.setFixedHeight(48)
        self.btn_play.clicked.connect(self._launch_game)
        actions.addWidget(self.btn_play)
        actions.addStretch()

        # Botones derecha
        self.btn_notes = QPushButton("✎")
        self.btn_favorite = QPushButton("★")
        self.btn_settings = QPushButton("⋯")
        for btn, tip in (
            (self.btn_notes, "Notas"),
            (self.btn_favorite, "Favorito"),
            (self.btn_settings, "Más opciones"),
        ):
            btn.setObjectName("btnIconAction")
            btn.setToolTip(tip)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            actions.addWidget(btn)

        self.btn_notes.clicked.connect(self._open_notes)
        self.btn_favorite.clicked.connect(self._toggle_favorites)
        self.btn_settings.clicked.connect(self._show_props_menu)
        card_layout.addLayout(actions)

        root_layout.addWidget(card)
        root_layout.addSpacing(26)

        # ── Área de sesiones (scrolleable) ──────────────────────────────
        self.sessions_label = brand.eyebrow("03", "Últimas sesiones")
        root_layout.addWidget(self.sessions_label)
        root_layout.addSpacing(8)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)

        self.sessions_container = QWidget()
        self.sessions_layout = QVBoxLayout(self.sessions_container)
        self.sessions_layout.setContentsMargins(0, 0, 8, 16)
        self.sessions_layout.setSpacing(0)
        self.sessions_layout.addStretch()

        scroll.setWidget(self.sessions_container)
        root_layout.addWidget(scroll, stretch=1)

        self._icon: QIcon | None = None
        # Mientras el juego mostrado corre, refresca horas y sesiones
        self._live_timer = QTimer(self)
        self._live_timer.timeout.connect(self._refresh_if_running)
        self._live_timer.start(LIVE_REFRESH_MS)

    def _refresh_if_running(self):
        if self.current_game and store.open_session_for(
            self.platform_name, self.current_game
        ):
            self.show_game(self.current_game, self._icon)

    # ------------------------------------------------------------------
    # API pública: actualizar el panel con un juego nuevo
    # ------------------------------------------------------------------
    def show_game(self, game_name: str, icon: QIcon | None = None):
        self.current_game = game_name

        self.name_label.setText(game_name)
        self.hours_label.setText(
            _hours_text(store.total_seconds(self.platform_name, game_name))
        )

        running = store.open_session_for(self.platform_name, game_name) is not None
        self.live_box.setVisible(running)
        self.live_divider.setVisible(running)

        self.set_icon(icon)
        self.sync_favorite()
        self.sync_steam_id()

        # Sesiones
        sessions = store.recent_sessions(self.platform_name, game_name)
        self.last_label.setText(_last_played(sessions))
        self._populate_sessions(sessions)

    def set_icon(self, icon: QIcon | None) -> None:
        """También se llama sola cuando el ícono termina de cargarse en otro hilo."""
        self._icon = icon
        if icon and not icon.isNull():
            self.icon_label.setPixmap(icon.pixmap(32, 32))
            self.icon_label.show()
        else:
            self.icon_label.clear()
            self.icon_label.hide()

    def sync_steam_id(self) -> None:
        """Etiqueta `STEAM · 892970` si el juego tiene Steam ID."""
        game = store.get_game(self.platform_name, self.current_game or "")
        appid = game.steam_appid if game else None
        self.steam_tag.setText(f"Steam  ·  {appid}" if appid else "")
        self.steam_tag.setVisible(bool(appid))

    def sync_favorite(self) -> None:
        """Pinta la estrella en lima si el juego es favorito."""
        game = store.get_game(self.platform_name, self.current_game or "")
        active = bool(game and game.favorite)
        self.btn_favorite.setProperty("active", active)
        self.btn_favorite.setToolTip(
            "Quitar de favoritos" if active else "Agregar a favoritos"
        )
        self.btn_favorite.style().unpolish(self.btn_favorite)
        self.btn_favorite.style().polish(self.btn_favorite)

    # ------------------------------------------------------------------
    # Poblar lista de sesiones
    # ------------------------------------------------------------------
    def _populate_sessions(self, sessions: list[Session]):
        # Limpiar sesiones anteriores (sin tocar el stretch del final)
        while self.sessions_layout.count() > 1:
            item = self.sessions_layout.takeAt(0)
            widget = item.widget() if item else None
            if widget:
                widget.deleteLater()

        if not sessions:
            empty = QLabel("$ tail sesiones.log  →  sin sesiones registradas")
            empty.setObjectName("emptyHint")
            self.sessions_layout.insertWidget(0, empty)
            return

        # Las legacy (cientos de horas importadas) no entran en la escala: aplastarían las reales.
        real = [s.duration_s for s in sessions if s.kind != "legacy"]
        longest = max(real, default=0) or 1
        for i, session in enumerate(
            sessions
        ):  # ya vienen de la más nueva a la más vieja
            fraction = (
                None if session.kind == "legacy" else session.duration_s / longest
            )
            row = self._build_session_row(session, fraction)
            self.sessions_layout.insertWidget(i, row)

    def _build_session_row(self, session: Session, fraction: float | None) -> QWidget:
        """Fila de una sesión; `fraction` None (horas legacy) va sin barra."""
        row = QWidget()
        row.setObjectName("sessionRow")
        layout = QHBoxLayout(row)
        layout.setContentsMargins(4, 9, 4, 9)
        layout.setSpacing(14)

        prompt = QLabel("→")
        prompt.setObjectName("sessionPrompt")

        lbl_date = QLabel(_session_label(session))
        lbl_date.setObjectName("sessionDate")

        bar = QWidget()
        bar_layout = QHBoxLayout(bar)
        bar_layout.setContentsMargins(0, 0, 0, 0)
        bar_layout.setSpacing(0)
        parts: tuple[str, ...] = ()
        if fraction is not None:
            # mínimo un bloque: una sesión corta nunca queda vacía
            blocks = max(fraction, 1 / 16) if session.duration_s > 0 else 0
            parts = brand.progress_bar(blocks, 16)
        for text, name in zip(parts, ("sessionBar", "sessionBarOff")):
            part = QLabel(text)
            part.setObjectName(name)
            part.setVisible(bool(text))
            bar_layout.addWidget(part)

        lbl_dur = QLabel(brand.duration_text(session.duration_s))
        lbl_dur.setObjectName("sessionDuration")
        lbl_dur.setAlignment(Qt.AlignmentFlag.AlignRight)
        lbl_dur.setMinimumWidth(110)

        layout.addWidget(prompt)
        layout.addWidget(lbl_date)
        layout.addStretch()
        layout.addWidget(bar)
        layout.addWidget(lbl_dur)

        return row

    # ------------------------------------------------------------------
    # Acciones de los botones
    # ------------------------------------------------------------------
    def _launch_game(self):
        if self.current_game:
            GameLauncherController().launch_game(self.current_game, self.platform_name)

    def _open_notes(self):
        game = store.get_game(self.platform_name, self.current_game or "")
        if game is None:
            return
        store.set_notes(
            self.platform_name, game.name, NotesDialog.ask(self, game.name, game.notes)
        )

    def _toggle_favorites(self):
        self.toggle_favorites.emit(self.current_game)

    def _show_props_menu(self):
        global_pos = self.btn_settings.mapToGlobal(
            self.btn_settings.rect().bottomRight()
        )

        self.context_menu_requested.emit(global_pos, True)


# arbol deseleccionable
class ClearableTreeWidget(QTreeWidget):
    cleared = Signal()  # se emite cuando el usuario hace click en vacío

    def mousePressEvent(self, event):
        item = self.itemAt(event.pos())
        if item is None:
            self.clearSelection()
            self.setCurrentItem(None)
            self.cleared.emit()
        super().mousePressEvent(event)


FAVORITES_PAGE, DETAIL_PAGE = 0, 1
DOTS_SHAPE = {FAVORITES_PAGE: "sphere", DETAIL_PAGE: "orbit"}
DOTS_LAYOUT: dict[int, dict] = {
    FAVORITES_PAGE: {"center": (0.8, 0.5), "scale": 0.32, "alpha": 0.8},
    DETAIL_PAGE: {"center": (0.5, 0.3), "scale": 0.26, "alpha": 0.6},
}


# Tab de una plataforma: sidebar + panel derecho con QStackedWidget
class PlatformTab(QWidget):
    console = Signal(str)  # mensaje para la barra de consola de la ventana

    def __init__(self, platform_name: str, parent=None):
        super().__init__(parent)
        self.platform_name = platform_name
        self._joke: str | None = None
        self.file_manager = FileManager()
        GameLauncherController().register_ui(self.platform_name, self)
        self._all_games: list[dict] = []
        self._items: dict[str, QTreeWidgetItem] = {}  # ruta del exe -> su fila
        self._icons_task: BackgroundTask | None = None

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        sidebar = self._build_sidebar()
        sidebar.setFixedWidth(280)

        self.right_stack = QStackedWidget()
        self.detail_panel = GameDetailPanel(platform_name, self)
        self.favorites_panel = FavoritesPanel(platform_name)
        self.right_stack.addWidget(self.favorites_panel)  # FAVORITES_PAGE
        self.right_stack.addWidget(self.detail_panel)  # DETAIL_PAGE

        # La nube de puntos vive detrás de los dos paneles y viaja entre ellos
        self.dots = brand.DotField("sphere", **DOTS_LAYOUT[FAVORITES_PAGE])
        self.dots.orbit_rect = self._card_rect
        self.dots.orbit_radius = brand.GlowCard.RADIUS
        right = QWidget()
        right.setLayout(_layered(self.dots, self.right_stack))
        get_event_bus().game_started.connect(self._celebrate)
        get_event_bus().game_failed.connect(self._launch_failed)

        layout.addWidget(sidebar)
        layout.addWidget(right)

        self.games_tree.itemClicked.connect(self._on_game_clicked)
        self.games_tree.itemDoubleClicked.connect(self._on_game_double_clicked)
        self.games_tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.games_tree.customContextMenuRequested.connect(self._on_game_right_click)

        supr_shortcut = QShortcut(QKeySequence("Delete"), self.games_tree)
        supr_shortcut.activated.connect(self._confirm_remove_selected)
        for key in ("Return", "Enter"):
            QShortcut(QKeySequence(key), self.games_tree).activated.connect(
                self._launch_selected
            )

        self.detail_panel.context_menu_requested.connect(
            lambda global_pos, btn_props: self.show_game_menu(
                self.detail_panel.current_game,
                global_pos,
                btn_props,
                align_right=True,
            )
        )

        self.detail_panel.toggle_favorites.connect(self.toggle_favorite)

    # ------------------------------------------------------------------
    def _build_sidebar(self):
        sidebar = QWidget()
        sidebar.setObjectName("sidebar")
        layout = QVBoxLayout(sidebar)
        layout.setContentsMargins(16, 18, 12, 14)
        layout.setSpacing(12)

        self.search_bar = QLineEdit()
        self.search_bar.setPlaceholderText("Buscar juegos…")
        self.search_bar.setClearButtonEnabled(True)
        self.search_bar.textChanged.connect(self._filter_games)
        layout.addWidget(self.search_bar)

        self.games_count = brand.eyebrow("00", "Juegos")
        self.games_count.setContentsMargins(4, 4, 0, 0)
        layout.addWidget(self.games_count)

        self.games_tree = ClearableTreeWidget()
        self.games_tree.cleared.connect(lambda: self._show_panel(FAVORITES_PAGE))
        self.games_tree.setHeaderLabels(["Juegos"])
        self.games_tree.setHeaderHidden(True)
        self.games_tree.setColumnCount(1)
        self.games_tree.setIndentation(0)
        self.games_tree.setRootIsDecorated(False)
        self.games_tree.setIconSize(QSize(22, 22))
        self.games_tree.setCursor(Qt.CursorShape.PointingHandCursor)
        layout.addWidget(self.games_tree, stretch=1)

        btn_add = QPushButton("+  Agregar juego")
        btn_add.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_add.clicked.connect(self.add_exe)
        layout.addWidget(btn_add)

        return sidebar

    def _update_count(self) -> None:
        """`24 · JUEGOS`; mientras se busca, cuántos coinciden."""
        tree = self.games_tree
        total = tree.topLevelItemCount()
        shown = sum(not tree.topLevelItem(i).isHidden() for i in range(total))
        label = "Juegos" if shown == total else f"de {total} juegos"
        self.games_count.findChild(QLabel, "eyebrowNum").setText(f"{shown:02d}")
        self.games_count.text_label.setText(f"  ·  {label}")

    def _on_game_clicked(self, item: QTreeWidgetItem, _col: int):
        name = item.text(0)
        changed = name != self.detail_panel.current_game
        self.detail_panel.show_game(name, item.icon(0))
        if changed or self.right_stack.currentIndex() != DETAIL_PAGE:
            self._show_panel(DETAIL_PAGE)

    def _show_panel(self, page: int):
        """Cambia el panel derecho (favoritos / detalle) con un fundido; la nube de
        puntos se va acomodando: esfera en favoritos, girando alrededor de la tarjeta
        en el detalle."""
        self.right_stack.setCurrentIndex(page)
        fade_in(self.right_stack.currentWidget())
        self.dots.morph(DOTS_SHAPE[page], **DOTS_LAYOUT[page])

    def _card_rect(self) -> QRectF:
        """La tarjeta del detalle, en coordenadas de la nube de puntos."""
        card = self.detail_panel.card
        top_left = self.dots.mapFromGlobal(card.mapToGlobal(QPoint(0, 0)))
        return QRectF(QPointF(top_left), QSizeF(card.size()))

    def _celebrate(self, platform_name: str, _game_name: str) -> None:
        if platform_name == self.platform_name:
            self.dots.burst()

    def _launch_failed(self, platform_name: str, game_name: str, reason: str) -> None:
        """El juego no se pudo lanzar: el motivo va a la barra de consola."""
        if platform_name == self.platform_name:
            self.console.emit(f"✗ {game_name}: {reason}")

    def _on_game_double_clicked(self, item: QTreeWidgetItem, _col: int):
        self.launch_game(item.text(0))

    def _on_game_right_click(self, pos, btn_props=False):
        game = self.games_tree.itemAt(pos)
        if game is None:
            game_name = None
        else:
            self.games_tree.setCurrentItem(game)
            game_name = game.text(0)
            self._on_game_clicked(game, 0)

        global_pos = self.games_tree.viewport().mapToGlobal(pos)
        self.show_game_menu(game_name, global_pos)

    # ------------------------------------------------------------------
    def show_game_menu(self, game_name, global_pos, btn_props=False, align_right=False):
        menu = CustomPopupMenu(self, on_close_callback=None)
        options = (
            PlatformHandler()
            .get("menu-options")
            .get_options(game_name, btn_props, self)
        )
        QtMenuRenderer().build(menu, options)
        menu.show_at(global_pos, offset_y=6, align_right=align_right)

    def update_on_close(self, game_name, platform_name):
        """Al cerrar un juego: reordena la lista (último jugado arriba), refresca
        favoritos y muestra el detalle del juego con las horas nuevas."""
        self.refresh_games()
        self.favorites_panel.refresh()
        item = self._find_item_by_name(game_name)
        if item is None:
            logger.warning(
                "No se encontró el item del juego %s tras el cierre", game_name
            )
            return

        self.games_tree.setCurrentItem(item)
        self._on_game_clicked(item, 0)

    def toggle_favorite(self, game_name):
        toggle, msg = DataManager().toggle_favorite(self.platform_name, game_name)
        if not toggle:
            QMessageBox.warning(self, "Favorito", msg)
            return
        self.favorites_panel.refresh()
        self.detail_panel.sync_favorite()

    # ------------------------------------------------------------------

    def refresh_games(self):
        """Vuelve a leer la lista de juegos, conservando búsqueda y selección."""
        current = self.games_tree.currentItem()
        selected = current.text(0) if current else None
        data = DataManager().collect_platform_data(self.platform_name, with_icons=False)
        self.fill_games(data["grouped"])
        self._filter_games(self.search_bar.text())
        item = self._find_item_by_name(selected) if selected else None
        if item:
            self.games_tree.setCurrentItem(item)

    def fill_games(self, games: list):
        """Llena la lista. Los íconos que todavía no se cargaron van llegando después."""
        self.games_tree.clear()
        self._all_games = games
        self._items = {g["path"]: self._game_item(g) for g in games}
        # De a una, con miles de juegos, la lista se reacomoda miles de veces
        self.games_tree.addTopLevelItems(list(self._items.values()))
        self._update_count()
        if self.isVisible():
            self._load_missing_icons()

    def _add_game_item(self, game: dict):
        item = self._items[game["path"]] = self._game_item(game)
        self.games_tree.addTopLevelItem(item)

    def _game_item(self, game: dict) -> QTreeWidgetItem:
        item = QTreeWidgetItem([game["name"]])
        item.setData(0, PATH_ROLE, game["path"])
        icon = _ICONS.get(game["path"])
        if icon is None and game.get("icon"):
            icon = _ICONS[game["path"]] = _icon_from_file(game["icon"])
        if icon is not None:
            item.setIcon(0, icon)
        return item

    # Solo la pestaña a la vista saca íconos: con 10 plataformas serían 10 hilos
    # corriendo wrestool a la vez. Al volver a la pestaña sigue con los que faltan.
    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not event.spontaneous():  # cambio de pestaña, no la ventana des-minimizada
            self.dots.scatter()
        self._load_missing_icons()

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        if self._icons_task is not None:
            self._icons_task.cancel()
            self._icons_task = None

    def _load_missing_icons(self) -> None:
        """Saca los íconos que faltan en otro hilo (wrestool tarda con cada exe nuevo)."""
        missing = [
            (g["path"], g["steam_appid"])
            for g in self._all_games
            if g["path"] not in _ICONS
        ]
        if not missing:
            return

        def job(report, cancelled):
            manager = DataManager()
            for path, appid in missing:
                if cancelled():
                    return
                report((path, manager.game_icon(path, appid)))

        if self._icons_task is not None:
            self._icons_task.cancel()
        self._icons_task = task = BackgroundTask(job)
        task.progress.connect(self._on_icon_loaded)
        self.destroyed.connect(task.cancel)
        task.start()

    def _on_icon_loaded(self, loaded: tuple[str, str]) -> None:
        path, icon_file = loaded
        icon = _ICONS[path] = _icon_from_file(icon_file)
        self.favorites_panel.set_icon(path, icon)
        item = self._items.get(path)
        if item is not None:
            item.setIcon(0, icon)
            if item.text(0) == self.detail_panel.current_game:
                self.detail_panel.set_icon(icon)

    def _delete_selected_item(self):
        removed = False
        item = self.games_tree.currentItem()
        if item is None:
            return

        platform_name = self.platform_name
        game_name = item.text(0)

        parent = item.parent()
        self._items.pop(item.data(0, PATH_ROLE), None)
        if parent is None:
            index = self.games_tree.indexOfTopLevelItem(item)
            self.games_tree.takeTopLevelItem(index)
            removed = True
        else:
            parent.removeChild(item)
            removed = True

        if removed:
            self.file_manager.delete_game(platform_name, game_name)
            self.favorites_panel.refresh()
            self._update_count()

        self._show_panel(FAVORITES_PAGE)

        QTimer.singleShot(0, self.games_tree.clearSelection)
        QTimer.singleShot(0, lambda: self.games_tree.setCurrentItem(None))

    def _filter_games(self, text: str):
        joke = easter_eggs.search_joke(text)
        if joke and joke != self._joke:  # una vez por comando, no por cada letra
            self.console.emit(joke)
        self._joke = joke
        text = text.lower().strip()
        for i in range(self.games_tree.topLevelItemCount()):
            item = self.games_tree.topLevelItem(i)
            item.setHidden(text not in item.text(0).lower())
        self._update_count()

    def _find_item_by_name(self, game_name):
        for i in range(self.games_tree.topLevelItemCount()):
            item = self.games_tree.topLevelItem(i)
            if item.text(0) == game_name:
                return item
        return None

    def launch_game(self, game_name):
        GameLauncherController().launch_game(game_name, self.platform_name)

    def _launch_selected(self):
        item = self.games_tree.currentItem()
        if item is not None:
            self.launch_game(item.text(0))

    def _confirm_remove_selected(self):
        if self.games_tree.currentItem() is not None:
            self.confirm_remove()

    def confirm_remove(self):
        dlg = ConfirmDialog(
            self,
            title="Eliminar juego",
            message="El juego deja de mostrarse. Sus horas jugadas se conservan.",
            callback=self._on_confirm,
        )
        dlg.exec()

    def _on_confirm(self, value):
        if value:
            self._delete_selected_item()

    def add_exe(self):
        exe_path, _ = QFileDialog.getOpenFileName(
            self, "Selecciona un ejecutable", "", _exe_filter()
        )
        if not exe_path:
            return  # el usuario cancelo el dialogo

        success, result = self.file_manager.add_game(self.platform_name, exe_path)
        if not success:
            QMessageBox.warning(self, "Juego duplicado.", result)
            return

        game_name = result
        icon = PlatformHandler().get("icons").get_icon(exe_path)
        game_data = {
            "icon": icon,
            "name": game_name,
            "path": exe_path,
            "steam_appid": None,
        }

        # actualizo el árbol sin recargar todo desde cero
        self._add_game_item(game_data)
        self._all_games.append(game_data)
        self._update_count()

    def change_game_directory(self, game_name):
        try:
            exe_path, _ = QFileDialog.getOpenFileName(
                self, "Selecciona un ejecutable", "", _exe_filter()
            )
            if not exe_path:
                return  # El usuario canceló el diálogo

            store.set_game_path(self.platform_name, game_name, exe_path)

        except Exception as e:
            logger.exception("Error al cambiar el directorio del juego")
            QMessageBox.critical(
                self, "Error", f"No se pudo guardar el nuevo ejecutable:\n{e}"
            )

    def ask_steam_id(self, game_name):
        dlg = InputDialog(
            self,
            prompt="Ingresar Steam ID",
            callback=lambda value: self._set_steam_id(game_name, value),
        )
        dlg.exec()

    def _set_steam_id(self, game_name: str, value: str) -> None:
        if not value:
            return
        store.set_steam_appid(self.platform_name, game_name, value)
        if self.detail_panel.current_game == game_name:
            self.detail_panel.sync_steam_id()
        self._reload_icon(game_name, value)

    def _reload_icon(self, game_name: str, steam_appid: str) -> None:
        """Con el appid nuevo el ícono puede salir de Steam: se vuelve a pedir."""
        for game in self._all_games:
            if game["name"] == game_name:
                game["steam_appid"] = steam_appid
                _ICONS.pop(game["path"], None)
        self._load_missing_icons()

    def _game_path(self, game_name):
        game = store.get_game(self.platform_name, game_name)
        return game.path if game else None

    def gotofolder(self, game_name):
        PlatformHandler().get("paths").goto_folder(self._game_path(game_name))

    def create_direct_access(self, game_name):
        PlatformHandler().get("shortcut").create_direct_access(
            self.platform_name, game_name, self._game_path(game_name)
        )

    def create_start_menu_shortcut(self, game_name):
        PlatformHandler().get("shortcut").create_start_menu_shortcut(
            self.platform_name, game_name, self._game_path(game_name)
        )


class SettingsWindow(CloseOnClickOutside, QDialog):
    login_finished = Signal(bool)  # ok, email

    def __init__(self, parent, on_close_callback=None):
        super().__init__(parent)
        self.setObjectName("cloudSettingsWindow")
        self.setWindowTitle("Ajustes")
        self.setMinimumWidth(440)
        self.parent_window = parent
        self.on_close_callback = on_close_callback

        self.login_finished.connect(self._on_login_finished)

        self._build_ui()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 24, 28, 28)
        layout.setSpacing(12)

        title = QLabel("Ajustes")
        title.setObjectName("dialogTitle")
        brand.tracked(title, -3)
        layout.addWidget(title)
        layout.addSpacing(6)

        layout.addWidget(brand.eyebrow("01", "Nube"))
        self.chk_sync = QCheckBox("Sincronizar horas con Google Drive")
        self.chk_sync.setChecked(store.get_setting("cloud_sync_enabled", False))
        self.chk_sync.toggled.connect(self._toggle_clouding)
        layout.addWidget(self.chk_sync)

        self.account_label = QLabel(self._get_account_info())
        self.account_label.setObjectName("cloudAccountLabel")
        layout.addWidget(self.account_label)

        self.btn_change_account = QPushButton("Cambiar cuenta")
        self.btn_change_account.clicked.connect(self._change_account)
        layout.addWidget(self.btn_change_account, alignment=Qt.AlignmentFlag.AlignLeft)
        layout.addSpacing(10)

        layout.addWidget(brand.eyebrow("02", "Juegos"))
        self.chk_multiple = QCheckBox("Permitir varios juegos abiertos a la vez")
        self.chk_multiple.setChecked(store.get_setting("allow_multiple_games", True))
        self.chk_multiple.toggled.connect(
            lambda checked: store.set_setting("allow_multiple_games", checked)
        )
        layout.addWidget(self.chk_multiple)
        layout.addSpacing(10)

        layout.addWidget(brand.eyebrow("03", "Apariencia"))
        theme_row = QHBoxLayout()
        theme_row.addWidget(QLabel("Tema"))
        self.theme_combo = QComboBox()
        current = store.get_setting("theme", DEFAULT_THEME)
        for theme in list_themes():
            self.theme_combo.addItem(theme.name, theme.id)
            if theme.id == current:
                self.theme_combo.setCurrentIndex(self.theme_combo.count() - 1)
        self.theme_combo.currentIndexChanged.connect(self._change_theme)
        theme_row.addWidget(self.theme_combo, stretch=1)
        layout.addLayout(theme_row)

    def _change_theme(self, _index: int):
        theme_id = self.theme_combo.currentData()
        store.set_setting("theme", theme_id)
        apply_theme(theme_id)

    # ------------------------------------------------------------------
    def _toggle_clouding(self, checked):
        store.set_setting("cloud_sync_enabled", checked)
        if checked and store.get_setting("email") is None:
            self._confirm(
                "Serás redirigido al navegador", "¿Estás seguro?", self._recall_token
            )

    def _change_account(self):
        title = (
            "Deberás volver a iniciar sesión"
            if store.get_setting("email") is not None
            else "Serás redirigido al navegador"
        )
        self._confirm(title, "¿Estás seguro?", self._recall_token)

    def _confirm(self, title, message, callback):
        dlg = ConfirmDialog(self, title=title, message=message, callback=callback)
        dlg.exec()

    # ------------------------------------------------------------------
    def _recall_token(self, respond: bool):
        if not respond:
            return

        self.chk_sync.setEnabled(False)  # bloqueamos mientras corre el login
        self.btn_change_account.setEnabled(False)

        def worker():
            store.set_setting("cloud_sync_enabled", True)

            try:
                loged_in = login_and_sync(force_new_account=True)

            except Exception:
                logger.exception("Fallo el login/merge de cloud")
                self.login_finished.emit(False)
                return

            self.login_finished.emit(loged_in)

        safe_thread(worker)

    def _on_login_finished(self, ok: bool):
        self.chk_sync.setEnabled(True)  # login terminado, desbloqueamos
        self.btn_change_account.setEnabled(True)
        if not ok:
            return
        self.account_label.setText(self._get_account_info())
        self.parent_window.update_title_label()
        self.parent_window._refresh_all_tabs()  # horas recién bajadas de la nube
        self.accept()

    def _get_account_info(self):
        email = store.get_setting("email")
        return f"[ OK ]  {email}" if email else "$ sin cuenta conectada"


# Ventana principal
class MainWindow(QMainWindow):
    cloud_merged = Signal()

    def __init__(self):
        super().__init__()
        self.setWindowTitle("cl/ launcher")
        self.setMinimumSize(1200, 720)
        self.file_manager = FileManager()

        root = brand.Backdrop()
        root_layout = QVBoxLayout(root)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        root_layout.addWidget(self._build_header())

        self.tab_widget = QTabWidget()
        self.tab_widget.setMovable(True)
        self.tab_widget.setDocumentMode(True)
        self.tab_widget.tabBar().setDrawBase(False)
        self.tab_widget.tabBar().setCursor(Qt.CursorShape.PointingHandCursor)
        brand.tracked(self.tab_widget.tabBar(), 14, upper=True)
        self.tab_widget.tabBar().tabMoved.connect(lambda *_: self._save_tab_order())
        # --- click derecho sobre las pestañas ---
        self.tab_widget.tabBar().setContextMenuPolicy(
            Qt.ContextMenuPolicy.CustomContextMenu
        )
        self.tab_widget.tabBar().customContextMenuRequested.connect(
            self._on_tab_context_menu
        )

        self.empty_state, self.empty_label = self._build_empty_state()

        root_layout.addWidget(self.empty_state, stretch=1)
        root_layout.addWidget(self.tab_widget)
        self.tab_widget.hide()

        self.setCentralWidget(root)

        self._scanning = False
        if store.list_platforms():
            self.empty_label.setText("$ cargando plataformas…")
            self._start_reload()

        self.sessions_bar = SessionsBar()
        root_layout.addWidget(self.sessions_bar)
        self.scan_status = ScanStatus(bar=True)  # debajo de las sesiones: no se pisan
        root_layout.addWidget(self.scan_status)

        # Juegos que Steam está compilando: el aviso queda hasta que abren o fallan
        self._compiling: list[tuple[str, str]] = []
        bus = get_event_bus()
        bus.game_compiling.connect(self._compiling_started)
        bus.game_started.connect(self._compiling_ended)
        bus.game_failed.connect(self._compiling_ended)

        # Easter egg: muchos clicks en zonas vacías enojan a los puntos
        self.empty_dots.calmed.connect(self._dots_calmed)
        self.click_rage = easter_eggs.ClickRage(self)
        self.click_rage.warned.connect(lambda: self._say(easter_eggs.WARNING_MESSAGE))
        self.click_rage.angry.connect(self._get_angry)

        # Juegos lanzados desde accesos directos mientras la UI está abierta
        self._external_timer = QTimer(self)
        self._external_timer.timeout.connect(get_event_bus().watch_external)
        self._external_timer.start(EXTERNAL_POLL_MS)

        # Con cloud activado, al abrir se traen los datos de la nube y se refresca
        self.cloud_merged.connect(self._refresh_all_tabs)
        if store.get_setting("cloud_sync_enabled", False):
            call_merge(callback=self.cloud_merged.emit)

    # ------------------------------------------------------------------

    def _start_reload(self) -> None:
        """Carga las plataformas guardadas en otro hilo; los íconos llegan después."""

        def job(_report, _cancelled):
            return [
                DataManager().collect_platform_data(name, with_icons=False)
                for name in store.list_platforms()
            ]

        task = BackgroundTask(job)
        task.done.connect(self._on_reload_finished)
        task.start()

    def _on_reload_finished(self, all_data: list):
        for data in all_data:
            self._add_platform_tab(data)
        last = store.get_setting("last_selected_tab")
        names = [self.tab_widget.tabText(i) for i in range(self.tab_widget.count())]
        if last in names:
            self.tab_widget.setCurrentIndex(names.index(last))
        # Recién ahora: agregar pestañas también dispara currentChanged
        self.tab_widget.currentChanged.connect(self._remember_tab)

    def _remember_tab(self, index: int):
        if index >= 0:
            store.set_setting("last_selected_tab", self.tab_widget.tabText(index))

    def _refresh_all_tabs(self):
        for i in range(self.tab_widget.count()):
            tab = self.tab_widget.widget(i)
            tab.refresh_games()
            tab.favorites_panel.refresh()

    def _say(self, text: str) -> None:
        """Mensaje en la barra de consola, salvo que esté mostrando un escaneo."""
        if not self._scanning:
            self.scan_status.finish(text)

    def _compiling_started(self, platform_name: str, game_name: str) -> None:
        self._compiling.append((platform_name, game_name))
        self._show_compiling()

    def _compiling_ended(self, platform_name: str, game_name: str, _reason="") -> None:
        if (platform_name, game_name) in self._compiling:
            self._compiling.remove((platform_name, game_name))
            self._show_compiling()

    def _show_compiling(self) -> None:
        games = ", ".join(game for _platform, game in self._compiling)
        self.scan_status.set_notice(
            f"⚙ {games}: compilando sombreadores…" if games else ""
        )

    def _visible_dots(self) -> brand.DotField:
        tab = self.tab_widget.currentWidget()
        return tab.dots if self.tab_widget.isVisible() and tab else self.empty_dots

    def _get_angry(self) -> None:
        if self._visible_dots().rage():
            self._say("✗ " + random.choice(easter_eggs.RAGE_MESSAGES))

    def _dots_calmed(self) -> None:
        self._say(easter_eggs.CALM_MESSAGE)

    def _new_tab(self, platform_name: str) -> "PlatformTab":
        tab = PlatformTab(platform_name)
        tab.console.connect(self._say)
        tab.dots.calmed.connect(self._dots_calmed)
        return tab

    def _add_platform_tab(self, data: dict):
        tab = self._new_tab(data["platform"])
        tab.fill_games(data["grouped"])
        self.tab_widget.addTab(tab, data["platform"])

        if self.tab_widget.isHidden():
            self.empty_state.hide()
            self.tab_widget.show()

    # ------------------------------------------------------------------
    def _build_header(self):
        header = QWidget()
        header.setObjectName("header")
        layout = QHBoxLayout(header)
        layout.setContentsMargins(24, 10, 20, 10)
        layout.setSpacing(10)

        layout.addWidget(brand.logo("launcher"))
        layout.addStretch()

        self.account_label = QLabel()
        self.account_label.setObjectName("accountLabel")
        brand.tracked(self.account_label, 6)
        self.update_title_label()
        layout.addWidget(self.account_label)
        layout.addSpacing(6)

        self.btn_add_platform = QPushButton("+  Plataforma")
        self.btn_add_platform.clicked.connect(self.add_platform)
        self.btn_sync = QPushButton("Ajustes")
        self.btn_sync.clicked.connect(self._open_settings)
        for btn in (self.btn_add_platform, self.btn_sync):
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            layout.addWidget(btn)

        return header

    def _build_empty_state(self) -> tuple[QWidget, QLabel]:
        """Sin plataformas: el logo hecho de puntos y un botón para empezar."""
        state = QWidget()
        dots = self.empty_dots = brand.DotField(
            "logo", count=900, center=(0.68, 0.48), scale=0.42
        )
        content = QWidget()
        state.setLayout(_layered(dots, content))

        layout = QVBoxLayout(content)
        layout.setContentsMargins(64, 0, 64, 0)
        layout.setSpacing(8)
        layout.addStretch()
        layout.addWidget(brand.eyebrow("00", "Empezar"))
        layout.addSpacing(6)
        layout.addWidget(_hero_title("Sumá tu primera\nbiblioteca"))
        hint = QLabel(EMPTY_HINT)
        hint.setObjectName("heroSub")
        layout.addWidget(hint)
        layout.addSpacing(18)
        start = self.btn_start = brand.GlowButton("+   Agregar plataforma")
        start.setObjectName("btnPrimary")
        start.clicked.connect(self.add_platform)
        layout.addWidget(start, alignment=Qt.AlignmentFlag.AlignLeft)
        layout.addStretch()
        return state, hint

    def update_title_label(self):
        email = store.get_setting("email")
        self.account_label.setText(f"● {email}" if email else "○ sin cuenta")

    # ------------------------------------------------------------------
    def add_platform(self):
        if self._scanning:
            return
        result = ask_platform_folder(self)
        if not result:
            return

        platform_name, folder = result
        if platform_name in store.list_platforms():
            QMessageBox.warning(
                self, "Plataforma existente", f"Ya existe '{platform_name}'."
            )
            return

        def job(report, cancelled):
            self.file_manager.add_platform(
                platform_name, folder, on_progress=report, cancelled=cancelled
            )
            return DataManager().collect_platform_data(platform_name, with_icons=False)

        self._scan(_short_path(folder), job, self._on_platform_added)

    def _on_platform_added(self, data: dict) -> None:
        self._add_platform_tab(data)
        self.tab_widget.setCurrentIndex(self.tab_widget.count() - 1)
        n = len(data["grouped"])
        self.scan_status.finish(
            f"✓ {n} juego{'s' if n != 1 else ''}  ·  {data['platform']}"
        )

    # ------------------------------------------------------------------
    def _scan(self, what: str, job: Callable, on_done: Callable) -> None:
        """Escanea en otro hilo, con la línea de consola en el header. Mientras
        tanto no se puede empezar otro escaneo (agregar, recargar, propiedades)."""
        self._set_scanning(True)
        if self.empty_state.isVisible():
            self.empty_label.setText(f"$ scan {what}  →  buscando juegos…")

        def end() -> None:
            self._set_scanning(False)
            self.empty_label.setText(EMPTY_HINT)

        self.scan_status.run(what, job, on_done, end)

    def _set_scanning(self, scanning: bool) -> None:
        self._scanning = scanning
        for btn in (self.btn_add_platform, self.btn_start):
            btn.setEnabled(not scanning)

    def _tab_index(self, platform_name: str) -> int:
        """La pestaña puede haberse movido mientras se escaneaba: se busca por nombre."""
        for i in range(self.tab_widget.count()):
            if self.tab_widget.tabText(i) == platform_name:
                return i
        return -1

    def _open_settings(self):
        dlg = SettingsWindow(self)
        dlg.show()

    # ------------------------------------------------------------------
    def _on_tab_close_requested(self, index: int):
        platform_name = self.tab_widget.tabText(index)
        dlg = ConfirmDialog(
            self,
            title=f"Eliminar {platform_name}",
            message=f"¿Quitar '{platform_name}'? Sus juegos dejan de mostrarse; las horas jugadas se conservan.",
            callback=lambda confirmed: self._remove_tab(
                index, platform_name, confirmed
            ),
        )
        dlg.exec()

    def _remove_tab(self, index: int, platform_name: str, confirmed):
        if not confirmed:
            return

        self.file_manager.delete_platform(platform_name)
        old_tab = self.tab_widget.widget(index)
        self.tab_widget.removeTab(index)
        old_tab.deleteLater()
        self._save_tab_order()

        if self.tab_widget.count() == 0:
            self.tab_widget.hide()
            self.empty_label.setText(EMPTY_HINT)
            self.empty_state.show()

    def _on_tab_context_menu(self, pos):
        tab_bar = self.tab_widget.tabBar()
        index = tab_bar.tabAt(pos)  # -1 si clickeaste en espacio vacío de la barra

        if index == -1:
            return  # click derecho fuera de cualquier pestaña, ignorar

        global_pos = tab_bar.mapToGlobal(pos)  # convertir coords locales -> globales

        menu = CustomPopupMenu(self, on_close_callback=None)
        menu.add_button("⚙ Propiedades", command=lambda: self._open_properties(index))
        menu.add_button("⟳ Recargar", command=lambda: self._reload_tab(index))
        menu.add_button(
            "🗑 Eliminar plataforma", command=lambda: self._on_tab_close_requested(index)
        )
        menu.show_at(global_pos)

    def _save_tab_order(self):
        store.reorder_platforms(
            [self.tab_widget.tabText(i) for i in range(self.tab_widget.count())]
        )

    def _replace_tab(self, index: int, platform_name: str, data: dict | None = None):
        """Reconstruye la pestaña con los datos actuales de la DB."""
        if data is None:
            data = DataManager().collect_platform_data(platform_name, with_icons=False)
        tab = self._new_tab(platform_name)
        tab.fill_games(data["grouped"])
        old_tab = self.tab_widget.widget(index)
        self.tab_widget.removeTab(index)
        old_tab.deleteLater()
        self.tab_widget.insertTab(index, tab, platform_name)
        self.tab_widget.setCurrentIndex(index)

    def _open_properties(self, index: int):
        if self._scanning:
            return
        platform_name = self.tab_widget.tabText(index)
        dlg = PlatformPropertiesDialog(self, platform_name)
        dlg.exec()
        if dlg.changed:
            if dlg.platform_name != platform_name:
                get_event_bus().unregister_ui(platform_name)
            self._replace_tab(index, dlg.platform_name)

    def _reload_tab(self, index: int):
        if self._scanning:
            return
        platform_name = self.tab_widget.tabText(index)
        before = len(store.list_games(platform_name))
        folders = len(store.list_folders(platform_name))

        def job(report, cancelled):
            self.file_manager.scan_for_games(
                platform_name, on_progress=report, cancelled=cancelled
            )
            return DataManager().collect_platform_data(platform_name, with_icons=False)

        def done(data: dict) -> None:
            index = self._tab_index(platform_name)
            if index >= 0:  # si la borraron mientras tanto, no hay nada que mostrar
                self._replace_tab(index, platform_name, data)
            self.scan_status.finish(_new_games_text(len(data["grouped"]) - before))

        what = f"{platform_name}  ·  {folders} carpeta{'s' if folders != 1 else ''}"
        self._scan(what, job, done)


# ===========================================================================
# Helpers
# ===========================================================================
def ask_platform_folder(window):
    platform_name, ok = QInputDialog.getText(
        window, "Nombre de la biblioteca", "Ingrese un nombre:"
    )
    if not ok or not platform_name.strip():
        return None

    folder = QFileDialog.getExistingDirectory(
        window, "Seleccionar carpeta de juegos", "", QFileDialog.ShowDirsOnly
    )
    if not folder:
        return None

    return platform_name.strip(), folder


def _exe_filter() -> str:
    """En Linux los binarios nativos no tienen extensión: primero "Todos"."""
    exes = "Ejecutables (*.exe *.bat *.cmd)"
    every = "Todos los archivos (*)"
    return f"{exes};;{every}" if sys.platform.startswith("win") else f"{every};;{exes}"


class PlatformPropertiesDialog(CloseOnClickOutside, QDialog):
    """Directorios de la plataforma (agregar, quitar, abrir) y renombrarla."""

    def __init__(self, parent, platform_name: str):
        super().__init__(parent)
        self.platform_name = platform_name
        self.changed = False  # si hay que reconstruir la pestaña al cerrar
        self.file_manager = FileManager()
        self.setWindowTitle(f"Propiedades — {platform_name}")
        self.resize(600, 420)

        tabs = QTabWidget(self)
        tabs.setObjectName("propertiesTabs")
        tabs.setDocumentMode(True)
        brand.tracked(tabs.tabBar(), 14, upper=True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 22)
        layout.setSpacing(12)
        title = QLabel(platform_name)
        title.setObjectName("dialogTitle")
        brand.tracked(title, -3)
        layout.addWidget(brand.eyebrow("⚙", "Propiedades"))
        layout.addWidget(title)
        layout.addWidget(tabs)

        # Directorios
        dirs = QWidget()
        dirs_layout = QVBoxLayout(dirs)
        self.folder_list = QListWidget()
        self.folder_list.itemDoubleClicked.connect(lambda _: self._open_folder())
        dirs_layout.addWidget(self.folder_list)
        buttons = QHBoxLayout()
        self._buttons: list[QPushButton] = []
        for text, slot, style in (
            ("+  Agregar", self._add_folder, ""),
            ("Abrir", self._open_folder, ""),
            ("Quitar", self._remove_folder, "btnDanger"),
        ):
            btn = QPushButton(text)
            btn.setObjectName(style)
            btn.clicked.connect(slot)
            buttons.addWidget(btn)
            self._buttons.append(btn)
        buttons.addStretch()
        self.scan_status = ScanStatus()
        buttons.addWidget(self.scan_status)
        dirs_layout.addLayout(buttons)
        self._scanning = False
        tabs.addTab(dirs, "Directorios")

        # Nombre
        name = QWidget()
        name_layout = QHBoxLayout(name)
        self.name_edit = QLineEdit(platform_name)
        save = QPushButton("Guardar")
        save.setObjectName("btnPrimary")
        save.clicked.connect(self._rename)
        self._buttons.append(save)
        name_layout.addWidget(self.name_edit)
        name_layout.addWidget(save)
        tabs.addTab(name, "Nombre")

        self._load_folders()

    def _load_folders(self):
        self.folder_list.clear()
        self.folder_list.addItems(store.list_folders(self.platform_name))

    def _selected_folder(self) -> str | None:
        item = self.folder_list.currentItem()
        return item.text() if item else None

    def _add_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Agregar carpeta de juegos", "")
        if not folder:
            return
        platform_name = self.platform_name
        before = len(store.list_games(platform_name))
        self._set_scanning(True)

        def job(report, cancelled):
            self.file_manager.add_folder(
                platform_name, folder, on_progress=report, cancelled=cancelled
            )
            return len(store.list_games(platform_name)) - before

        self.scan_status.run(
            _short_path(folder),
            job,
            self._on_folder_added,
            lambda: self._set_scanning(False),
        )

    def _on_folder_added(self, added: int) -> None:
        self.changed = True
        self._load_folders()
        self.scan_status.finish(_new_games_text(added))

    def _set_scanning(self, scanning: bool) -> None:
        """Mientras escanea no se puede cerrar ni tocar nada: al cerrar se reconstruye
        la pestaña, y tiene que ser con los juegos ya guardados."""
        self._scanning = scanning
        for btn in self._buttons:
            btn.setEnabled(not scanning)

    def done(self, result: int) -> None:  # Esc, la X y el click afuera pasan por acá
        if not self._scanning:
            super().done(result)

    def _remove_folder(self):
        folder = self._selected_folder()
        if folder is None:
            return
        answer = QMessageBox.question(
            self,
            "Quitar directorio",
            f"¿Quitar '{folder}'? Sus juegos dejan de mostrarse; las horas se conservan.",
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.file_manager.delete_folder(self.platform_name, folder)
            self.changed = True
            self._load_folders()

    def _open_folder(self):
        folder = self._selected_folder()
        if folder:
            PlatformHandler().get("paths").goto_folder(folder)

    def _rename(self):
        new = self.name_edit.text().strip()
        if not new or new == self.platform_name:
            return
        if store.has_running_games(self.platform_name):
            QMessageBox.information(
                self,
                "Renombrar",
                "Cerrá los juegos de esta plataforma antes de renombrarla.",
            )
            return
        if not self.file_manager.rename_platform(self.platform_name, new):
            QMessageBox.warning(self, "Renombrar", f"Ya existe una plataforma '{new}'.")
            return
        self.platform_name = new
        self.changed = True
        self.setWindowTitle(f"Propiedades — {new}")


def _session_label(session: Session) -> str:
    if session.kind == "month":
        return f"{session.started_at[:7].replace('-', '.')}  ·  {session.sessions_count} sesiones"
    if session.kind == "legacy":
        return "antes del historial detallado"
    return session.started_at.replace("T", "  ")[:17].replace("-", ".")


def _last_played(sessions: list[Session]) -> str:
    """Fecha de la partida más nueva (las sesiones vienen de la más nueva a la más vieja)."""
    for session in sessions:
        if session.kind == "session":
            return session.started_at[:10].replace("-", ".")
        if session.kind == "month":
            return session.started_at[:7].replace("-", ".")
    return "—"


class NotesDialog(QDialog):
    """Editor de notas de un juego."""

    def __init__(self, parent, game_name: str, notes: str):
        super().__init__(parent)
        self.setWindowTitle(f"Notas — {game_name}")
        self.resize(480, 380)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(12)
        layout.addWidget(brand.eyebrow("✎", "Notas"))
        title = QLabel(game_name)
        title.setObjectName("dialogTitle")
        brand.tracked(title, -3)
        layout.addWidget(title)
        self.editor = QPlainTextEdit(notes)
        self.editor.setPlaceholderText(
            "$ anotá lo que quieras: dónde quedaste, trucos, pendientes…"
        )
        layout.addWidget(self.editor)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    @classmethod
    def ask(cls, parent, game_name: str, notes: str) -> str:
        """Devuelve el texto al cerrar el editor (se guarda siempre, como en Tk)."""
        dlg = cls(parent, game_name, notes)
        dlg.exec()
        return dlg.editor.toPlainText()


# Entry point
class QtLauncherUI:
    @staticmethod
    def launch_ui() -> None:
        if sys.platform.startswith("win"):
            # Agrupa la ventana con el ícono propio en la barra de tareas
            import ctypes

            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
                "Launcher69.App"
            )
        app = QApplication(sys.argv)
        app.setWindowIcon(load_qicon(Path(ICONS) / "icon.ico", size=None))
        app.setApplicationDisplayName("cl/ launcher")
        brand.load_fonts()
        apply_theme(store.get_setting("theme", DEFAULT_THEME))
        w = MainWindow()
        w.show()
        sys.exit(app.exec())
