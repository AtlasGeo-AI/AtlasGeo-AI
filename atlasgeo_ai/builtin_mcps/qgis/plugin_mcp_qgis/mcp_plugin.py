import contextlib
import hmac
import importlib.util
import json
import os
import secrets
import struct
import sys
import traceback
from pathlib import Path
from typing import ClassVar

from qgis.core import (
    Qgis,
    QgsApplication,
    QgsCategorizedSymbolRenderer,
    QgsClassificationEqualInterval,
    QgsClassificationJenks,
    QgsClassificationQuantile,
    QgsFeatureRequest,
    QgsFillSymbol,
    QgsGraduatedSymbolRenderer,
    QgsLineSymbol,
    QgsMarkerSymbol,
    QgsMessageLog,
    QgsProject,
    QgsRasterLayer,
    QgsRendererCategory,
    QgsRendererRange,
    QgsSettings,
    QgsSingleSymbolRenderer,
    QgsStyle,
    QgsSymbol,
    QgsVectorLayer,
    QgsWkbTypes,
)
from qgis.PyQt.QtCore import QDate, QDateTime, QObject, Qt, QTime, QTimer, QUrl
from qgis.PyQt.QtGui import (
    QColor,
    QDesktopServices,
    QIcon,
    QKeySequence,
    QPainter,
    QPixmap,
)
from qgis.PyQt.QtNetwork import QHostAddress, QTcpServer
from qgis.PyQt.QtSvg import QSvgRenderer
from qgis.PyQt.QtWidgets import (
    QAction,
    QCheckBox,
    QDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QSpinBox,
    QToolButton,
    QVBoxLayout,
    QWidget,
    QWidgetAction,
)

try:  # Qt6: QShortcut vive en QtGui; Qt5: en QtWidgets
    from qgis.PyQt.QtGui import QShortcut
except ImportError:
    from qgis.PyQt.QtWidgets import QShortcut

BASE_DIR = Path(__file__).resolve().parent
PATH_ASSETS = BASE_DIR / "assets"

_HOST = "localhost"
_PORT = 9876
_RECV_CHUNK_SIZE = 65536
_MAX_MESSAGE_SIZE = 10 * 1024 * 1024  # 10 MB
_HEADER_STRUCT = struct.Struct(">I")
_MENU_NAME = "AtlasGeo MCP QGIS"
_TRACEBACK_CHARS = 1500


# ---------- Autenticacion y puerto compartidos con el cliente MCP ----------
INSTALL_INFO = BASE_DIR / "atlasgeo_install.json"   # lo escribe `atlasgeo install qgis`: donde esta el manifiesto de rutas


def _profile_paths() -> dict:
    """Rutas de AtlasGeo ya resueltas por atlasgeo_ai.paths. Si el Python de QGIS no tiene atlasgeo_ai, se leen del
    manifiesto que indica atlasgeo_install.json."""
    try:
        from atlasgeo_ai.paths import layout

        return layout()
    except ImportError:
        pass
    try:
        manifest = json.loads(INSTALL_INFO.read_text(encoding="utf-8"))["paths_manifest"]
        return json.loads(Path(manifest).read_text(encoding="utf-8"))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise RuntimeError("AtlasGeo no publico sus rutas: repite `atlasgeo install qgis`.") from exc


def _token_path() -> Path:
    return Path(_profile_paths()["qgis"]["token"])


def _port_path() -> Path:
    return Path(_profile_paths()["qgis"]["port_file"])


def _tools_path() -> Path:
    return Path(_profile_paths()["tools"]["qgis"])


def _provider_module():
    """atlasgeo_provider.py (grupo AtlasGeo-AI de la Caja de herramientas), cargado por ruta como en el modo sin ventana."""
    cached = sys.modules.get("atlasgeo_provider")
    if cached is not None:
        return cached
    spec = importlib.util.spec_from_file_location("atlasgeo_provider", BASE_DIR / "atlasgeo_provider.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    sys.modules["atlasgeo_provider"] = module
    return module


def _auth_enabled() -> bool:
    """QGIS_MCP_AUTH=0 desactiva el handshake (solo depuracion)."""
    return os.environ.get("QGIS_MCP_AUTH", "1").strip().lower() not in (
        "0",
        "false",
        "no",
        "off",
    )


def _load_or_create_token() -> str:
    """Token compartido: QGIS_MCP_TOKEN, o el archivo de token del manifiesto (se crea la primera vez, solo-usuario)."""
    env = os.environ.get("QGIS_MCP_TOKEN", "").strip()
    if env:
        return env
    path = _token_path()
    try:
        token = path.read_text(encoding="utf-8").strip()
        if token:
            return token
    except OSError:
        pass
    token = secrets.token_urlsafe(32)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(token)
    with contextlib.suppress(OSError):
        os.chmod(path, 0o600)
    return token


def _write_port_file(port: int) -> None:
    """Deja el puerto real donde el cliente MCP lo lee (si no hay QGIS_MCP_PORT)."""
    try:
        path = _port_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps({"port": int(port), "pid": os.getpid()}), encoding="utf-8"
        )
    except OSError:
        pass


def _remove_port_file() -> None:
    with contextlib.suppress(OSError):
        _port_path().unlink()


def _jsonable(value):
    """Convierte a algo serializable (QVariant NULL, enums, CRS...) sin lanzar."""
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, (list, tuple, set)):
        return [_jsonable(v) for v in value]
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    try:
        if value.isNull():  # QVariant / QDate NULL
            return None
    except AttributeError:
        pass
    if isinstance(value, (QDateTime, QDate, QTime)):
        return value.toString(Qt.DateFormat.ISODate)
    return str(value)


def _enum_value(value):
    """int si el enum lo permite (QGIS 3), si no su nombre (QGIS 4)."""
    try:
        return int(value)
    except (TypeError, ValueError):
        return getattr(value, "name", None) or str(value)


def _working_set_mb() -> float | None:
    """Memoria residente del proceso en MB via la API de Windows (None fuera de Windows o si falla).

    Alternativa a psutil, que no viene en el Python de QGIS."""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    class ProcessMemoryCounters(ctypes.Structure):
        _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD)] + [
            (name, ctypes.c_size_t)
            for name in (
                "PeakWorkingSetSize", "WorkingSetSize", "QuotaPeakPagedPoolUsage", "QuotaPagedPoolUsage",
                "QuotaPeakNonPagedPoolUsage", "QuotaNonPagedPoolUsage", "PagefileUsage", "PeakPagefileUsage",
            )
        ]

    counters = ProcessMemoryCounters()
    counters.cb = ctypes.sizeof(ProcessMemoryCounters)
    kernel32 = ctypes.windll.kernel32
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    psapi = ctypes.windll.psapi
    # Sin argtypes, ctypes pasa el HANDLE (64 bits) como int de C y lanza OverflowError.
    psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(ProcessMemoryCounters), wintypes.DWORD]
    psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
    ok = psapi.GetProcessMemoryInfo(kernel32.GetCurrentProcess(), ctypes.byref(counters), counters.cb)
    return counters.WorkingSetSize / (1024 * 1024) if ok else None


# ---------- Message levels -----------------------
try:
    MSG_INFO = Qgis.MessageLevel.Info
