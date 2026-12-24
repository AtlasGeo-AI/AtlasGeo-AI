"""Clase del plugin para QGIS: boton y menu, barra de estado, paleta de comandos y ciclo de vida del servidor."""

import contextlib

from qgis.core import QgsMessageLog, QgsSettings
from qgis.PyQt.QtCore import Qt, QTimer, QUrl
from qgis.PyQt.QtGui import QDesktopServices, QKeySequence
from qgis.PyQt.QtWidgets import (
    QAction,
    QCheckBox,
    QDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMenu,
    QSpinBox,
    QToolButton,
    QVBoxLayout,
    QWidget,
    QWidgetAction,
)

from . import atlasgeo_provider
from .atlas_paths import tools_path
from .server import DEFAULT_PORT, QgisMCPServer
from .ui import (
    LOG_TAG,
    MSG_WARNING,
    SHORTCUT,
    STATE_COLORS,
    STATE_IDLE,
    STATE_LABELS,
    STATE_LIVE,
    STATE_OFF,
    TOOLBUTTON_ICON_ONLY,
    TOOLBUTTON_MENU_POPUP,
    CommandPalette,
    QShortcut,
    atlasgeo_icon,
    state_icon,
)

MENU_NAME = "AtlasGeo MCP QGIS"
REPO_URL = "https://github.com/AtlasGeo-AI/AtlasGeo-AI"
SETTINGS_PREFIX = "qgis_mcp"
PORT_RANGE = (1024, 65535)
STATUS_REFRESH_MS = 1000


