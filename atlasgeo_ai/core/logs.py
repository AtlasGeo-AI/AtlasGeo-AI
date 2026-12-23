"""Registro (logging) central de AtlasGeo: un archivo por servidor MCP en ``~/.atlasgeo/logs/<servidor>.log``.

El servidor de cada registro se deduce del archivo que lo emite (``atlasgeo_ai/builtin_mcps/<servidor>/...``) o del
campo ``server`` pasado en ``extra``. Por eso cualquier modulo solo necesita ``logging.getLogger(__name__)``: su
registro llega al archivo de su servidor en el proceso que sea (el del MCP, el gateway, la CLI o la WebUI) y un
servidor nuevo no configura nada. Por defecto, los avisos (WARNING o mas) tambien salen por stderr; un proceso puede
desactivarlo si presenta sus registros por otra consola, como la WebUI.
"""

from __future__ import annotations

import logging
import os
import re
import sys
import threading
from functools import lru_cache
from logging.handlers import RotatingFileHandler
from pathlib import Path

from typing import Any

from atlasgeo_ai.paths import builtin_mcps_dir, logs_dir, repo_root

LOG_FORMAT = "%(asctime)s - %(name)s - %(levelname)s - %(message)s"
DATE_FORMAT = "%Y-%m-%d %H:%M:%S"
LOG_LEVEL = logging.INFO
MAX_BYTES = 2 * 1024 * 1024
BACKUP_COUNT = 3
SERVERS_LOGGER = "atlasgeo_ai.builtin_mcps"

# Marca de un registro ya escrito: el handler del paquete de servidores y el del logger raiz no lo duplican.
_ROUTED_ATTR = "_atlasgeo_routed"
_FORMATTER = logging.Formatter(fmt=LOG_FORMAT, datefmt=DATE_FORMAT)
# system.log: la salida de los jobs de la WebUI, linea a linea y ya formateada ("[HH:MM:SS] [stream] texto").
SYSTEM_LOG = "system"
_RAW_FORMATTER = logging.Formatter("%(message)s")
_files: dict[str, logging.Handler | None] = {}
_files_lock = threading.Lock()


# ---- Ocultar secretos antes de escribir un log, el linaje o una auditoria ----------------------------------------
REDACTED = "***"
SECRET_KEY_HINTS = ("password", "passwd", "pwd", "token", "secret", "api_key", "apikey", "authorization", "credential")
_URI_CREDENTIALS = re.compile(r"(?i)\b([a-z][a-z0-9+.\-]*://[^:/@\s]+):[^@/\s]+@")
_KEY_VALUE_SECRET = re.compile(
    r"(?i)\b(password|passwd|pwd|token|access_token|secret|api_?key|apikey)(\s*[=:]\s*['\"]?)([^&\s;,'\"]+)"
)
_SUPABASE_TOKEN = re.compile(r"\bsbp_[A-Za-z0-9]{10,}")
_JWT = re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}")


def is_secret_key(key: object) -> bool:
    """La clave de un argumento parece un secreto (password, token, api_key...)."""
    name = str(key).lower()
    return any(hint in name for hint in SECRET_KEY_HINTS)


def redact_text(text: str) -> str:
    """Oculta credenciales dentro de un texto: ``scheme://user:clave@``, ``password=...``, tokens de Supabase y JWT."""
    text = _URI_CREDENTIALS.sub(rf"\1:{REDACTED}@", text)
    text = _KEY_VALUE_SECRET.sub(rf"\1\2{REDACTED}", text)
    text = _SUPABASE_TOKEN.sub(f"sbp_{REDACTED}", text)
    return _JWT.sub(REDACTED, text)