except AttributeError:
    MSG_INFO = Qgis.Info

try:
    MSG_WARNING = Qgis.MessageLevel.Warning
except AttributeError:
    MSG_WARNING = Qgis.Warning

try:
    MSG_CRITICAL = Qgis.MessageLevel.Critical
except AttributeError:
    MSG_CRITICAL = Qgis.Critical

try:
    MSG_SUCCESS = Qgis.MessageLevel.Success
except AttributeError:
    MSG_SUCCESS = MSG_INFO  # Fallback for older QGIS versions

try:
    TOOLBUTTON_MENU_POPUP = QToolButton.ToolButtonPopupMode.MenuButtonPopup
except AttributeError:
    TOOLBUTTON_MENU_POPUP = QToolButton.MenuButtonPopup

try:
    TOOLBUTTON_ICON_ONLY = Qt.ToolButtonStyle.ToolButtonIconOnly
except AttributeError:
    TOOLBUTTON_ICON_ONLY = Qt.ToolButtonIconOnly

# * ------- Qgis server -----------------


_MAX_FEATURES_PER_CALL = 500
_DEFERRED = object()  # sentinela: el handler respondera mas tarde
_MAX_WKT_CHARS = 20000
_MAX_UNAUTH_SIZE = 64 * 1024  # un cliente sin autenticar solo puede enviar el handshake


def _adopt_temporary_layers(algorithm, results, context) -> dict:
    """Salidas de un algoritmo como {clave: texto}. Las capas TEMPORALES (TEMPORARY_OUTPUT) viven en el contexto
    del algoritmo y se perderian al terminar: se pasan al proyecto y la salida pasa a ser su id, para que el
    siguiente paso las use como INPUT sin escribir nada en disco. Nunca lanza: ante un fallo deja el texto original."""
    out: dict = {}
    base = str(algorithm).split(":")[-1]
    adopted = False
    for key, value in dict(results or {}).items():
        if isinstance(value, str) and context is not None:
            try:
                layer = None
                take = getattr(context, "takeResultLayer", None)
                if take is not None:
                    layer = take(value)
                if layer is None:
                    store = context.temporaryLayerStore()
                    found = store.mapLayer(value)
                    layer = store.takeMapLayer(found) if found is not None else None
                if layer is not None and layer.id() == value:  # solo si el valor ES el id de esa capa
                    layer.setName(f"{base}_{key}")
                    QgsProject.instance().addMapLayer(layer)
                    out[key] = layer.id()
                    adopted = True
                    continue
            except Exception as exc:  # noqa: BLE001 - adoptar es un extra: el resultado original no se pierde
                QgsMessageLog.logMessage(f"No se pudo adoptar la capa temporal '{key}': {exc}", "MCP", MSG_WARNING)
        out[key] = str(value)
    if adopted:
        out["NOTA_temporal"] = (
            "Capa temporal en el proyecto (no hay archivo): usa su id como INPUT del siguiente paso. "
            "Guarda en disco solo el resultado final."
        )
    return out


