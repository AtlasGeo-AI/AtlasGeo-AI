"""Registro (logging) central de AtlasGeo: un archivo por servidor MCP en ``~/.atlasgeo/logs/<servidor>.log``.

El servidor de cada registro se deduce del archivo que lo emite (``atlasgeo_ai/builtin_mcps/<servidor>/...``) o del
campo ``server`` pasado en ``extra``. Por eso cualquier modulo solo necesita ``logging.getLogger(__name__)``: su
registro llega al archivo de su servidor en el proceso que sea (el del MCP, el gateway, la CLI o la WebUI) y un
servidor nuevo no configura nada. Los avisos (WARNING o mas) tambien salen por stderr.
"""

from __future__ import annotations

import logging
import os
import sys
import threading
from functools import lru_cache
from logging.handlers import RotatingFileHandler
from pathlib import Path

from atlasgeo_ai.paths import builtin_mcps_dir, logs_dir, repo_root

LOG_FORMAT = "%(asctime)s - %(name)s - %(levelname)s - %(message)s"
DATE_FORMAT = "%Y-%m-%d %H:%M:%S"
LOG_LEVEL = logging.INFO
MAX_BYTES = 2 * 1024 * 1024
BACKUP_COUNT = 3
SERVERS_LOGGER = "atlasgeo_ai.builtin_mcps"
ENV_LOGS_PATH = "LOGS_PATH"

# Marca de un registro ya escrito: el handler del paquete de servidores y el del logger raiz no lo duplican.
_ROUTED_ATTR = "_atlasgeo_routed"
_FORMATTER = logging.Formatter(fmt=LOG_FORMAT, datefmt=DATE_FORMAT)
_files: dict[str, logging.Handler | None] = {}
_files_lock = threading.Lock()


def log_dir() -> Path:
    """Carpeta de logs: ``LOGS_PATH`` (el gateway la pasa a cada backend) o ``~/.atlasgeo/logs``."""
    return Path(os.getenv(ENV_LOGS_PATH) or logs_dir())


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


def _file_handler(server: str) -> logging.Handler | None:
    """Handler de ``<server>.log`` compartido por todo el proceso (None si la carpeta de logs no se puede crear)."""
    with _files_lock:
        if server in _files:
            return _files[server]
        handler: logging.Handler | None = None
        folder = log_dir()
        try:
            folder.mkdir(parents=True, exist_ok=True)
            handler = RotatingFileHandler(
                folder / f"{server}.log", maxBytes=MAX_BYTES, backupCount=BACKUP_COUNT,
                encoding="utf-8", delay=True,
            )
            handler.setFormatter(_FORMATTER)
        except OSError as exc:  # perfil de solo lectura o disco lleno: se sigue solo con stderr
            sys.stderr.write(f"AtlasGeo: sin log en archivo para '{server}' ({folder}): {exc}\n")
        _files[server] = handler
        return handler


class ServerLogRouter(logging.Handler):
    """Escribe cada registro en el archivo de su servidor y los avisos tambien en stderr.

    ``default_server`` recibe lo que no pertenece a ningun servidor: el codigo propio del proceso y los avisos de
    librerias de terceros. Sin el, esos registros solo salen por stderr si son avisos."""

    def __init__(self, default_server: str | None = None) -> None:
        super().__init__(logging.DEBUG)
        self.default_server = default_server
        self.setFormatter(_FORMATTER)

    def emit(self, record: logging.LogRecord) -> None:
        if getattr(record, _ROUTED_ATTR, False):
            return
        setattr(record, _ROUTED_ATTR, True)
        server = self.server_for(record)
        handler = _file_handler(server) if server else None
        if handler is not None:
            handler.handle(record)
        if record.levelno >= logging.WARNING:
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


def _install(logger: logging.Logger, default_server: str | None) -> None:
    for handler in logger.handlers:
        if isinstance(handler, ServerLogRouter):
            handler.default_server = default_server
            return
    logger.addHandler(ServerLogRouter(default_server))


def install_server_logs() -> None:
    """Envia a su archivo el log de los modulos de ``atlasgeo_ai.builtin_mcps`` en cualquier proceso. Idempotente."""
    logger = logging.getLogger(SERVERS_LOGGER)
    logger.setLevel(LOG_LEVEL)
    _install(logger, None)


def setup_process_logging(default_server: str) -> None:
    """Configura el logger raiz de un proceso propio (servidor MCP o gateway). Idempotente.

    Ademas de lo que ``install_server_logs`` ya enruta, lleva a ``<default_server>.log`` el resto del codigo propio
    del proceso y los avisos de librerias de terceros."""
    install_server_logs()
    root = logging.getLogger()
    root.setLevel(LOG_LEVEL)
    _install(root, default_server)
