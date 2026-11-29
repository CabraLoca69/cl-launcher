"""
popups.py — Equivalentes en PySide6 de los popups personalizados de tkinter.

Clases:
    BasePopup        → equivalente a AutoCloseFrame (se cierra con Escape / click afuera)
    CustomPopupMenu  → menú contextual flotante con botones
    InputDialog      → diálogo de texto con Aceptar / Cancelar
    ConfirmDialog    → diálogo de confirmación Sí / No

Diferencias clave con la versión tkinter:
    - Se usan QDialog modales en lugar de frames superpuestos con place().
      Qt maneja el "click afuera" de forma nativa en los modales sin decoración.
    - Las callbacks siguen el mismo patrón: callback(value) al cerrar.
    - CustomPopupMenu sí es flotante (QFrame sobre el widget padre), igual que antes.
"""

from PySide6.QtCore import QEvent, QObject, QPoint, Qt, QTimer
from PySide6.QtGui import QGuiApplication, QKeyEvent
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


class CloseOnClickOutside:
    """Mixin para diálogos normales (con marco): se cierran con un click afuera.

    "Afuera" se decide por el widget clickeado, no por coordenadas: en Wayland las
    apps no conocen la posición real de sus ventanas en pantalla. Es adentro todo
    lo que cuelga del diálogo, incluidas sus ventanas hijas (la lista de un combo,
    una confirmación, un selector de archivos).
    Va antes de QDialog en la herencia: `class X(CloseOnClickOutside, QDialog)`.
    """

    def showEvent(self, event):
        super().showEvent(event)
        QApplication.instance().installEventFilter(self)

    def hideEvent(self, event):
        QApplication.instance().removeEventFilter(self)
        super().hideEvent(event)

    def eventFilter(self, obj, event):
        if (
            event.type() == QEvent.Type.MouseButtonPress
            and isinstance(obj, QWidget)  # el evento también pasa por la QWindow
            and self._clicked_outside(obj)
        ):
            self.close()
        return super().eventFilter(obj, event)

    def _clicked_outside(self, clicked: QWidget) -> bool:
        modal = QApplication.activeModalWidget()
        if modal is not None and modal is not self and not self._owns(modal):
            return (
                False  # otro diálogo ajeno está encima: no es un click "afuera" nuestro
            )
        return not self._owns(clicked)

    def _owns(self, widget: QObject | None) -> bool:
        """True si el widget es este diálogo o cuelga de él (aunque sea otra ventana)."""
        while widget is not None:
            if widget is self:
                return True
            widget = widget.parent()
        return False


# ===========================================================================
# BASE: lógica compartida de cierre (Escape + click afuera)
# Equivalente a AutoCloseFrame
# ===========================================================================
class BasePopup(QDialog):
    """
    Diálogo sin decoración de ventana que se cierra al presionar Escape
    o al hacer click fuera de él. Subclasear y llamar a _respond(value)
    para cerrar con un resultado.
    """

    def __init__(
        self,
        parent: QWidget | None = None,
        callback=None,
        modal: bool = True,
        popup_mode: bool = False,
    ):
        super().__init__(parent)
        self.callback = callback

        if popup_mode:
            self.setWindowFlags(Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
        else:
            self.setWindowFlags(
                Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint
            )

        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, False)
        self.setObjectName("basePopup")
        self.setModal(modal)

    def showEvent(self, event):
        super().showEvent(event)
        QApplication.instance().installEventFilter(self)

    def hideEvent(self, event):
        QApplication.instance().removeEventFilter(self)
        super().hideEvent(event)

    def closeEvent(self, event):
        QApplication.instance().removeEventFilter(self)
        super().closeEvent(event)

    def keyPressEvent(self, event: QKeyEvent):
        if event.key() == Qt.Key.Key_Escape:
            self._respond(None)
        else:
            super().keyPressEvent(event)

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.MouseButtonPress:
            local_pos = self.mapFromGlobal(event.globalPosition().toPoint())
            if not self.rect().contains(local_pos):
                self._respond(None)
        return super().eventFilter(obj, event)

    def _respond(self, value):
        self.accept()
        if self.callback:
            self.callback(value)


