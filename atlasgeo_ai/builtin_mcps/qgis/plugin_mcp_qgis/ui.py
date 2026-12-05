"""Interfaz del plugin en QGIS: niveles de mensaje, iconos de estado y paleta de comandos (Ctrl+Alt+K).

Incluye los nombres de Qt/QGIS que cambian entre QGIS 3 (Qt5) y QGIS 4 (Qt6)."""

from pathlib import Path

from qgis.core import Qgis
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QColor, QIcon, QPainter, QPixmap
from qgis.PyQt.QtSvg import QSvgRenderer
from qgis.PyQt.QtWidgets import QDialog, QLineEdit, QListWidget, QListWidgetItem, QToolButton, QVBoxLayout

try:  # Qt6: QShortcut vive en QtGui; Qt5: en QtWidgets
    from qgis.PyQt.QtGui import QShortcut  # noqa: F401 - lo usa plugin.py (atajo Ctrl+Alt+K)
except ImportError:
    from qgis.PyQt.QtWidgets import QShortcut  # noqa: F401 - lo usa plugin.py (atajo Ctrl+Alt+K)

try:
    MSG_INFO = Qgis.MessageLevel.Info
    MSG_WARNING = Qgis.MessageLevel.Warning
    MSG_CRITICAL = Qgis.MessageLevel.Critical
except AttributeError:
    MSG_INFO, MSG_WARNING, MSG_CRITICAL = Qgis.Info, Qgis.Warning, Qgis.Critical
try:
    MSG_SUCCESS = Qgis.MessageLevel.Success
except AttributeError:
    MSG_SUCCESS = MSG_INFO          # QGIS antiguos no tienen nivel "exito"
try:
    TOOLBUTTON_MENU_POPUP = QToolButton.ToolButtonPopupMode.MenuButtonPopup
    TOOLBUTTON_ICON_ONLY = Qt.ToolButtonStyle.ToolButtonIconOnly
except AttributeError:
    TOOLBUTTON_MENU_POPUP = QToolButton.MenuButtonPopup
    TOOLBUTTON_ICON_ONLY = Qt.ToolButtonIconOnly

LOG_TAG = "MCP"                     # pestana del Registro de mensajes de QGIS

LOGO = Path(__file__).resolve().parent / "assets" / "icons" / "atlasgeo.svg"
SHORTCUT = "Ctrl+Alt+K"      # Ctrl+K ya es el buscador (locator) de QGIS

STATE_OFF, STATE_IDLE, STATE_LIVE = "off", "idle", "live"
STATE_COLORS = {
    STATE_OFF: "#e5484d",    # detenido
    STATE_IDLE: "#f2b255",   # escuchando, sin clientes
    STATE_LIVE: "#30a46c",   # escuchando con clientes conectados
}
STATE_LABELS = {STATE_OFF: "Detenido", STATE_IDLE: "Escuchando", STATE_LIVE: "Conectado"}

_PALETTE_STYLE = (
    "QDialog{border:1px solid #4f46e5;border-radius:10px;}"
    "QLineEdit{font-size:14px;padding:8px;border:none;border-bottom:1px solid palette(mid);}"
    "QListWidget{border:none;font-size:13px;}"
    "QListWidget::item{padding:7px 10px;}"
    "QListWidget::item:selected{background:#4f46e5;color:white;}"
)
_PALETTE_ROWS = 6
_PALETTE_ROW_PX = 34


def atlasgeo_icon() -> QIcon:
    return QIcon(str(LOGO))


def state_icon(state: str, size: int = 64) -> QIcon:
    """Logo de AtlasGeo con una insignia de color segun el estado del servidor."""
    pix = QPixmap(size, size)
    pix.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    QSvgRenderer(str(LOGO)).render(painter)
    d = size * 0.38
    painter.setBrush(QColor(STATE_COLORS[state]))
    painter.setPen(QColor("#ffffff"))
    painter.drawEllipse(int(size - d - 1), int(size - d - 1), int(d), int(d))
    painter.end()
    return QIcon(pix)


class CommandPalette(QDialog):
    """Ventana flotante centrada (estilo Ctrl+K): filtra y ejecuta comandos del plugin."""

    def __init__(self, parent, commands):
        super().__init__(parent, Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self._commands = commands  # callable -> [(titulo, callable)]
        self.setMinimumWidth(460)
        self.setStyleSheet(_PALETTE_STYLE)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 6)
        layout.setSpacing(0)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Buscar comando…  (Enter ejecuta, Esc cierra)")
        self.search.textChanged.connect(self.filter)
        self.search.returnPressed.connect(self._run_current)
        self.search.installEventFilter(self)
        layout.addWidget(self.search)
        self.listing = QListWidget()
        self.listing.itemActivated.connect(lambda _item: self._run_current())
        layout.addWidget(self.listing)
        self.filter("")

    def filter(self, text):
        self.listing.clear()
        needle = text.strip().lower()
        for title, fn in self._commands():
            if needle in title.lower():
                item = QListWidgetItem(title)
                item.setData(Qt.ItemDataRole.UserRole, fn)
                self.listing.addItem(item)
        if self.listing.count():
            self.listing.setCurrentRow(0)
        self.listing.setFixedHeight(max(1, min(self.listing.count(), _PALETTE_ROWS)) * _PALETTE_ROW_PX + 4)
        self.adjustSize()

    def _run_current(self):
        item = self.listing.currentItem()
        if item is None:
            return
        fn = item.data(Qt.ItemDataRole.UserRole)
        self.accept()
        fn()

    def eventFilter(self, obj, event):
        if obj is self.search and event.type() == event.Type.KeyPress:
            step = {Qt.Key.Key_Down: 1, Qt.Key.Key_Up: -1}.get(event.key())
            if step:
                row = self.listing.currentRow() + step
                self.listing.setCurrentRow(max(0, min(row, self.listing.count() - 1)))
                return True
        return super().eventFilter(obj, event)

    def showEvent(self, event):
        super().showEvent(event)
        parent = self.parentWidget()
        if parent is not None:
            geo = parent.geometry()
            self.move(geo.center().x() - self.width() // 2, geo.top() + geo.height() // 4)
        self.search.clear()
        self.search.setFocus()