class QgisMCPServer(QObject):
    """Server class to handle network connections and execute QGIS commands natively with Qt."""

    LOG_TAG: ClassVar[str] = "MCP"
    MAX_CLIENTS: ClassVar[int] = 10

    def __init__(self, host=_HOST, port=_PORT, iface=None):
        super().__init__()
        self.host = host
        self.port = port
        self.iface = iface
        self.running = False
        self.server = None
        self.clients = {}
        self.authed = set()
        self._jobs = (
            {}
        )  # socket -> [QgsProcessingFeedback] en curso (se cancelan al desconectar)
        self._active_runs = (
            {}
        )  # id(task) -> (task, context, feedback): evita que el GC los libere
        self.auth_required = _auth_enabled()
        self.token = _load_or_create_token() if self.auth_required else ""

    def _authenticate(self, client_sock, command) -> bool:
        """Primer mensaje de cada conexion: {"auth": token}. Falla -> cierre inmediato (con log)."""
        supplied = command.get("auth") if isinstance(command, dict) else None
        if isinstance(supplied, str) and hmac.compare_digest(
            supplied.encode("utf-8"), self.token.encode("utf-8")
        ):
            self.authed.add(client_sock)
            self._send_response(
                client_sock, {"status": "success", "result": {"authenticated": True}}
            )
            return True
        QgsMessageLog.logMessage(
            "Conexion rechazada: falta o es invalido el token de autenticacion (QGIS_MCP_AUTH=0 lo desactiva)",
            self.LOG_TAG,
            MSG_WARNING,
        )
        self._send_response(client_sock, {"status": "error", "message": "unauthorized"})
        client_sock.disconnectFromHost()
        return False

    def start(self):
        """Start the async QTcpServer"""
        self.server = QTcpServer(self)
        self.server.newConnection.connect(self.on_new_connection)

        address = QHostAddress(self.host)
        if self.host.lower() == "localhost":
            address = QHostAddress(QHostAddress.SpecialAddress.LocalHost)

        if self.server.listen(address, self.port):
            self.running = True
            _write_port_file(self.port)
            QgsMessageLog.logMessage(
                f"QGIS MCP server (QtNative) started on {self.host}:{self.port}",
                self.LOG_TAG,
                MSG_INFO,
            )
            return True
        else:
            QgsMessageLog.logMessage(
                f"Failed to start server: {self.server.errorString()}",
                self.LOG_TAG,
                MSG_WARNING,
            )
            self.server = None
            return False

    def on_new_connection(self):
        """Handle incoming TCP connections cleanly on the Qt Event Loop"""
        while self.server.hasPendingConnections():
            client_sock = self.server.nextPendingConnection()

            if len(self.clients) >= self.MAX_CLIENTS:
                client_sock.disconnectFromHost()
                continue

            self.clients[client_sock] = b""
            # Attach readyRead directly to parse data when available natively
            client_sock.readyRead.connect(
                lambda sock=client_sock: self.on_ready_read(sock)
            )
            client_sock.disconnected.connect(
                lambda sock=client_sock: self.on_disconnected(sock)
            )

            QgsMessageLog.logMessage(
                f"Connected to client ({len(self.clients)} active)",
                self.LOG_TAG,
                MSG_INFO,
            )

    def on_ready_read(self, client_sock):
        """Slot invoked directly when the socket has incoming data."""
        data_bytes = client_sock.readAll().data()
        if not data_bytes:
            return

        buf = self.clients.get(client_sock, b"") + data_bytes

        if (
            self.auth_required
            and client_sock not in self.authed
            and len(buf) > _MAX_UNAUTH_SIZE
        ):
            # Sin autenticar solo cabe el handshake ({"auth": token}): nada de bufferes enormes.
            QgsMessageLog.logMessage(
                "Mensaje demasiado grande antes de autenticar",
                self.LOG_TAG,
                MSG_WARNING,
            )
            self.clients[client_sock] = b""
            client_sock.disconnectFromHost()
            return

        if len(buf) > _MAX_MESSAGE_SIZE:
            # Drop connection if buffer grows too huge
            client_sock.disconnectFromHost()
            return

        # Process complete length-prefixed messages
        while len(buf) >= 4:
            msg_len = _HEADER_STRUCT.unpack(buf[:4])[0]
            if msg_len > _MAX_MESSAGE_SIZE:
                QgsMessageLog.logMessage("Message too large", self.LOG_TAG, MSG_WARNING)
                client_sock.disconnectFromHost()
                return
            if len(buf) < 4 + msg_len:
                break  # Incomplete message, wait for next readyRead

            msg_bytes = buf[4 : 4 + msg_len]
            buf = buf[4 + msg_len :]

            try:
                command = json.loads(msg_bytes.decode("utf-8"))
            except (json.JSONDecodeError, UnicodeDecodeError) as e:
                QgsMessageLog.logMessage(
                    f"Malformed request: {e!s}", self.LOG_TAG, MSG_WARNING
                )
                self._send_response(
                    client_sock,
                    {
                        "status": "error",
                        "message": f"Invalid JSON: {e!s}",
                    },
                )
                continue

            if self.auth_required and client_sock not in self.authed:
                if not self._authenticate(client_sock, command):
                    self.clients[client_sock] = b""
                    return
                continue
            if (
                isinstance(command, dict)
                and "auth" in command
                and "type" not in command
            ):
                # Cliente con handshake y autenticacion desactivada: se acepta sin validar.
                self._send_response(
                    client_sock,
                    {"status": "success", "result": {"authenticated": True}},
                )
                continue

            # Process command (None = el handler responde despues, p. ej. run_processing en segundo plano)
            response = self.execute_command(command, client_sock)
            if response is not None:
                self._send_response(client_sock, response)

        self.clients[client_sock] = buf

    def execute_command(self, command, client_sock=None):
        """Execute a command. Devuelve None si la respuesta se enviara de forma diferida."""
        try:
            cmd_type = command.get("type")
            params = command.get("params", {})

            handlers = {
                "ping": self.ping,
                "search_geoprocessing_tools": self.search_geoprocessing_tools,
                "get_algorithm_details": self.get_algorithm_details,
                "run_processing": self.run_processing,
                "get_project_context": self.get_project_context,
                "get_layer_features": self.get_layer_features,
                "get_selection": self.get_selection,
                "load_layer_from_path": self.load_layer_from_path,
                "load_postgis_layer": self.load_postgis_layer,
                "save_project": self.save_project,
                "remove_layer": self.remove_layer,
                "remove_temporary_layers": self.remove_temporary_layers,
                "delete_file": self.delete_file,
                "show_message": self.show_message,
                "run_qgis_code": self.run_qgis_code,
                "get_health_status": self.get_health_status,
                "list_active_tasks": self.list_active_tasks,
                "refresh_atlasgeo_tools": self.refresh_atlasgeo_tools,
            }

            handler = handlers.get(cmd_type)
            if handler:
                try:
                    QgsMessageLog.logMessage(
                        f"Executing: {cmd_type}", self.LOG_TAG, MSG_INFO
                    )
                    if cmd_type == "run_processing" and client_sock is not None:
                        params = {
                            **params,
                            "_reply": lambda resp, sock=client_sock: self._reply_later(
                                sock, resp
                            ),
                            "_client": client_sock,
                        }
                    result = handler(**params)
                    if result is _DEFERRED:
                        return None
                    return {"status": "success", "result": result}
                except Exception as e:
                    QgsMessageLog.logMessage(
                        f"Error in {cmd_type}: {e!s}", self.LOG_TAG, MSG_CRITICAL
                    )
                    return {"status": "error", "message": str(e)}
            else:
                QgsMessageLog.logMessage(
                    f"Unknown command: {cmd_type}", self.LOG_TAG, MSG_WARNING
                )
                return {
                    "status": "error",
                    "message": f"Unknown command type: {cmd_type}",
                }

        except Exception as e:
            QgsMessageLog.logMessage(
                f"Error executing command: {e!s}", self.LOG_TAG, MSG_CRITICAL
            )
            return {"status": "error", "message": str(e)}

    def _reply_later(self, client_sock, response):
        """Envia una respuesta diferida si el cliente sigue conectado."""
        if client_sock in self.clients:
            self._send_response(client_sock, response)

    def _send_response(self, client_sock, response):
        """Send length-prefixed JSON natively via QTcpSocket."""
        try:
            resp_bytes = json.dumps(response, default=str).encode("utf-8")
        except (
            Exception
        ) as e:  # noqa: BLE001 - un resultado raro no debe dejar al cliente esperando
            QgsMessageLog.logMessage(
                f"Respuesta no serializable: {e!s}", self.LOG_TAG, MSG_CRITICAL
            )
            resp_bytes = json.dumps(
                {"status": "error", "message": f"Respuesta no serializable: {e!s}"}
            ).encode("utf-8")
        header = _HEADER_STRUCT.pack(len(resp_bytes))
        client_sock.write(header + resp_bytes)
        client_sock.flush()

    def on_disconnected(self, client_sock):
        """Clean up when client closes the socket."""
        self.authed.discard(client_sock)
        for feedback in self._jobs.pop(client_sock, []):
            feedback.cancel()
        if client_sock in self.clients:
            del self.clients[client_sock]
        client_sock.deleteLater()
        QgsMessageLog.logMessage(
            f"Client disconnected ({len(self.clients)} active)", self.LOG_TAG, MSG_INFO
        )

    def stop(self):
        """Stop the server natively."""
        self.running = False
        for feedbacks in list(self._jobs.values()):
            for feedback in feedbacks:
                with contextlib.suppress(Exception):
                    feedback.cancel()
        self._jobs.clear()
        if self.server:
            self.server.close()
            self.server.deleteLater()
            self.server = None

        for client_sock in list(self.clients):
            with contextlib.suppress(Exception):
                client_sock.disconnectFromHost()
        self.clients.clear()
        self.authed.clear()
        _remove_port_file()

        QgsMessageLog.logMessage("QGIS MCP server stopped", self.LOG_TAG, MSG_INFO)

    # *  Command handlers ----------------------------------------

    def ping(self, **kwargs):
        """Check connection between MCP server and QGIS plugin."""
        return {"pong": True}

    def search_geoprocessing_tools(self, search: str, **kwargs):
        """Search for QGIS processing algorithms by display name."""
        registry = QgsApplication.processingRegistry()
        algs = registry.algorithms()

        filtrados = [a for a in algs if search.lower() in a.displayName().lower()]

        # Devolver un resumen serializable a JSON
        return [
            {
                "id": a.id(),
                "title": a.displayName(),
                "description_short": a.shortDescription(),
                "tags": a.tags(),
            }
            for a in filtrados[:15]
        ]

    def get_algorithm_details(self, alg_id, **kwargs):
        """Get parameter definitions and details for a specific algorithm."""
        alg = QgsApplication.processingRegistry().algorithmById(alg_id)
        if not alg:
            return {"error": "Algorithm not found"}

        detalles = {"id": alg.id(), "name": alg.displayName(), "parameters": []}

        for param in alg.parameterDefinitions():
            detalles["parameters"].append(
                {
                    "name": param.name(),
                    "description": param.description(),
                    "type": param.type(),
                    "default_value": _jsonable(param.defaultValue()),
                }
            )

        return detalles

    def run_processing(
        self,
        algorithm: str,
        parameter: dict = None,
        _reply=None,
        _client=None,
        **kwargs,
    ):
        """Run a QGIS Processing algorithm.

        Con cliente socket se ejecuta en un QgsProcessingAlgRunnerTask (hilo de fondo: la UI de QGIS
        no se congela) y la respuesta se envia al terminar. Si el algoritmo no admite hilos
        (FlagNoThreading) o no hay canal de respuesta, corre de forma sincrona.

        Args:
            algorithm: Full algorithm ID (e.g. 'native:buffer').
            parameter: Dict of algorithm parameters with exact names from
                       get_algorithm_details (e.g. {'INPUT': 'path', 'DISTANCE': 100}).
        """
        from qgis.core import (
            QgsApplication,
            QgsProcessingAlgorithm,
            QgsProcessingAlgRunnerTask,
            QgsProcessingContext,
            QgsProcessingFeedback,
            QgsProcessingParameterDefinition,
        )

        params = parameter or {}
        alg =QgsApplication.processingRegistry().createAlgorithmById(algorithm)
        if alg is None:
            raise Exception(f"Processing error: Algorithm '{algorithm}' not found")

        # Destinos obligatorios sin valor => salida temporal (paso intermedio), como promete la tool.
        params = dict(params)
        for dest in alg.destinationParameterDefinitions():
            if dest.name() not in params and not (dest.flags() & QgsProcessingParameterDefinition.FlagOptional):
                params[dest.name()] = "TEMPORARY_OUTPUT"

        context = QgsProcessingContext()
        feedback = QgsProcessingFeedback()
        if QgsProject.instance():
            context.setProject(QgsProject.instance())

        no_threading = bool(alg.flags() & QgsProcessingAlgorithm.FlagNoThreading)
        if _reply is None or _client is None or no_threading:
            return self._run_processing_sync(algorithm, params, context, feedback)

        ok, msg = alg.checkParameterValues(params, context)
        if not ok:
            raise Exception(f"Processing error: invalid parameters: {msg}")

        task = QgsProcessingAlgRunnerTask(alg, params, context, feedback)
        key = id(task)
        self._active_runs[key] = (
            task,
            context,
            feedback,
        )  # mantener vivos hasta terminar
        self._jobs.setdefault(_client, []).append(feedback)

        def _done(successful, results=None):
            # Nunca debe lanzar (es un slot de Qt) y SIEMPRE debe liberar y responder: si no, el cliente espera.
            self._active_runs.pop(key, None)
            lst = self._jobs.get(_client)
            if lst is not None:
                if feedback in lst:
                    lst.remove(feedback)
                if not lst:
                    self._jobs.pop(_client, None)
            try:
                if successful:
                    resp = {
                        "status": "success",
                        "result": {
                            "algorithm": algorithm,
                            "output": _adopt_temporary_layers(
                                algorithm, results, context
                            ),
                        },
                    }
                else:
                    detail = feedback.htmlLog() if hasattr(feedback, "htmlLog") else ""
                    resp = {
                        "status": "error",
                        "message": "Processing error: algorithm failed"
                        + (f" | log: {detail}" if detail else ""),
                    }
            except Exception as exc:  # noqa: BLE001
                resp = {"status": "error", "message": f"Processing error: {exc!s}"}
            try:
                _reply(resp)
            except Exception as exc:  # noqa: BLE001
                QgsMessageLog.logMessage(
                    f"No se pudo responder run_processing: {exc!s}",
                    self.LOG_TAG,
                    MSG_WARNING,
                )

        try:
            task.executed.connect(_done)
            QgsApplication.taskManager().addTask(task)
        except Exception:
            # No se pudo encolar: no dejar la tarea ni el feedback colgados (el error llega al cliente).
            self._active_runs.pop(key, None)
            lst = self._jobs.get(_client, [])
            if feedback in lst:
                lst.remove(feedback)
            if not lst:
                self._jobs.pop(_client, None)
            raise
        return _DEFERRED

    def _run_processing_sync(self, algorithm, params, context, feedback) -> dict:
        try:
            try:
                from qgis import processing
            except ImportError:
                import processing
            try:
                results = processing.run(
                    algorithm, params, context=context, feedback=feedback
                )
            except Exception as exc:  # noqa: BLE001
                detail = feedback.htmlLog() if hasattr(feedback, "htmlLog") else ""
                raise Exception(f"{exc}" + (f" | log: {detail}" if detail else ""))
            return {
                "algorithm": algorithm,
                "output": _adopt_temporary_layers(algorithm, results, context),
            }
        except Exception as e:
            raise Exception(f"Processing error: {str(e)}")

    def get_project_context(self, **kwargs):
        """Snapshot of loaded layers, fields, and project CRS."""
        layers = QgsProject.instance().mapLayers().values()
        context = []
        for layer in layers:
            # Obtenemos los nombres de los campos si es vectorial
            is_vector = isinstance(layer, QgsVectorLayer)
            fields = [f.name() for f in layer.fields()] if is_vector else []

            entry = {
                "name": layer.name(),
                "id": layer.id(),
                "type": (
                    "Vector"
                    if is_vector
                    else (
                        "Raster" if isinstance(layer, QgsRasterLayer) else "Other"
                    )
                ),
                "geometry": (
                    _enum_value(layer.geometryType()) if is_vector else "N/A"
                ),
                "source": layer.source(),
                "fields": fields,
                "crs": layer.crs().authid(),
                # Una capa de memoria es el resultado temporal de un paso intermedio (ver remove_temporary_layers).
                "is_temporary": layer.providerType() == "memory",
            }
            extent = layer.extent()
            entry["extent"] = [extent.xMinimum(), extent.yMinimum(), extent.xMaximum(), extent.yMaximum()]
            if is_vector:
                entry["geometry_type"] = QgsWkbTypes.geometryDisplayString(layer.geometryType())
                entry["feature_count"] = layer.featureCount()
            elif isinstance(layer, QgsRasterLayer):
                entry["size"] = [layer.width(), layer.height()]
                entry["bands"] = layer.bandCount()
            context.append(entry)
        return context

    def load_layer_from_path(self, path: str, name: str = "Nueva Capa", **kwargs):
        """Load a vector or raster file from disk into the project."""
        import os

        # `archivo.gpkg|layername=capa` es la sintaxis de QGIS/OGR para elegir una capa: el archivo es lo de antes del `|`.
        file_part = path.split("|", 1)[0]
        if not os.path.exists(file_part):
            return {"error": f"The path {file_part} does not exist"}

        # Detectar si es raster o vector por extensión; si no se reconoce, se prueba raster y luego vector.
        ext = os.path.splitext(file_part)[1].lower()
        raster_ext = {
            ".tif",
            ".tiff",
            ".asc",
            ".img",
            ".vrt",
            ".dat",
            ".jp2",
            ".nc",
            ".hgt",
            ".bil",
            ".envi",
        }
        vector_ext = {
            ".shp",
            ".gpkg",
            ".geojson",
            ".json",
            ".kml",
            ".csv",
            ".sqlite",
            ".gml",
            ".dxf",
        }
        layer = None
        if ext in vector_ext:
            layer = QgsVectorLayer(path, name, "ogr")
        elif ext in raster_ext:
            layer = QgsRasterLayer(path, name, "gdal")
        else:
            layer = QgsRasterLayer(path, name, "gdal")
            if not layer.isValid():
                layer = QgsVectorLayer(path, name, "ogr")
            if not layer.isValid():
                return {"error": "Format not supported"}

        if not layer.isValid():
            return {"error": "The layer is invalid or corrupt"}

        QgsProject.instance().addMapLayer(layer)
        out = {"status": "success", "layer_id": layer.id(), "name": layer.name()}
        # Un GeoPackage/SpatiaLite con varias capas carga solo la primera: se avisa de las demas.
        if "|" not in path and isinstance(layer, QgsVectorLayer):
            names = [s.split("!!::!!")[1] for s in layer.dataProvider().subLayers() if "!!::!!" in s]
            if len(names) > 1:
                out["warning"] = (
                    f"El archivo tiene {len(names)} capas y se cargo solo una. Capas: {names}. "
                    "Para otra usa la ruta con '|layername=<capa>'."
                )
                out["available_layers"] = names
        return out

    def load_postgis_layer(
        self, connection: str, schema: str, table: str, geom_column: str = "geom", name: str = "",
        key_column: str = "", sql: str = "", **kwargs,
    ):
        """Load a PostGIS table using a PostgreSQL connection saved in QGIS (credentials never leave QGIS)."""
        from qgis.core import QgsDataSourceUri, QgsProviderRegistry

        meta = QgsProviderRegistry.instance().providerMetadata("postgres")
        if meta is None:
            return {"error": "El proveedor PostgreSQL de QGIS no esta disponible"}
        saved = meta.connections()
        if connection not in saved:
            return {"error": f"No hay una conexion PostgreSQL de QGIS llamada '{connection}'. Disponibles: {sorted(saved)}"}
        uri = QgsDataSourceUri(meta.createConnection(connection).uri())
        # Sin contrasena guardada QGIS abre un dialogo MODAL y todo el MCP queda colgado hasta el timeout: se corta antes.
        if not (uri.password() or uri.authConfigId() or uri.service()):
            return {"error": f"La conexion '{connection}' no guarda la contrasena ni usa autenticacion de QGIS: cargarla abriria un "
                             "dialogo de credenciales y bloquearia QGIS. En QGIS: Explorador > PostgreSQL > Editar conexion > "
                             "Guardar usuario/contrasena (o configura una autenticacion)."}
        uri.setDataSource(schema, table, geom_column, sql or "", key_column or "")
        layer = QgsVectorLayer(uri.uri(False), name or f"{schema}.{table}", "postgres")
        if not layer.isValid():
            return {"error": f"No se pudo cargar {schema}.{table} (revisa el nombre, la columna de geometria '{geom_column}' y "
                             f"si la tabla tiene clave primaria: si no, pasa key_column)"}
        QgsProject.instance().addMapLayer(layer)
        return {"status": "success", "layer_id": layer.id(), "name": layer.name(), "crs": layer.crs().authid(),
                "features": layer.featureCount()}

    def save_project(self, path: str = "", **kwargs) -> dict:
        """Save the current QGIS project to disk.

        Args:
            path: Absolute file path where the project will be saved
                  (.qgz or .qgs extension). If empty, saves to the
                  project's current path (must have been saved before).
        """
        import os

        project = QgsProject.instance()

        if not path:
            current = project.fileName()
            if not current:
                return {
                    "error": "The project has no path. Specify a path using the 'path' parameter."
                }
            path = current

        # Solo archivos de proyecto: no se puede usar para sobrescribir un archivo cualquiera.
        ext = os.path.splitext(str(path))[1].lower()
        if ext not in (".qgz", ".qgs"):
            return {
                "error": f"save_project solo guarda proyectos .qgz o .qgs (recibido: '{ext}')"
            }

        directory = os.path.dirname(path)
        if directory and not os.path.exists(directory):
            try:
                os.makedirs(directory, exist_ok=True)
            except OSError as e:
                return {"error": f"Could not create directory: {e}"}

        ok = project.write(path)
        if ok:
            return {
                "status": "success",
                "path": path,
                "message": f"Project saved in {path}",
            }
        return {"error": f"QGIS could not save the project to {path}"}

    def remove_layer(self, layer_id: str, **kwargs) -> dict:
        """Remove a layer from the QGIS project by ID (does not delete the file)."""
        project = QgsProject.instance()
        layer = project.mapLayer(layer_id)
        if not layer:
            return {"error": f"Layer not found: {layer_id}"}
        name = layer.name()
        project.removeMapLayer(layer_id)
        return {
            "status": "success",
            "message": f"Layer '{name}' removed from project (file on disk intact)",
        }

    def remove_temporary_layers(self, **kwargs) -> dict:
        """Quita del proyecto las capas de memoria (resultados temporales de run_processing). No toca archivos."""
        project = QgsProject.instance()
        temp = [lyr for lyr in project.mapLayers().values() if lyr.providerType() == "memory"]
        names = [lyr.name() for lyr in temp]
        for lyr in temp:
            project.removeMapLayer(lyr.id())
        return {"status": "success", "removed": len(names), "layers": names}

    def delete_file(self, path: str, confirm: bool = False, **kwargs) -> dict:
        """Delete a project file (.qgz / .qgs) from disk permanently.

        Restricted to QGIS project file extensions for safety.
        The server asks the user first; the plugin also requires `confirm` to be literally True.
        """
        if confirm is not True:
            return {
                "error": "delete_file requires confirm=true (explicit confirmation)"
            }

        allowed_ext = {".qgz", ".qgs"}
        ext = os.path.splitext(path)[1].lower()
        if ext not in allowed_ext:
            return {
                "error": (
                    "Only QGIS project files (.qgz, .qgs) can be deleted. "
                    f"Received extension: '{ext}'"
                )
            }

        if not os.path.exists(path):
            return {"error": f"The file does not exist: {path}"}

        try:
            os.remove(path)
            return {"status": "success", "message": f"Archivo eliminado: {path}"}
        except OSError as e:
            return {"error": f"Could not delete file: {e}"}

    def get_layer_features(
        self,
        layer_id: str,
        limit: int = 10,
        offset: int = 0,
        filter_expression: str = "",
        include_geometry: bool = False,
        **kwargs,
    ) -> dict:
        """Read features from a vector layer and return them as a JSON-safe dict.

        Supports pagination (limit/offset) and QGIS expression filtering.
        """
        project = QgsProject.instance()
        layer = project.mapLayer(layer_id)
        if not layer:
            return {"error": f"Layer not found: {layer_id}"}
        if not isinstance(layer, QgsVectorLayer):
            return {"error": "get_layer_features only works with vector layers"}

        fields = [f.name() for f in layer.fields()]

        # Topes: un limit gigante o un WKT enorme no deben congelar QGIS ni inundar al LLM.
        limit = max(1, min(int(limit), _MAX_FEATURES_PER_CALL))
        offset = max(0, int(offset))

        request = QgsFeatureRequest()
        if filter_expression:
            from qgis.core import QgsExpression

            expr = QgsExpression(filter_expression)
            if expr.hasParserError():
                return {"error": f"Expresion de filtro invalida: {expr.parserErrorString()}", "filter_expression": filter_expression}
            request.setFilterExpression(filter_expression)
        if not include_geometry:
            request.setFlags(QgsFeatureRequest.NoGeometry)
        request.setLimit(offset + limit)

        features_out = []
        skipped = 0
        for feat in layer.getFeatures(request):
            if skipped < offset:
                skipped += 1
                continue

            attrs = {}
            for field in fields:
                val = feat[field]
                if isinstance(val, (int, float, str, bool, type(None))):
                    attrs[field] = val
                else:
                    attrs[field] = str(val)

            feat_dict = {"id": feat.id(), "attributes": attrs}

            if include_geometry:
                geom = feat.geometry()
                if geom and not geom.isEmpty():
                    wkt = geom.asWkt(precision=6)
                    if len(wkt) > _MAX_WKT_CHARS:
                        feat_dict["geometry_wkt"] = wkt[:_MAX_WKT_CHARS]
                        feat_dict["geometry_truncated"] = True
                    else:
                        feat_dict["geometry_wkt"] = wkt

            features_out.append(feat_dict)
            if len(features_out) >= limit:
                break

        return {
            "layer_id": layer_id,
            "layer_name": layer.name(),
            "total_features": layer.featureCount(),
            "returned": len(features_out),
            "offset": offset,
            "limit": limit,
            "fields": fields,
            "features": features_out,
        }

    def get_selection(self, layer_id: str, **kwargs) -> dict:
        """Return the features currently selected by the user on the QGIS canvas."""
        project = QgsProject.instance()
        layer = project.mapLayer(layer_id)
        if not layer:
            return {"error": f"Layer not found: {layer_id}"}
        if not isinstance(layer, QgsVectorLayer):
            return {"error": "The selection only applies to vector layers"}

        fields = [f.name() for f in layer.fields()]
        selected = layer.selectedFeatures()

        features_out = []
        for feat in selected:
            attrs = {}
            for field in fields:
                val = feat[field]
                if isinstance(val, (int, float, str, bool, type(None))):
                    attrs[field] = val
                else:
                    attrs[field] = str(val)
            geom = feat.geometry()
            feat_dict = {"id": feat.id(), "attributes": attrs}
            if geom and not geom.isEmpty():
                feat_dict["geometry_wkt"] = geom.asWkt(precision=6)
            features_out.append(feat_dict)

        return {
            "layer_id": layer_id,
            "layer_name": layer.name(),
            "selected_count": len(features_out),
            "fields": fields,
            "features": features_out,
        }

    def show_message(
        self, text: str, level: str = "info", duration: int = 5, **kwargs
    ) -> dict:
        """Display a message in the QGIS message bar for user feedback."""
        if not self.iface:
            return {
                "error": "iface unavailable — the server was not started from the plugin"
            }

        level_map = {
            "info": MSG_INFO,
            "warning": MSG_WARNING,
            "error": MSG_CRITICAL,
            "success": MSG_SUCCESS,
        }
        qgis_level = level_map.get(level.lower(), MSG_INFO)

        self.iface.messageBar().pushMessage(
            "Claude MCP",
            text,
            level=qgis_level,
            duration=duration,
        )
        return {"status": "success", "message": f"Mostrado en QGIS: {text}"}

    def run_qgis_code(self, code: str, **kwargs):
        """
        Run arbitrary Python code within the QGIS environment.
        The execution context exposes the most frequently used classes and instances
        so the LLM doesn't need to import anything manually:
        """
        try:
            iface_obj = getattr(sys.modules.get("qgis.utils"), "iface", None)
            globals_dict = {
                # -- Proyecto y UI --
                "QgsProject": QgsProject,
                "QgsApplication": QgsApplication,
                "iface": iface_obj,
                "canvas": iface_obj.mapCanvas() if iface_obj else None,
                # -- Geoprocesamiento --
                "processing": sys.modules.get("processing"),
                # -- Simbología: renderers --
                "QgsGraduatedSymbolRenderer": QgsGraduatedSymbolRenderer,
                "QgsCategorizedSymbolRenderer": QgsCategorizedSymbolRenderer,
                "QgsSingleSymbolRenderer": QgsSingleSymbolRenderer,
                "QgsRendererRange": QgsRendererRange,
                "QgsRendererCategory": QgsRendererCategory,
                # -- Simbología: símbolos --
                "QgsSymbol": QgsSymbol,
                "QgsFillSymbol": QgsFillSymbol,
                "QgsLineSymbol": QgsLineSymbol,
                "QgsMarkerSymbol": QgsMarkerSymbol,
                # -- Clasificación automática --
                "QgsClassificationJenks": QgsClassificationJenks,
                "QgsClassificationQuantile": QgsClassificationQuantile,
                "QgsClassificationEqualInterval": QgsClassificationEqualInterval,
                # -- Estilos y color --
                "QgsStyle": QgsStyle,
                "QColor": QColor,
            }
            # Capture stdout so print() statements are visible to the LLM
            import io

            stdout_capture = io.StringIO()
            globals_dict["_result"] = None  # LLM can set this to return structured data

            import sys as _sys

            _old_stdout = _sys.stdout
            _sys.stdout = stdout_capture
            try:
                exec(code, globals_dict)
            finally:
                _sys.stdout = _old_stdout

            output = stdout_capture.getvalue()
            result = globals_dict.get("_result")

            response = {"status": "success"}
            if output:
                response["output"] = output.strip()
            if result is not None:
                response["result"] = result
            if not output and result is None:
                response["message"] = "Código ejecutado correctamente"
            return response
        except (Exception, SystemExit) as e:
            # SystemExit (sys.exit()/quit() en el codigo del LLM) no debe cerrar ni tumbar QGIS.
            return {
                "error": f"Error de ejecución: {(str(e) or type(e).__name__)}",
                "traceback": traceback.format_exc()[-_TRACEBACK_CHARS:],
            }

    def get_health_status(self, **kwargs):
        """Returns QGIS version, memory usage, and task manager status."""
        import os

        try:
            import psutil

            process = psutil.Process(os.getpid())
            memory_mb = process.memory_info().rss / (1024 * 1024)
            cpu_pct = process.cpu_percent()
        except ImportError:
            cpu_pct = None
            try:
                memory_mb = _working_set_mb()
            except (OSError, AttributeError):
                memory_mb = None

        return {
            "qgis_version": Qgis.QGIS_VERSION,
            "os": sys.platform,
            "memory_usage_mb": round(memory_mb, 2) if memory_mb is not None else None,
            "cpu_usage_percent": cpu_pct,
            "active_tasks_count": len(QgsApplication.taskManager().activeTasks()),
            "total_layers": QgsProject.instance().count(),
            "project_path": QgsProject.instance().fileName(),
        }

    def list_active_tasks(self, **kwargs):
        """Returns a list of descriptions and progress for all active tasks."""
        tasks = QgsApplication.taskManager().activeTasks()
        return [
            {
                "description": task.description(),
                "progress": round(task.progress(), 1),
                "is_running": task.isActive(),
                "can_cancel": task.canCancel(),
            }
            for task in tasks
        ]


    def refresh_atlasgeo_tools(self, **kwargs):
        """Recarga el grupo AtlasGeo-AI de la Caja de herramientas (tras guardar o cambiar una tool, sin reiniciar QGIS)."""
        module = _provider_module()
        provider = QgsApplication.processingRegistry().providerById(module.PROVIDER_ID)
        if provider is None:
            provider = module.register(_tools_path(), _atlasgeo_icon())
        else:
            provider.refreshAlgorithms()
        return provider.summary()