# ===========================================================================
# MENÚ CONTEXTUAL FLOTANTE
# Equivalente a CustomPopupMenu — flota sobre el widget padre con place()
# ===========================================================================
class CustomPopupMenu(BasePopup):
    """
    Menú flotante posicionado en coordenadas absolutas sobre el padre.
    No es modal; se cierra con Escape o click fuera.

    Uso:
        menu = CustomPopupMenu(parent, on_close_callback=mi_funcion)
        menu.add_button("Editar",    command=editar)
        menu.add_button("Eliminar",  command=eliminar)
        menu.show_at(event.globalPos())
    """

    def __init__(self, parent: QWidget | None = None, on_close_callback=None):
        wrapped = (lambda _v: on_close_callback()) if on_close_callback else None
        super().__init__(parent, callback=wrapped, modal=False, popup_mode=True)

        self.setObjectName("customPopupMenu")
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(4, 4, 4, 4)
        self._layout.setSpacing(2)

    def add_button(self, text: str, command, width: int | None = None):
        btn = QPushButton(text)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        if width:
            btn.setFixedWidth(width)

        def _on_click():
            self._respond(None)  # cierra siempre, aunque command falle
            if command:
                QTimer.singleShot(0, command)  # corre una vez cerrado el menú

        btn.clicked.connect(_on_click)
        self._layout.addWidget(btn)
        return btn

    def show_at(
        self,
        global_pos: QPoint,
        offset_x: int = 0,
        offset_y: int = 0,
        align_right: bool = False,
    ):
        """Abre el menú en `global_pos` (una ventana Popup se mueve en coordenadas
        globales). Con `align_right`, el borde derecho del menú queda ahí."""
        if self.isVisible():
            self._respond(None)
            return

        self.adjustSize()

        x = global_pos.x() + offset_x - (self.width() if align_right else 0)
        y = global_pos.y() + offset_y
        screen = QGuiApplication.screenAt(global_pos)
        if screen is not None:
            area = screen.availableGeometry()
            x = max(area.left(), min(x, area.right() - self.width()))
            y = max(area.top(), min(y, area.bottom() - self.height()))
        self.move(QPoint(x, y))
        self.raise_()
        self.show()


# ===========================================================================
# DIÁLOGO DE TEXTO
# Equivalente a InputDialog
# ===========================================================================
class InputDialog(BasePopup):
    """
    Diálogo con un campo de texto.

    Callback recibe:
        str   → si el usuario confirmó con texto
        False → si canceló o dejó el campo vacío
        None  → si cerró con Escape / click afuera

    Uso:
        def on_input(value):
            if value:
                print("Ingresó:", value)

        dlg = InputDialog(parent, prompt="Nombre de plataforma:", callback=on_input)
        dlg.exec()
    """

    def __init__(
        self,
        parent: QWidget | None = None,
        prompt: str = "Ingrese valor:",
        callback=None,
    ):
        super().__init__(parent, callback)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 24, 28, 22)
        layout.setSpacing(14)
        self.setMinimumWidth(380)

        # Prompt
        lbl = QLabel(prompt)
        lbl.setObjectName("dialogTitle")
        layout.addWidget(lbl)

        # Campo de texto
        self.entry = QLineEdit()
        self.entry.setObjectName("inputDialogEntry")
        self.entry.returnPressed.connect(lambda: self._respond_input(confirmed=True))
        layout.addWidget(self.entry)

        # Botones
        btn_layout = QHBoxLayout()
        btn_layout.setSpacing(8)

        btn_ok = QPushButton("Aceptar")
        btn_ok.setObjectName("btnSuccess")
        btn_ok.clicked.connect(lambda: self._respond_input(confirmed=True))

        btn_cancel = QPushButton("Cancelar")
        btn_cancel.clicked.connect(lambda: self._respond_input(confirmed=False))

        btn_layout.addStretch()
        btn_layout.addWidget(btn_cancel)
        btn_layout.addWidget(btn_ok)
        layout.addLayout(btn_layout)

        self.entry.setFocus()

    def _respond_input(self, confirmed: bool):
        value: str | bool
        if confirmed:
            value = self.entry.text().strip().title()
            value = value if value else False
        else:
            value = False
        self._respond(value)


# ===========================================================================
# DIÁLOGO DE CONFIRMACIÓN
# Equivalente a ConfirmDialog
# ===========================================================================
class ConfirmDialog(BasePopup):
    """
    Diálogo de confirmación Sí / No.

    Callback recibe:
        True  → confirmó
        False → canceló
        None  → Escape / click afuera

    Uso:
        def on_confirm(result):
            if result:
                borrar_juego()

        dlg = ConfirmDialog(
            parent,
            title="Eliminar juego",
            message="¿Estás seguro? Esta acción no se puede deshacer.",
            callback=on_confirm
        )
        dlg.exec()
    """

    def __init__(
        self,
        parent: QWidget | None = None,
        title: str = "Confirmar",
        message: str = "¿Estás seguro?",
        callback=None,
    ):
        super().__init__(parent, callback)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 24, 28, 22)
        layout.setSpacing(12)
        self.setMinimumWidth(400)

        # Título
        lbl_title = QLabel(title)
        lbl_title.setObjectName("confirmDialogTitle")
        layout.addWidget(lbl_title)

        # Mensaje
        lbl_msg = QLabel(message)
        lbl_msg.setObjectName("confirmDialogMessage")
        lbl_msg.setWordWrap(True)
        layout.addWidget(lbl_msg)

        # Botones
        btn_layout = QHBoxLayout()
        btn_layout.setSpacing(8)

        btn_yes = QPushButton("Sí, dale")
        btn_yes.setObjectName("btnSuccess")
        btn_yes.clicked.connect(lambda: self._respond(True))

        btn_no = QPushButton("Cancelar")
        btn_no.clicked.connect(lambda: self._respond(False))

        btn_layout.addStretch()
        btn_layout.addWidget(btn_no)
        btn_layout.addWidget(btn_yes)
        layout.addSpacing(6)
        layout.addLayout(btn_layout)

        # Enter = confirmar
        btn_yes.setDefault(True)