class QgisMCPPlugin:
    def __init__(self, iface):
        self.iface = iface
        self.server = None
        self.action = None
        self.help_action = None
        self.tool_button = None
        self._toolbar_action = None
        self.status_label = None
        self._status_timer = None
        self._shortcut = None
        self._palette = None
        self.provider = None
        self.port_spin = None
        self.autostart_cb = None

    # ------------------------------------------------------------------ estado

    def _state(self) -> str:
        if not self.server or not self.server.running:
            return STATE_OFF
        return STATE_LIVE if self.server.clients else STATE_IDLE

    def _refresh_status(self):
        """Actualiza icono, tooltip y la barra de estado inferior de QGIS."""
        state = self._state()
        n = len(self.server.clients) if self.server else 0
        port = self.server.port if self.server else self.port_spin.value()
        if state == STATE_OFF:
            text = f"MCP detenido  ·  puerto {port}"
            tip = f"MCP detenido — {SHORTCUT} o clic para iniciar"
        else:
            text = f"MCP :{port}  ·  {n} cliente{'s' if n != 1 else ''}"
            tip = f"MCP {STATE_LABELS[state].lower()} en :{port} — {n} cliente(s)"
        if self.action:
            self.action.setIcon(state_icon(state))
            self.action.setToolTip(tip)
        if self.status_label:
            self.status_label.setText(f'<span style="color:{STATE_COLORS[state]}">●</span> {text}')
            self.status_label.setToolTip(tip)

    # ------------------------------------------------------------------ paleta (Ctrl+Alt+K)

    def _palette_commands(self):
        running = self._state() != STATE_OFF
        autostart = self.autostart_cb.isChecked()
        return [
            ("Detener servidor MCP" if running else "Iniciar servidor MCP", self._palette_toggle),
            (f"Cambiar puerto (actual {self.port_spin.value()})", self._palette_port),
            ("Desactivar auto-inicio" if autostart else "Activar auto-inicio",
             lambda: self.autostart_cb.setChecked(not self.autostart_cb.isChecked())),
            ("Ayuda / instalar AtlasGeo AI", self._show_help),
        ]

    def _palette_toggle(self):
        self.action.setChecked(not self.action.isChecked())
        self.toggle_server(self.action.isChecked())

    def _palette_port(self):
        if self.server:
            self.iface.messageBar().pushWarning("QGIS MCP", "Detén el servidor para cambiar el puerto.")
            return
        port, ok = QInputDialog.getInt(self.iface.mainWindow(), "Puerto MCP", "Puerto:", self.port_spin.value(),
                                       *PORT_RANGE)
        if ok:
            self.port_spin.setValue(port)
            self._refresh_status()

    def _open_palette(self):
        if self._palette is None:
            self._palette = CommandPalette(self.iface.mainWindow(), self._palette_commands)
        self._palette.filter("")
        self._palette.show()
        self._palette.raise_()

    # ------------------------------------------------------------------ ciclo de vida

    def _menu_widget(self, widget) -> QWidgetAction:
        """Un widget (puerto, auto-inicio) como entrada del menu desplegable del boton."""
        container = QWidget()
        layout = QHBoxLayout()
        layout.setContentsMargins(6, 4, 6, 4)
        layout.addWidget(widget)
        container.setLayout(layout)
        action = QWidgetAction(self.iface.mainWindow())
        action.setDefaultWidget(container)
        return action

    def initGui(self):
        settings = QgsSettings()
        self.action = QAction(state_icon(STATE_OFF), "Run MCP Server", self.iface.mainWindow())
        self.action.setCheckable(True)
        self.action.setToolTip(f"Start MCP server on port {DEFAULT_PORT}")
        self.action.triggered.connect(self.toggle_server)

        self.port_spin = QSpinBox()
        self.port_spin.setRange(*PORT_RANGE)
        self.port_spin.setValue(settings.value(f"{SETTINGS_PREFIX}/port", DEFAULT_PORT, type=int))
        self.port_spin.setPrefix("Port: ")
        self.port_spin.valueChanged.connect(self._save_port)

        self.autostart_cb = QCheckBox("Auto-start on startup")
        self.autostart_cb.setChecked(settings.value(f"{SETTINGS_PREFIX}/autostart", False, type=bool))
        self.autostart_cb.toggled.connect(self._save_autostart)

        menu = QMenu()
        menu.addAction(self._menu_widget(self.port_spin))
        menu.addAction(self._menu_widget(self.autostart_cb))

        self.tool_button = QToolButton()
        self.tool_button.setDefaultAction(self.action)
        self.tool_button.setMenu(menu)
        self.tool_button.setPopupMode(TOOLBUTTON_MENU_POPUP)
        self.tool_button.setToolButtonStyle(TOOLBUTTON_ICON_ONLY)
        self._toolbar_action = self.iface.pluginToolBar().addWidget(self.tool_button)

        self.help_action = QAction("Help / Install AtlasGeo AI", self.iface.mainWindow())
        self.help_action.triggered.connect(self._show_help)
        self.iface.addPluginToMenu(MENU_NAME, self.action)
        self.iface.addPluginToMenu(MENU_NAME, self.help_action)

        # Estado permanente en la barra inferior de QGIS (puerto + clientes)
        self.status_label = QLabel()
        self.status_label.setTextFormat(Qt.TextFormat.RichText)
        self.status_label.setContentsMargins(8, 0, 8, 0)
        self.iface.mainWindow().statusBar().addPermanentWidget(self.status_label)
        self._status_timer = QTimer()
        self._status_timer.setInterval(STATUS_REFRESH_MS)
        self._status_timer.timeout.connect(self._refresh_status)
        self._status_timer.start()

        self._shortcut = QShortcut(QKeySequence(SHORTCUT), self.iface.mainWindow())
        self._shortcut.activated.connect(self._open_palette)
        self.port_spin.valueChanged.connect(lambda _v: self._refresh_status())
        self._refresh_status()

        self._register_provider()

        if self.autostart_cb.isChecked():
            self.action.setChecked(True)
            self.toggle_server(True)

    def _register_provider(self):
        """Grupo AtlasGeo-AI en la Caja de herramientas. Si falla, el servidor MCP sigue funcionando."""
        try:
            self.provider = atlasgeo_provider.register(tools_path(), atlasgeo_icon())
        except Exception as exc:  # noqa: BLE001 - la Caja de herramientas es un extra del plugin
            QgsMessageLog.logMessage(f"No se pudo registrar el grupo AtlasGeo-AI: {exc!s}", LOG_TAG, MSG_WARNING)
            return
        for name, error in self.provider.errors.items():
            QgsMessageLog.logMessage(f"Tool AtlasGeo omitida ({name}): {error}", LOG_TAG, MSG_WARNING)

    def _save_autostart(self, checked):
        QgsSettings().setValue(f"{SETTINGS_PREFIX}/autostart", checked)

    def _save_port(self, port):
        QgsSettings().setValue(f"{SETTINGS_PREFIX}/port", port)

    def _show_help(self):
        dlg = QDialog(self.iface.mainWindow())
        dlg.setWindowTitle("AtlasGeo AI — Setup Guide")
        dlg.setMinimumWidth(520)
        layout = QVBoxLayout()
        label = QLabel(
            "<p>This plugin is only one half of the setup. You also need <b>AtlasGeo AI</b> installed and connected "
            "to your AI client (Claude, Gemini, Cursor...) so it can talk to QGIS.</p>"
            f'<p>Full instructions are on the <a href="{REPO_URL}">GitHub repository</a>.</p>'
            "<p>By LeoDev2p</p>"
        )
        label.setWordWrap(True)
        label.setOpenExternalLinks(True)
        layout.addWidget(label)

        buttons = QHBoxLayout()
        github_btn = QToolButton()
        github_btn.setText("Open GitHub")
        github_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(REPO_URL)))
        buttons.addWidget(github_btn)
        buttons.addStretch()
        ok_btn = QToolButton()
        ok_btn.setText("OK")
        ok_btn.setMinimumWidth(80)
        ok_btn.clicked.connect(dlg.accept)
        buttons.addWidget(ok_btn)
        layout.addLayout(buttons)
        dlg.setLayout(layout)
        dlg.exec()

    def toggle_server(self, checked):
        if checked:
            port = self.port_spin.value()
            self.server = QgisMCPServer(port=port, iface=self.iface)
            if self.server.start():
                self.action.setText(f"MCP :{port}")
                self.port_spin.setEnabled(False)
            else:
                self.server = None
                self.action.setChecked(False)
        else:
            if self.server:
                self.server.stop()
                self.server = None
            self.action.setText("Run MCP Server")
            self.port_spin.setEnabled(True)
        self._refresh_status()          # icono y tooltip segun el estado real

    def unload(self):
        if self._status_timer:
            self._status_timer.stop()
            self._status_timer = None
        if self._shortcut:
            self._shortcut.setEnabled(False)
            self._shortcut.deleteLater()
            self._shortcut = None
        if self._palette:
            self._palette.deleteLater()
            self._palette = None
        if self.status_label:
            self.iface.mainWindow().statusBar().removeWidget(self.status_label)
            self.status_label.deleteLater()
            self.status_label = None
        if self.server:
            self.server.stop()
            self.server = None
        if self.provider:
            with contextlib.suppress(Exception):
                atlasgeo_provider.unregister(self.provider)
            self.provider = None
        if self.action:
            self.action.triggered.disconnect(self.toggle_server)
            self.iface.removePluginMenu(MENU_NAME, self.action)
            self.action = None
        if self.help_action:
            self.help_action.triggered.disconnect(self._show_help)
            self.iface.removePluginMenu(MENU_NAME, self.help_action)
            self.help_action = None
        if self._toolbar_action:
            self.iface.pluginToolBar().removeAction(self._toolbar_action)
            self._toolbar_action = None
        if self.port_spin:
            self.port_spin.valueChanged.disconnect(self._save_port)
        if self.autostart_cb:
            self.autostart_cb.toggled.disconnect(self._save_autostart)
