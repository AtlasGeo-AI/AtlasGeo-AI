"""Conexion TCP persistente con el plugin de QGIS (y, con QGIS cerrado, el modo sin ventana de ``headless``).

Un unico ``QgisMCPClient`` se reutiliza entre llamadas (sin handshake por llamada); se valida cada
``_CONNECTION_TTL`` segundos y se recrea ante un fallo. Los comandos que cambian estado no se reenvian tras un
corte de conexion (pudieron ejecutarse ya); los idempotentes si. ``send`` es el unico punto de salida hacia QGIS.
"""

import asyncio
import contextlib
import logging
import time
from typing import Any

from atlasgeo_ai.builtin_mcps.qgis.mcp_qgis import headless
from atlasgeo_ai.builtin_mcps.qgis.mcp_qgis.client import QgisMCPClient
from atlasgeo_ai.builtin_mcps.qgis.mcp_qgis.config import HOST, TIMEOUT_DEFAULT, TIMEOUT_LONG, resolve_port

logger = logging.getLogger(__name__)


class QgisNotRunning(ConnectionError):
    """No se pudo conectar con el plugin: QGIS esta cerrado (nada se llego a enviar)."""


_qgis_connection: QgisMCPClient | None = None
_connection_validated_at: float = 0.0
_CONNECTION_TTL: float = 5.0 


_conn_lock: tuple[Any, asyncio.Lock] | None = None


def _get_conn_lock() -> asyncio.Lock:
    """Lock del cache de conexion, ligado al event loop actual (el servidor corre en uno solo)."""
    global _conn_lock
    loop = asyncio.get_running_loop()
    if _conn_lock is None or _conn_lock[0] is not loop:
        _conn_lock = (loop, asyncio.Lock())
    return _conn_lock[1]


async def get_qgis_connection() -> QgisMCPClient:
    """Get or create a persistent async QGIS connection (un solo cliente aunque haya llamadas concurrentes)."""
    global _qgis_connection, _connection_validated_at

    async with _get_conn_lock():
        if _qgis_connection is not None:
            now = time.monotonic()
            if now - _connection_validated_at < _CONNECTION_TTL:
                return _qgis_connection

            # Check if writer is closing or socket is bad
            try:
                if not _qgis_connection.writer or _qgis_connection.writer.is_closing():
                    raise ConnectionError("Writer is closed")
                # Get peer name of underlying socket to validate
                sock = _qgis_connection.writer.get_extra_info("socket")
                if sock:
                    sock.getpeername()

                _connection_validated_at = now
                return _qgis_connection
            except Exception:  # noqa: BLE001 - cualquier fallo del socket viejo obliga a reconectar
                logger.warning("Existing connection is no longer valid, reconnecting")
                with contextlib.suppress(Exception):
                    await _qgis_connection.disconnect()
                _qgis_connection = None
                _connection_validated_at = 0.0

        # Conexion con qgis primera vez
        port = resolve_port()          # QGIS_MCP_PORT > paths.qgis_port_path() (lo escribe el plugin) > 9876
        if not 1 <= port <= 65535:
            raise ValueError(f"QGIS_MCP_PORT must be an integer 1-65535, got: {port}")

        client = QgisMCPClient(host=HOST, port=port)
        if not await client.connect():
            raise QgisNotRunning(
                "Could not connect to QGIS. Make sure the QGIS plugin is running."
            )
        _qgis_connection = client
        _connection_validated_at = time.monotonic()
        logger.info("Created new persistent connection to QGIS at %s:%s", HOST, port)
        return client


async def invalidate_connection(client: QgisMCPClient | None = None) -> None:
    """Force-close the cached connection so the next call reconnects.

    Con `client`, solo invalida si sigue siendo la conexion en cache (otra llamada ya pudo reconectar)."""
    global _qgis_connection, _connection_validated_at
    if _qgis_connection is not None and (client is None or client is _qgis_connection):
        with contextlib.suppress(Exception):
            await _qgis_connection.disconnect()
        _qgis_connection = None
        _connection_validated_at = 0.0


_CONNECTION_ERRORS = (
    OSError,
    ConnectionError,
    asyncio.IncompleteReadError,
)
# Con QGIS cerrado cada llamada espera poco: 2 intentos y ya.
_MAX_RETRIES = 2
_RETRY_DELAYS = (0.5,)
_FIRST_CONNECT_RETRIES = 2
_FIRST_CONNECT_DELAYS = (1.0,)
_first_successful_connection = False

# Solo estos comandos se pueden reenviar tras un fallo de conexion DESPUES de enviarse (no duplican efectos).
_IDEMPOTENT = {"ping", "search_geoprocessing_tools"}
_LONG_COMMANDS = {"run_processing", headless.CODE_COMMAND, "save_project"}
_TRACEBACK_CHARS = 1500


