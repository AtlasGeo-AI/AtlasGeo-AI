"""Servidor TCP local (Qt nativo) que atiende al cliente MCP de AtlasGeo: conexiones, autenticacion y despacho."""

import contextlib
import hmac
import json
import struct
from typing import ClassVar

from qgis.core import QgsMessageLog
from qgis.PyQt.QtCore import QObject
from qgis.PyQt.QtNetwork import QHostAddress, QTcpServer

from . import atlas_paths
from .commands import (
    COMMANDS,
    CodeCommands,
    LayerCommands,
    ProcessingCommands,
    ProjectCommands,
    SystemCommands,
)
from .commands.processing import DEFERRED
from .ui import LOG_TAG, MSG_CRITICAL, MSG_INFO, MSG_WARNING

# Protocolo con el cliente MCP: JSON con prefijo de longitud (4 bytes, big-endian) sobre TCP local.
HOST = "localhost"
DEFAULT_PORT = 9876
HEADER = struct.Struct(">I")
MAX_MESSAGE_SIZE = 10 * 1024 * 1024     # 10 MB
MAX_UNAUTH_SIZE = 64 * 1024             # sin autenticar solo cabe el handshake {"auth": token}
MAX_CLIENTS = 10
_AUTHENTICATED = {"status": "success", "result": {"authenticated": True}}