# ---------- UI: iconos de estado y paleta de comandos ----------
_STATE_OFF, _STATE_IDLE, _STATE_LIVE = "off", "idle", "live"
_STATE_COLORS = {
    _STATE_OFF: "#e5484d",  # detenido
    _STATE_IDLE: "#f2b255",  # escuchando, sin clientes
    _STATE_LIVE: "#30a46c",  # escuchando con clientes conectados
}
_STATE_LABELS = {
    _STATE_OFF: "Detenido",
    _STATE_IDLE: "Escuchando",
    _STATE_LIVE: "Conectado",
}
_SHORTCUT = "Ctrl+Alt+K"  # Ctrl+K ya es el buscador (locator) de QGIS


def _atlasgeo_icon() -> QIcon:
    return QIcon(str(PATH_ASSETS / "icons" / "atlasgeo.svg"))


def _state_icon(state: str, size: int = 64) -> QIcon:
    """Logo de AtlasGeo con una insignia de color segun el estado del servidor."""
    pix = QPixmap(size, size)
    pix.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    QSvgRenderer(str(PATH_ASSETS / "icons" / "atlasgeo.svg")).render(painter)
    d = size * 0.38
    painter.setBrush(QColor(_STATE_COLORS[state]))
    painter.setPen(QColor("#ffffff"))
    painter.drawEllipse(int(size - d - 1), int(size - d - 1), int(d), int(d))
    painter.end()
    return QIcon(pix)