def _is_idempotent(command_type: str) -> bool:
    return command_type in _IDEMPOTENT or command_type.startswith(("get_", "list_"))


def _timeout_for(command_type: str) -> float:
    return TIMEOUT_LONG if command_type in _LONG_COMMANDS else TIMEOUT_DEFAULT


async def send(command_type: str, params: dict | None = None) -> dict:
    """Envia un comando a QGIS y devuelve su resultado.

    Los comandos de procesamiento (``headless.COMMANDS``) corren en QGIS sin ventana cuando QGIS esta cerrado
    (modo ``auto``) o siempre (``QGIS_MCP_MODE=headless``). Si el comando ya se habia enviado a una QGIS abierta y
    se corto la conexion no se repite sin ventana: pudo ejecutarse ya.
    """
    if headless.handles(command_type) and (headless.mode() == "headless" or not await plugin_listening()):
        return await headless.run(command_type, params, _timeout_for(command_type))
    try:
        return await _send_live(command_type, params)
    except QgisNotRunning:
        if not headless.handles(command_type):
            raise
        logger.info("%s: QGIS no esta abierto, se procesa sin la ventana", command_type)
        return await headless.run(command_type, params, _timeout_for(command_type))


# Espera maxima para saber si el plugin escucha. En Windows conectar a un puerto cerrado tarda ~2 s por intento (lo
# reintenta el sistema); con QGIS abierto la conexion local responde en milisegundos.
_PROBE_TIMEOUT_S = 0.5


async def plugin_listening() -> bool:
    """True si hay una conexion abierta o el plugin acepta conexiones (sin handshake: solo se prueba el puerto)."""
    if _qgis_connection is not None:
        return True
    try:
        _, writer = await asyncio.wait_for(asyncio.open_connection(HOST, resolve_port()), _PROBE_TIMEOUT_S)
    except (OSError, asyncio.TimeoutError, ValueError):
        return False
    writer.close()
    with contextlib.suppress(Exception):
        await writer.wait_closed()
    return True


async def _send_live(command_type: str, params: dict | None = None) -> dict:
    """Send a command asynchronously and return the unwrapped result.

    * Reintenta con espera creciente si NO se pudo conectar (nada se ejecuto) o si el comando es idempotente.
    * Un comando que cambia estado (codigo, run_processing, save_project, delete_file...) no se reenvia
      tras un corte de conexion: pudo ejecutarse ya.
    * Un timeout cierra la conexion y propaga la excepcion (no se reintenta: duplicaria el trabajo).
    * Un `result` con clave `error` (error de negocio del plugin) se lanza como RuntimeError.
    """
    global _first_successful_connection
    last_exc: Exception | None = None

    if _first_successful_connection:
        max_retries = _MAX_RETRIES
        delays = _RETRY_DELAYS
    else:
        max_retries = _FIRST_CONNECT_RETRIES
        delays = _FIRST_CONNECT_DELAYS
    idempotent = _is_idempotent(command_type)

    result = None
    for attempt in range(max_retries):
        qgis = None
        sent = False
        try:
            qgis = await get_qgis_connection()
            sent = True
            result = await qgis.send_command(
                command_type, params, timeout=_timeout_for(command_type)
            )
            _first_successful_connection = True
            break
        except TimeoutError as exc:
            await invalidate_connection(qgis)
            logger.warning("%s: %s", command_type, exc)
            raise
        except _CONNECTION_ERRORS as exc:
            last_exc = exc
            await invalidate_connection(qgis)
            if sent and not idempotent:
                logger.warning("%s: conexion perdida tras enviarlo; no se reenvia (%s)", command_type, exc)
                raise
            if attempt < max_retries - 1:
                delay = delays[min(attempt, len(delays) - 1)]
                logger.warning(
                    "Connection error %s, retrying in %ss (attempt %s/%s)", exc, delay, attempt + 1, max_retries
                )
                await asyncio.sleep(delay)
            else:
                logger.warning("Connection failed after %s attempts: %s", max_retries, exc)
                raise
    else:
        raise last_exc  # type: ignore

    if not result or result.get("status") == "error":
        raise RuntimeError(
            result.get("message", "Command failed") if result else "No response"
        )
    inner = result.get("result", {})
    if isinstance(inner, dict) and inner.get("error"):
        msg = str(inner["error"])
        if inner.get("traceback"):
            msg += "\n" + str(inner["traceback"])[-_TRACEBACK_CHARS:]
        raise RuntimeError(msg)
    return inner


def is_connected() -> bool:
    """True si hay una conexion TCP en cache con QGIS."""
    return _qgis_connection is not None