class QgisMCPServer(QObject, ProcessingCommands, LayerCommands, ProjectCommands, CodeCommands, SystemCommands):
    """Transporte y despacho. Los comandos viven en los mixins de `commands/`."""

    LOG_TAG: ClassVar[str] = LOG_TAG
    MAX_CLIENTS: ClassVar[int] = MAX_CLIENTS

    def __init__(self, host=HOST, port=DEFAULT_PORT, iface=None):
        super().__init__()
        self.host = host
        self.port = port
        self.iface = iface
        self.running = False
        self.server = None
        self.clients = {}
        self.authed = set()
        self._jobs = {}             # socket -> [QgsProcessingFeedback] en curso (se cancelan al desconectar)
        self._active_runs = {}      # id(task) -> (task, context, feedback): evita que el GC los libere
        self.auth_required = atlas_paths.auth_enabled()
        self.token = atlas_paths.load_or_create_token() if self.auth_required else ""

    def _log(self, text: str, level=MSG_INFO) -> None:
        QgsMessageLog.logMessage(text, self.LOG_TAG, level)

    def _authenticate(self, client_sock, command) -> bool:
        """Primer mensaje de cada conexion: {"auth": token}. Falla -> cierre inmediato (con log)."""
        supplied = command.get("auth") if isinstance(command, dict) else None
        if isinstance(supplied, str) and hmac.compare_digest(supplied.encode("utf-8"), self.token.encode("utf-8")):
            self.authed.add(client_sock)
            self._send_response(client_sock, _AUTHENTICATED)
            return True
        self._log("Conexion rechazada: falta o es invalido el token de autenticacion (QGIS_MCP_AUTH=0 lo desactiva)",
                  MSG_WARNING)
        self._send_response(client_sock, {"status": "error", "message": "unauthorized"})
        client_sock.disconnectFromHost()
        return False

    def start(self):
        self.server = QTcpServer(self)
        self.server.newConnection.connect(self.on_new_connection)
        address = QHostAddress(self.host)
        if self.host.lower() == "localhost":
            address = QHostAddress(QHostAddress.SpecialAddress.LocalHost)
        if self.server.listen(address, self.port):
            self.running = True
            atlas_paths.write_port_file(self.port)
            self._log(f"QGIS MCP server (QtNative) started on {self.host}:{self.port}")
            if not self.auth_required:
                self._log("QGIS_MCP_AUTH=0: la autenticacion esta DESACTIVADA; cualquier proceso local puede "
                          "ejecutar codigo en QGIS. Usalo solo para depurar.", MSG_WARNING)
            return True
        self._log(f"Failed to start server: {self.server.errorString()}", MSG_WARNING)
        self.server = None
        return False

    def on_new_connection(self):
        while self.server.hasPendingConnections():
            client_sock = self.server.nextPendingConnection()
            if len(self.clients) >= self.MAX_CLIENTS:
                client_sock.disconnectFromHost()
                continue
            self.clients[client_sock] = b""
            client_sock.readyRead.connect(lambda sock=client_sock: self.on_ready_read(sock))
            client_sock.disconnected.connect(lambda sock=client_sock: self.on_disconnected(sock))
            self._log(f"Connected to client ({len(self.clients)} active)")

    def on_ready_read(self, client_sock):
        """Lee mensajes completos (prefijo de longitud) y los atiende en orden."""
        data_bytes = client_sock.readAll().data()
        if not data_bytes:
            return
        buf = self.clients.get(client_sock, b"") + data_bytes

        if self.auth_required and client_sock not in self.authed and len(buf) > MAX_UNAUTH_SIZE:
            self._log("Mensaje demasiado grande antes de autenticar", MSG_WARNING)
            self.clients[client_sock] = b""
            client_sock.disconnectFromHost()
            return
        if len(buf) > MAX_MESSAGE_SIZE:
            client_sock.disconnectFromHost()
            return

        header = HEADER.size
        while len(buf) >= header:
            msg_len = HEADER.unpack(buf[:header])[0]
            if msg_len > MAX_MESSAGE_SIZE:
                self._log("Message too large", MSG_WARNING)
                client_sock.disconnectFromHost()
                return
            if len(buf) < header + msg_len:
                break       # mensaje incompleto: llega en el siguiente readyRead
            msg_bytes, buf = buf[header:header + msg_len], buf[header + msg_len:]

            try:
                command = json.loads(msg_bytes.decode("utf-8"))
            except (json.JSONDecodeError, UnicodeDecodeError) as e:
                self._log(f"Malformed request: {e!s}", MSG_WARNING)
                self._send_response(client_sock, {"status": "error", "message": f"Invalid JSON: {e!s}"})
                continue

            if self.auth_required and client_sock not in self.authed:
                if not self._authenticate(client_sock, command):
                    self.clients[client_sock] = b""
                    return
                continue
            if isinstance(command, dict) and "auth" in command and "type" not in command:
                # Cliente con handshake y autenticacion desactivada: se acepta sin validar.
                self._send_response(client_sock, _AUTHENTICATED)
                continue

            response = self.execute_command(command, client_sock)
            if response is not None:        # None = el comando responde despues (run_processing en segundo plano)
                self._send_response(client_sock, response)

        self.clients[client_sock] = buf

    def execute_command(self, command, client_sock=None):
        """Atiende un comando. Devuelve None si la respuesta se enviara de forma diferida."""
        try:
            cmd_type = command.get("type")
            params = command.get("params", {})
            if cmd_type == "run_qgis_code" and not self.auth_required:
                self._log("Ejecucion de codigo rechazada: requiere autenticacion", MSG_WARNING)
                return {"status": "error", "message": "La ejecucion de codigo requiere autenticacion."}
            if cmd_type not in COMMANDS:
                self._log(f"Unknown command: {cmd_type}", MSG_WARNING)
                return {"status": "error", "message": f"Unknown command type: {cmd_type}"}
            try:
                self._log(f"Executing: {cmd_type}")
                if cmd_type == "run_processing" and client_sock is not None:
                    params = {**params, "_reply": lambda resp, sock=client_sock: self._reply_later(sock, resp),
                              "_client": client_sock}
                result = getattr(self, cmd_type)(**params)
                if result is DEFERRED:
                    return None
                return {"status": "success", "result": result}
            except Exception as e:  # noqa: BLE001 - un comando que falla se responde como error, el servidor sigue vivo
                self._log(f"Error in {cmd_type}: {e!s}", MSG_CRITICAL)
                return {"status": "error", "message": str(e)}
        except Exception as e:  # noqa: BLE001 - un comando que falla se responde como error, el servidor sigue vivo
            self._log(f"Error executing command: {e!s}", MSG_CRITICAL)
            return {"status": "error", "message": str(e)}

    def _reply_later(self, client_sock, response):
        """Envia una respuesta diferida si el cliente sigue conectado."""
        if client_sock in self.clients:
            self._send_response(client_sock, response)

    def _send_response(self, client_sock, response):
        try:
            resp_bytes = json.dumps(response, default=str).encode("utf-8")
        except Exception as e:  # noqa: BLE001 - un resultado raro no debe dejar al cliente esperando
            self._log(f"Respuesta no serializable: {e!s}", MSG_CRITICAL)
            resp_bytes = json.dumps({"status": "error", "message": f"Respuesta no serializable: {e!s}"}).encode("utf-8")
        client_sock.write(HEADER.pack(len(resp_bytes)) + resp_bytes)
        client_sock.flush()

    def on_disconnected(self, client_sock):
        self.authed.discard(client_sock)
        for feedback in self._jobs.pop(client_sock, []):
            feedback.cancel()
        self.clients.pop(client_sock, None)
        client_sock.deleteLater()
        self._log(f"Client disconnected ({len(self.clients)} active)")

    def stop(self):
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
        atlas_paths.remove_port_file()
        self._log("QGIS MCP server stopped")