class _CommandPalette(QDialog):
    """Ventana flotante centrada (estilo Ctrl+K): filtra y ejecuta comandos del plugin."""

    def __init__(self, parent, commands):
        super().__init__(
            parent, Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint
        )
        self._commands = commands  # [(titulo, callable)]
        self.setMinimumWidth(460)
        self.setStyleSheet(
            "QDialog{border:1px solid #4f46e5;border-radius:10px;}"
            "QLineEdit{font-size:14px;padding:8px;border:none;"
            "border-bottom:1px solid palette(mid);}"
            "QListWidget{border:none;font-size:13px;}"
            "QListWidget::item{padding:7px 10px;}"
            "QListWidget::item:selected{background:#4f46e5;color:white;}"
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 6)
        layout.setSpacing(0)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Buscar comando…  (Enter ejecuta, Esc cierra)")
        self.search.textChanged.connect(self._filter)
        self.search.returnPressed.connect(self._run_current)
        self.search.installEventFilter(self)
        layout.addWidget(self.search)
        self.listing = QListWidget()
        self.listing.itemActivated.connect(lambda _item: self._run_current())
        layout.addWidget(self.listing)
        self._filter("")

    def _filter(self, text):
        self.listing.clear()
        needle = text.strip().lower()
        for title, fn in self._commands():
            if needle in title.lower():
                item = QListWidgetItem(title)
                item.setData(Qt.ItemDataRole.UserRole, fn)
                self.listing.addItem(item)
        if self.listing.count():
            self.listing.setCurrentRow(0)
        self.listing.setFixedHeight(max(1, min(self.listing.count(), 6)) * 34 + 4)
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
            self.move(
                geo.center().x() - self.width() // 2,
                geo.top() + geo.height() // 4,
            )
        self.search.clear()
        self.search.setFocus()