def redact(value: Any) -> Any:
    """Copia de ``value`` sin secretos: oculta los valores cuya clave parece secreta y las credenciales en los textos."""
    if isinstance(value, dict):
        return {k: REDACTED if is_secret_key(k) else redact(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return type(value)(redact(v) for v in value)
    if isinstance(value, str):
        return redact_text(value)
    return value


def log_dir() -> Path:
    """Carpeta de logs (``paths.logs_dir``: respeta ``LOGS_PATH``)."""
    return logs_dir()


@lru_cache(maxsize=1024)
def _origin(pathname: str) -> tuple[bool, str | None]:
    """(el archivo es codigo de AtlasGeo, carpeta del servidor MCP al que pertenece o None)."""
    path = os.path.normcase(os.path.abspath(pathname))
    servers_root = os.path.normcase(str(builtin_mcps_dir()))
    package_root = os.path.normcase(str(repo_root() / "atlasgeo_ai"))
    own = path.startswith(package_root + os.sep)
    if not path.startswith(servers_root + os.sep):
        return own, None
    parts = Path(os.path.relpath(path, servers_root)).parts
    return own, parts[0] if len(parts) > 1 else None


def _file_handler(server: str, formatter: logging.Formatter = _FORMATTER) -> logging.Handler | None:
    """Handler de ``<server>.log`` compartido por todo el proceso (None si la carpeta de logs no se puede crear). Se
    guarda por ruta: si cambia la carpeta de logs (otro perfil), se abre el archivo nuevo."""
    folder = log_dir()
    key = str(folder / f"{server}.log")
    with _files_lock:
        if key in _files:
            return _files[key]
        handler: logging.Handler | None = None
        try:
            folder.mkdir(parents=True, exist_ok=True)
            handler = RotatingFileHandler(
                folder / f"{server}.log", maxBytes=MAX_BYTES, backupCount=BACKUP_COUNT,
                encoding="utf-8", delay=True,
            )
            handler.setFormatter(formatter)
        except OSError as exc:  # perfil de solo lectura o disco lleno: se sigue solo con stderr
            sys.stderr.write(f"AtlasGeo: sin log en archivo para '{server}' ({folder}): {exc}\n")
        _files[key] = handler
        return handler


def write_system_line(line: str) -> None:
    """Agrega a system.log una linea ya formateada (salida de un job de la WebUI), con la misma rotacion que los logs
    de los servidores. Nunca lanza: el log no puede romper el job."""
    handler = _file_handler(SYSTEM_LOG, _RAW_FORMATTER)
    if handler is not None:
        handler.handle(logging.makeLogRecord({"msg": line.rstrip("\n"), "levelno": logging.INFO, "levelname": "INFO"}))


class ServerLogRouter(logging.Handler):
    """Escribe cada registro en el archivo de su servidor y, segun la politica, los avisos tambien en stderr.

    ``default_server`` recibe lo que no pertenece a ningun servidor: el codigo propio del proceso y los avisos de
    librerias de terceros. Sin el, esos registros solo salen por stderr si son avisos."""

    def __init__(self, default_server: str | None = None, stderr_level: int | None = logging.WARNING) -> None:
        super().__init__(logging.DEBUG)
        self.default_server = default_server
        self.stderr_level = stderr_level
        self.setFormatter(_FORMATTER)

    def emit(self, record: logging.LogRecord) -> None:
        if getattr(record, _ROUTED_ATTR, False):
            return
        setattr(record, _ROUTED_ATTR, True)
        server = self.server_for(record)
        handler = _file_handler(server) if server else None
        if handler is not None:
            handler.handle(record)
        if self.stderr_level is not None and record.levelno >= self.stderr_level:
            self._write_stderr(record)

    def server_for(self, record: logging.LogRecord) -> str | None:
        explicit = getattr(record, "server", None)
        if explicit:
            return str(explicit)
        own, server = _origin(record.pathname)
        if server:
            return server
        if self.default_server and (own or record.levelno >= logging.WARNING):
            return self.default_server
        return None

    def _write_stderr(self, record: logging.LogRecord) -> None:
        # sys.stderr se lee en cada registro: los tests y el gateway lo reemplazan en caliente.
        try:
            sys.stderr.write(self.format(record) + "\n")
            sys.stderr.flush()
        except (OSError, ValueError):
            pass


def _install(logger: logging.Logger, default_server: str | None,
             stderr_level: int | None = logging.WARNING) -> None:
    for handler in logger.handlers:
        if isinstance(handler, ServerLogRouter):
            handler.default_server = default_server
            handler.stderr_level = stderr_level
            return
    logger.addHandler(ServerLogRouter(default_server, stderr_level))


def install_server_logs(stderr_level: int | None = logging.WARNING) -> None:
    """Envia a su archivo el log de los modulos de ``atlasgeo_ai.builtin_mcps`` en cualquier proceso. Idempotente."""
    logger = logging.getLogger(SERVERS_LOGGER)
    logger.setLevel(LOG_LEVEL)
    _install(logger, None, stderr_level)


def setup_process_logging(default_server: str, stderr_level: int | None = logging.WARNING) -> None:
    """Configura el logger raiz de un proceso propio (servidor MCP o gateway). Idempotente.

    Ademas de lo que ``install_server_logs`` ya enruta, lleva a ``<default_server>.log`` el resto del codigo propio
    del proceso y los avisos de librerias de terceros."""
    install_server_logs(stderr_level)
    root = logging.getLogger()
    root.setLevel(LOG_LEVEL)
    _install(root, default_server, stderr_level)