class QgisMCPPlugin:
    """Main plugin class for QGIS MCP"""

    REPO_URL = "https://github.com/LeoDev2p/mcp_qgis"

    SETTINGS_PREFIX = "qgis_mcp"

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

    def _logo_icon(self):
        """Logo de AtlasGeo con insignia roja (servidor detenido)."""
        return _state_icon(_STATE_OFF)

    def _state(self) -> str:
        if not self.server or not self.server.running:
            return _STATE_OFF
        return _STATE_LIVE if self.server.clients else _STATE_IDLE

    def _refresh_status(self):
        """Actualiza icono, tooltip y la barra de estado inferior de QGIS."""
        state = self._state()
        n = len(self.server.clients) if self.server else 0
        port = self.server.port if self.server else self.port_spin.value()
        if state == _STATE_OFF:
            text = f"MCP detenido  ·  puerto {port}"
            tip = f"MCP detenido — {_SHORTCUT} o clic para iniciar"
        else:
            text = f"MCP :{port}  ·  {n} cliente{'s' if n != 1 else ''}"
            tip = f"MCP {_STATE_LABELS[state].lower()} en :{port} — {n} cliente(s)"
        if self.action:
            self.action.setIcon(_state_icon(state))
            self.action.setToolTip(tip)
        if self.status_label:
            color = _STATE_COLORS[state]
            self.status_label.setText(f'<span style="color:{color}">●</span> {text}')
            self.status_label.setToolTip(tip)

    def _palette_commands(self):
        running = self._state() != _STATE_OFF
        cmds = [
            (
                "Detener servidor MCP" if running else "Iniciar servidor MCP",
                self._palette_toggle,
            ),
            (f"Cambiar puerto (actual {self.port_spin.value()})", self._palette_port),
            (
                (
                    "Desactivar auto-inicio"
                    if self.autostart_cb.isChecked()
                    else "Activar auto-inicio"
                ),
                lambda: self.autostart_cb.setChecked(not self.autostart_cb.isChecked()),
            ),
            ("Ayuda / instalar servidor MCP", self._show_help),
        ]
        return cmds

    def _palette_toggle(self):
        self.action.setChecked(not self.action.isChecked())
        self.toggle_server(self.action.isChecked())

    def _palette_port(self):
        if self.server:
            self.iface.messageBar().pushWarning(
                "QGIS MCP", "Detén el servidor para cambiar el puerto."
            )
            return
        port, ok = QInputDialog.getInt(
            self.iface.mainWindow(),
            "Puerto MCP",
            "Puerto:",
            self.port_spin.value(),
            1024,
            65535,
        )
        if ok:
            self.port_spin.setValue(port)
            self._refresh_status()

    def _open_palette(self):
        if self._palette is None:
            self._palette = _CommandPalette(
                self.iface.mainWindow(), self._palette_commands
            )
        self._palette._filter("")
        self._palette.show()
        self._palette.raise_()

    def initGui(self):
        toolbar = self.iface.pluginToolBar()

        # Main action (used for menu entry + click handler)
        self.action = QAction(
            self._logo_icon(), "Run MCP Server", self.iface.mainWindow()
        )
        self.action.setCheckable(True)
        self.action.setToolTip(f"Start MCP server on port {_PORT}")
        self.action.triggered.connect(self.toggle_server)

        # Port config in dropdown menu
        self.port_spin = QSpinBox()
        self.port_spin.setRange(1024, 65535)
        self.port_spin.setValue(_PORT)
        self.port_spin.setPrefix("Port: ")
        self.port_spin.valueChanged.connect(self._save_port)

        port_widget = QWidget()
        port_layout = QHBoxLayout()
        port_layout.setContentsMargins(6, 4, 6, 4)
        port_layout.addWidget(self.port_spin)
        port_widget.setLayout(port_layout)

        port_wa = QWidgetAction(self.iface.mainWindow())
        port_wa.setDefaultWidget(port_widget)

        self.autostart_cb = QCheckBox("Auto-start on startup")
        settings = QgsSettings()
        self.autostart_cb.setChecked(
            settings.value(f"{self.SETTINGS_PREFIX}/autostart", False, type=bool)
        )
        self.autostart_cb.toggled.connect(self._save_autostart)

        autostart_widget = QWidget()
        autostart_layout = QHBoxLayout()
        autostart_layout.setContentsMargins(6, 4, 6, 4)
        autostart_layout.addWidget(self.autostart_cb)
        autostart_widget.setLayout(autostart_layout)

        autostart_wa = QWidgetAction(self.iface.mainWindow())
        autostart_wa.setDefaultWidget(autostart_widget)

        menu = QMenu()
        menu.addAction(port_wa)
        menu.addAction(autostart_wa)

        # Tool button with dropdown (like Plugin Reloader)
        self.tool_button = QToolButton()
        self.tool_button.setDefaultAction(self.action)
        self.tool_button.setMenu(menu)
        self.tool_button.setPopupMode(TOOLBUTTON_MENU_POPUP)
        self.tool_button.setToolButtonStyle(TOOLBUTTON_ICON_ONLY)
        self._toolbar_action = toolbar.addWidget(self.tool_button)

        self.help_action = QAction("Help / Install MCP Server", self.iface.mainWindow())
        self.help_action.triggered.connect(self._show_help)

        self.iface.addPluginToMenu(_MENU_NAME, self.action)
        self.iface.addPluginToMenu(_MENU_NAME, self.help_action)

        saved_port = settings.value(f"{self.SETTINGS_PREFIX}/port", _PORT, type=int)
        self.port_spin.setValue(saved_port)

        # Estado permanente en la barra inferior de QGIS (puerto + clientes)
        self.status_label = QLabel()
        self.status_label.setTextFormat(Qt.TextFormat.RichText)
        self.status_label.setContentsMargins(8, 0, 8, 0)
        self.iface.mainWindow().statusBar().addPermanentWidget(self.status_label)
        self._status_timer = QTimer()
        self._status_timer.setInterval(1000)
        self._status_timer.timeout.connect(self._refresh_status)
        self._status_timer.start()

        self._shortcut = QShortcut(QKeySequence(_SHORTCUT), self.iface.mainWindow())
        self._shortcut.activated.connect(self._open_palette)
        self.port_spin.valueChanged.connect(lambda _v: self._refresh_status())
        self._refresh_status()

        self._register_provider()

        if self.autostart_cb.isChecked():
            self.action.setChecked(True)
            self.toggle_server(True)

    def _register_provider(self):
        """Grupo AtlasGeo en la Caja de herramientas. Si falla, el servidor MCP sigue funcionando."""
        try:
            module = _provider_module()
            self.provider = module.register(_tools_path(), _atlasgeo_icon())
        except Exception as exc:  # noqa: BLE001 - la Caja de herramientas es un extra del plugin
            QgsMessageLog.logMessage(f"No se pudo registrar el grupo AtlasGeo-AI: {exc!s}", QgisMCPServer.LOG_TAG,
                                     MSG_WARNING)
            return
        for name, error in self.provider.errors.items():
            QgsMessageLog.logMessage(f"Tool AtlasGeo omitida ({name}): {error}", QgisMCPServer.LOG_TAG, MSG_WARNING)

    def _save_autostart(self, checked):
        """Persist auto-start preference."""
        QgsSettings().setValue(f"{self.SETTINGS_PREFIX}/autostart", checked)

    def _save_port(self, port):
        """Persist port preference."""
        QgsSettings().setValue(f"{self.SETTINGS_PREFIX}/port", port)

    def _green_logo_icon(self):
        """Logo de AtlasGeo con insignia verde (servidor activo)."""
        return _state_icon(_STATE_LIVE)

    def _show_help(self):
        """Show help dialog with MCP server installation instructions."""
        dlg = QDialog(self.iface.mainWindow())
        dlg.setWindowTitle("QGIS MCP — Setup Guide")
        dlg.setMinimumWidth(520)

        layout = QVBoxLayout()
        label = QLabel(
            "<p>This plugin is only one half of the setup. You also need an "
            "<b>MCP server</b> so that Claude/Antigravity/Gemini (or another LLM) can talk to QGIS.</p>"
            "<p>Full instructions are on the "
            f'<a href="{self.REPO_URL}#installation">GitHub repository</a>.</p>'
            "<p>By LeoDev2p</p>"
        )
        label.setWordWrap(True)
        label.setOpenExternalLinks(True)
        layout.addWidget(label)

        btn_layout = QHBoxLayout()
        github_btn = QToolButton()
        github_btn.setText("Open GitHub")
        github_btn.clicked.connect(
            lambda: QDesktopServices.openUrl(QUrl(self.REPO_URL))
        )
        btn_layout.addWidget(github_btn)
        btn_layout.addStretch()
        ok_btn = QToolButton()
        ok_btn.setText("OK")
        ok_btn.setMinimumWidth(80)
        ok_btn.clicked.connect(dlg.accept)
        btn_layout.addWidget(ok_btn)
        layout.addLayout(btn_layout)

        dlg.setLayout(layout)
        dlg.exec()

    def toggle_server(self, checked):
        if checked:
            port = self.port_spin.value()
            self.server = QgisMCPServer(port=port, iface=self.iface)
            if self.server.start():
                self.action.setIcon(self._green_logo_icon())
                self.action.setText(f"MCP :{port}")
                self.action.setToolTip(f"MCP server running on :{port} — click to stop")
                self.port_spin.setEnabled(False)
            else:
                self.server = None
                self.action.setChecked(False)
            self._refresh_status()
        else:
            if self.server:
                self.server.stop()
                self.server = None
            self.action.setIcon(self._logo_icon())
            self.action.setText("Run MCP Server")
            self.action.setToolTip("Start MCP Server")
            self.port_spin.setEnabled(True)
            self._refresh_status()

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
                _provider_module().unregister(self.provider)
            self.provider = None
        if self.action:
            self.action.triggered.disconnect(self.toggle_server)
            self.iface.removePluginMenu(_MENU_NAME, self.action)
            self.action = None
        if self.help_action:
            self.help_action.triggered.disconnect(self._show_help)
            self.iface.removePluginMenu(_MENU_NAME, self.help_action)
            self.help_action = None
        if self._toolbar_action:
            self.iface.pluginToolBar().removeAction(self._toolbar_action)
            self._toolbar_action = None
        if hasattr(self, "port_spin"):
            self.port_spin.valueChanged.disconnect(self._save_port)
        if hasattr(self, "autostart_cb"):
            self.autostart_cb.toggled.disconnect(self._save_autostart)
