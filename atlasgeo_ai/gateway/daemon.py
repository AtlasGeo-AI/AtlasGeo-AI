# ==============================================================================
# SCRIPT_ID: gateway_daemon
# DESCRIPTION: Rol daemon/relay del gateway (Fase "N ventanas, un backend").
#   El daemon arranca los backends UNA vez y sirve N sesiones MCP concurrentes
#   por TCP local; cada ventana de un cliente LLM (Claude Desktop, ...) corre
#   como un relay stdio<->socket liviano que no toca backends. Ver
#   atlasgeo_ai/gateway/transport.py para el framing JSON-RPC compartido y
#   atlasgeo_ai/main.py para el árbol de decisión (sondeo -> relay / bind -> daemon).
#   Seguridad: cada instalación tiene un TOKEN (secrets.token_urlsafe) que el
#   daemon genera al arrancar y guarda en daemon.json con permisos restringidos.
#   La PRIMERA línea de toda conexión debe ser un handshake JSON con ese token
#   (hello/status/stop); sin token válido el daemon cierra. El relay manda
#   además su ATLASGEO_WORKSPACE para tener foco POR SESIÓN (gateway/session.py).
# INPUTS: {"port": "int (ATLASGEO_GATEWAY_DAEMON_PORT, default 8791)"}
# OUTPUTS: {"lock file": "~/.atlasgeo/gateway/daemon.json (pid, puerto, hora, token)"}
# DEPENDENCIES: [anyio, mcp]
# ==============================================================================

from __future__ import annotations

import asyncio
import atexit
import contextlib
import hmac
import json
import logging
import math
import os
import secrets
import subprocess
import sys
import time
import uuid
from pathlib import Path
from typing import Any

import anyio
from mcp.server.stdio import stdio_server

from atlasgeo_ai.core import tempfiles
from atlasgeo_ai.gateway import session as _session
from atlasgeo_ai.gateway import transport as _transport
from atlasgeo_ai.gateway.transport import (
    HANDSHAKE_TIMEOUT_S,
    STREAM_LIMIT,
    handshake,
    open_daemon_connection,
    stream_pair_from_asyncio,
)
from atlasgeo_ai.paths import gateway_lock_path, publish_layout

logger = logging.getLogger(__name__)

__all__ = [
    "daemon_port",
    "idle_timeout_s",
    "no_daemon_mode",
    "write_lock_file",
    "read_lock_file",
    "remove_lock_file",
    "daemon_token",
    "ensure_daemon",
    "DaemonPortTaken",
    "run_daemon",
    "run_relay",
    "spawn_detached_daemon",
    "wait_for_daemon",
    "probe_daemon",
    "send_control_command",
    "ENV_ROLE",
    "ENV_PORT",
]

DEFAULT_PORT = 8791
ENV_PORT = "ATLASGEO_GATEWAY_DAEMON_PORT"
ENV_IDLE_TIMEOUT = "ATLASGEO_GATEWAY_IDLE_TIMEOUT_S"
ENV_NO_DAEMON = "ATLASGEO_GATEWAY_NO_DAEMON"
ENV_ROLE = "ATLASGEO_GATEWAY_ROLE"
DEFAULT_IDLE_TIMEOUT_S = 1800.0
DAEMON_SPAWN_TIMEOUT_S = 30.0
_WATCHDOG_POLL_S = 5.0  # module-level para que los tests lo puedan acelerar
_HANDSHAKE_TIMEOUT_S = HANDSHAKE_TIMEOUT_S  # idem: 1a línea de cada conexión


def daemon_port() -> int:
    """Puerto del daemon; un valor mal escrito en el env cae al default."""
    raw = os.getenv(ENV_PORT, "").strip()
    try:
        port = int(raw) if raw else DEFAULT_PORT
    except ValueError:
        return DEFAULT_PORT
    return port if 0 < port < 65536 else DEFAULT_PORT


def idle_timeout_s() -> float:
    raw = os.getenv(ENV_IDLE_TIMEOUT, "").strip()
    try:
        value = float(raw) if raw else DEFAULT_IDLE_TIMEOUT_S
    except ValueError:
        return DEFAULT_IDLE_TIMEOUT_S
    return value if math.isfinite(value) and value > 0 else DEFAULT_IDLE_TIMEOUT_S


def no_daemon_mode() -> bool:
    return os.getenv(ENV_NO_DAEMON, "").strip().lower() in ("1", "true", "yes")


# --------------------------------------------------------------- Lock file


def _pid_alive(pid: Any) -> bool:
    """True si el proceso `pid` existe. En Windows NO usa os.kill(pid, 0)
    (allí termina el proceso): consulta el handle con ctypes."""
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return False
    if os.name == "nt":
        import ctypes

        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return ctypes.GetLastError() == 5  # acceso denegado => existe
        try:
            code = ctypes.c_ulong()
            if kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return code.value == 259  # STILL_ACTIVE
            return True
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def _restrict_permissions(path: Path) -> None:
    """Deja el archivo accesible solo al usuario actual (best-effort)."""
    try:
        if os.name == "nt":
            user = os.environ.get("USERNAME", "").strip()
            if not user:
                logger.warning("Sin USERNAME: %s conserva los permisos heredados de su carpeta.", path)
                return
            proc = subprocess.run(
                ["icacls", str(path), "/inheritance:r", "/grant:r", f"{user}:F"],
                capture_output=True,
                timeout=10,
                creationflags=0x08000000,  # CREATE_NO_WINDOW
            )
            if proc.returncode != 0:
                logger.warning("icacls no pudo restringir %s (codigo %s): conserva los permisos heredados.",
                               path, proc.returncode)
        else:
            os.chmod(path, 0o600)
    except (OSError, subprocess.SubprocessError) as exc:
        logger.warning("No se pudieron restringir los permisos de %s: %s", path, exc)


def write_lock_file(pid: int, port: int, token: str = "") -> None:
    """Escritura atómica (tmp + replace) de daemon.json con permisos restringidos."""
    from atlasgeo_ai.tools.config_store import atomic_write_text

    path = gateway_lock_path()
    payload = {"pid": pid, "port": port, "started": time.time(), "token": token}
    atomic_write_text(path, json.dumps(payload))
    _restrict_permissions(path)


def read_lock_file(*, validate_pid: bool = True) -> dict[str, Any] | None:
    """Contenido de daemon.json, o None si no existe, está corrupto o su pid ya
    no está vivo (lock obsoleto de un daemon que murió sin limpiar)."""
    try:
        data = json.loads(gateway_lock_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    if validate_pid and not _pid_alive(data.get("pid")):
        return None
    return data


def remove_lock_file(owner_pid: int | None = None) -> None:
    """Borra daemon.json. Con `owner_pid` solo si el lock sigue siendo de ese pid."""
    if owner_pid is not None:
        lock = read_lock_file(validate_pid=False)
        if lock is not None and lock.get("pid") != owner_pid:
            return
    with contextlib.suppress(OSError):
        gateway_lock_path().unlink()


def daemon_token() -> str:
    """Token de la instalación según daemon.json ('' si no hay daemon vivo)."""
    lock = read_lock_file()
    token = lock.get("token") if lock else ""
    return token if isinstance(token, str) else ""


async def probe_daemon(port: int, token: str | None = None) -> bool:
    """Handshake real contra el daemon (lee el token del lock si no se da)."""
    return await _transport.probe_daemon(port, daemon_token() if token is None else token)


async def send_control_command(
    port: int, command: dict[str, Any], token: str | None = None, timeout: float = 5.0
) -> dict[str, Any] | None:
    """Comando de control autenticado (status/stop); None si no hay daemon."""
    return await _transport.send_control_command(
        port, command, timeout=timeout, token=daemon_token() if token is None else token
    )


# --------------------------------------------------------------- Daemon


class _DaemonState:
    """Cuenta clientes conectados y da al watchdog/al comando 'stop' un modo
    de pedir el apagado ordenado del accept loop (ver run_daemon). Guarda el
    token de autenticación de la instalación."""

    def __init__(self) -> None:
        self.clients = 0
        self.idle_since: float | None = time.monotonic()
        self.serve_task: asyncio.Task | None = None
        self.started_at = time.time()
        self.token = secrets.token_urlsafe(32)
        self.sessions: set[asyncio.StreamWriter] = set()

    def close_sessions(self) -> None:
        """Corta las sesiones MCP abiertas. Al apagarse hay que hacerlo: `server.wait_closed()` espera a que se cierren
        y, si no, el daemon viejo seguiria vivo (con su codigo y sus backends) atendiendo a las ventanas ya conectadas
        aunque otro daemon tenga el puerto (`gateway restart`)."""
        for writer in list(self.sessions):
            with contextlib.suppress(Exception):
                writer.close()

    def check_token(self, candidate: Any) -> bool:
        if not isinstance(candidate, str) or not candidate:
            return False
        return hmac.compare_digest(candidate.encode("utf-8"), self.token.encode("utf-8"))

    def client_connected(self) -> None:
        self.clients += 1
        self.idle_since = None

    def client_disconnected(self) -> None:
        self.clients = max(0, self.clients - 1)
        if self.clients == 0:
            self.idle_since = time.monotonic()

    def request_shutdown(self) -> None:
        if self.serve_task is not None and not self.serve_task.done():
            self.serve_task.cancel()


class DaemonPortTaken(OSError):
    """El bind del puerto compartido falló: otro proceso ya ganó la carrera y
    es el daemon. El llamador (main.py) debe caer a rol relay, no crashear."""


async def run_daemon(gw: Any, port: int) -> None:
    """Bindea el puerto PRIMERO (resuelve la carrera daemon-vs-daemon en
    milisegundos, no después de arrancar backends) y SOLO SI GANA arranca los
    backends (código existente de Gateway, sin cambios) y sirve conexiones TCP
    entrantes: cada una es una sesión MCP independiente contra el mismo Router
    compartido. Se apaga solo tras `idle_timeout_s()` sin clientes conectados,
    o al recibir un comando de control ``stop`` (con token).

    Si el bind falla (alguien más ya es el daemon) lanza DaemonPortTaken SIN
    haber tocado ningún backend todavía -- no hay nada que limpiar."""
    from atlasgeo_ai.gateway.server import GatewayFastMCP

    mcp = GatewayFastMCP(gw.router)
    state = _DaemonState()
    try:
        server = await asyncio.start_server(
            lambda r, w: _handle_connection(r, w, mcp, state, gw),
            "127.0.0.1",
            port,
            limit=STREAM_LIMIT,
        )
    except OSError as exc:
        raise DaemonPortTaken(f"puerto {port} ya está en uso: {exc}") from exc

    # Sin awaits entre el bind y la escritura del lock: ninguna conexión se
    # atiende antes de que el token esté en daemon.json.
    write_lock_file(pid=os.getpid(), port=port, token=state.token)
    atexit.register(remove_lock_file, os.getpid())
    publish_layout()                       # rutas al dia para los puentes (ArcGIS, ENVI, Metashape, QGIS)
    cleanup = asyncio.create_task(asyncio.to_thread(tempfiles.sweep_quietly))   # temporales viejos (no hace esperar)
    gw.logger.info(
        "[gateway] daemon compartido escuchando en 127.0.0.1:%s; arrancando backends...", port
    )

    await _publish_event(gw, "daemon_started", {})     # el Workflow descarta las sesiones de un daemon anterior
    state.serve_task = asyncio.create_task(server.serve_forever())
    watchdog = asyncio.create_task(_idle_watchdog(state, gw))
    try:
        await gw.start_backends()
        gw.logger.info(
            "[gateway] daemon compartido listo (idle_timeout=%.0fs)", idle_timeout_s()
        )
        await state.serve_task
    except asyncio.CancelledError:
        pass
    finally:
        watchdog.cancel()
        cleanup.cancel()
        with contextlib.suppress(BaseException):
            await watchdog
        server.close()
        state.close_sessions()
        with contextlib.suppress(Exception):
            await server.wait_closed()
        await gw.shutdown()
        remove_lock_file(os.getpid())
        gw.logger.info("[gateway] daemon compartido apagado")


def _work_in_progress(gw: Any) -> int:
    """Trabajo vivo dentro del daemon que no depende de una sesion LLM: recetas lanzadas desde la WebUI y jobs del
    orquestador. Apagar el daemon con trabajo vivo lo mataria a medias (y a sus procesos hijos, por el Job Object)."""
    from atlasgeo_ai.tools import recipe_runner

    orchestrator = getattr(gw, "orchestrator", None)
    jobs = orchestrator.active_count() if orchestrator is not None and hasattr(orchestrator, "active_count") else 0
    return recipe_runner.running_jobs() + jobs


async def _idle_watchdog(state: _DaemonState, gw: Any) -> None:
    timeout = idle_timeout_s()
    while True:
        await asyncio.sleep(_WATCHDOG_POLL_S)
        if state.clients == 0 and state.idle_since is not None:
            if _work_in_progress(gw):
                state.idle_since = time.monotonic()   # la inactividad se cuenta desde que termina el trabajo
                continue
            if time.monotonic() - state.idle_since >= timeout:
                gw.logger.info(
                    "[gateway] %.0fs sin clientes conectados; apagando daemon", timeout
                )
                state.request_shutdown()
                return


async def _reply(writer: asyncio.StreamWriter, response: dict[str, Any]) -> None:
    writer.write((json.dumps(response) + "\n").encode("utf-8"))
    await writer.drain()


def _stop_legacy_daemon() -> None:
    lock = read_lock_file()
    pid = int((lock or {}).get("pid") or 0)
    if pid <= 1 or pid == os.getpid():
        return
    logger.info("Deteniendo el daemon de la version anterior (pid %s)", pid)
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, timeout=15,
                           creationflags=0x08000000)
        else:
            os.kill(pid, 15)
    except (OSError, subprocess.SubprocessError):
        pass


_NO_LINE = object()


async def _read_handshake(reader: asyncio.StreamReader) -> Any:
    """Una linea JSON del cliente (dict, otro valor si no es JSON valido) o `_NO_LINE` si no llego a tiempo."""
    try:
        raw = await asyncio.wait_for(reader.readline(), timeout=_HANDSHAKE_TIMEOUT_S)
    except (asyncio.TimeoutError, ValueError):
        return _NO_LINE          # sin linea a tiempo, o mas larga que STREAM_LIMIT
    if not raw:
        return _NO_LINE
    try:
        return json.loads(raw.decode("utf-8", errors="replace"))
    except ValueError:
        return None


async def _handle_connection(
    reader: asyncio.StreamReader,
    writer: asyncio.StreamWriter,
    mcp: Any,
    state: _DaemonState,
    gw: Any,
) -> None:
    """La PRIMERA línea es el handshake ``{"cmd": ..., "token": ...}``; sin
    token válido (o sin línea en `_HANDSHAKE_TIMEOUT_S`) se cierra la conexión.
    ``hello`` abre una sesión MCP (con el workspace de esa ventana); ``status`` y
    ``stop`` son comandos de control de una sola respuesta."""
    try:
        obj = await _read_handshake(reader)
        if isinstance(obj, dict) and obj.get("cmd") == _transport.CHALLENGE_CMD:
            # El cliente comprueba que somos el daemon antes de mandar su token; luego llega el handshake real.
            nonce = str(obj.get("nonce") or "")[: _transport.MAX_NONCE_CHARS]
            await _reply(writer, {"ok": True, "proof": _transport.daemon_proof(state.token, nonce)})
            obj = await _read_handshake(reader)
        if obj is _NO_LINE:
            return

        if not isinstance(obj, dict) or "cmd" not in obj:
            await _reply(writer, {"ok": False, "auth": True, "error": "handshake requerido"})
            return
        if not state.check_token(obj.get("token")):
            await _reply(writer, {"ok": False, "auth": True, "error": "token invalido"})
            return

        cmd = obj.get("cmd")
        if cmd != "hello":
            await _handle_control(obj, writer, state, gw)
            return

        info = _session.SessionInfo(
            id=uuid.uuid4().hex[:12], workspace=str(obj.get("workspace") or "").strip()
        )
        await _reply(writer, {"ok": True, "auth": True, "session": info.id})
        state.client_connected()
        state.sessions.add(writer)
        try:
            with _session.bind(info):
                async with stream_pair_from_asyncio(reader, writer) as (
                    read_stream,
                    write_stream,
                ):
                    await mcp._mcp_server.run(
                        read_stream, write_stream, mcp._mcp_server.create_initialization_options()
                    )
        finally:
            state.sessions.discard(writer)
            state.client_disconnected()
            await _publish_event(gw, "client_left", {"session": info.id})
            check_first = getattr(getattr(gw, "router", None), "check_first", None)
            if check_first is not None:
                with contextlib.suppress(Exception):
                    check_first.forget(info.id)
    except (ConnectionError, asyncio.IncompleteReadError):
        pass
    finally:
        with contextlib.suppress(Exception):
            writer.close()


async def _publish_event(gw: Any, name: str, payload: dict[str, Any]) -> None:
    """Evento de telemetria para el Workflow; sin bus o con error no afecta al daemon."""
    bus = getattr(getattr(gw, "router", None), "event_bus", None)
    if bus is None:
        return
    with contextlib.suppress(Exception):
        await bus.publish(name, payload)


async def _handle_control(
    obj: dict[str, Any], writer: asyncio.StreamWriter, state: _DaemonState, gw: Any
) -> None:
    cmd = obj.get("cmd")
    if cmd == "status":
        response = {
            "ok": True,
            "auth": True,
            "pid": os.getpid(),
            "clients": state.clients,
            "uptime_s": time.time() - state.started_at,
            **gw.router.health(),
        }
    elif cmd == "tools":
        # Las tools tal como las ve el LLM (la WebUI es otro proceso: se las pide al daemon).
        from atlasgeo_ai.gateway import lazy_catalog

        response = {"ok": True, "auth": True, **lazy_catalog.tools_overview(gw.router)}
    elif cmd == "catalog":
        # Herramientas de procesamiento con su esquema completo: el editor visual de workflows de la WebUI.
        from atlasgeo_ai.gateway import workflow_catalog

        response = {"ok": True, "auth": True, **workflow_catalog.catalog(gw.router)}
    elif cmd == "describe":
        # Parametros de un algoritmo/tarea/herramienta (solo lectura) para el formulario del editor de workflows.
        from atlasgeo_ai.gateway import workflow_catalog

        res = await workflow_catalog.describe(gw.router, str(obj.get("tool") or ""), str(obj.get("id") or ""))
        response = {"ok": "error" not in res, "auth": True, **res}
    elif cmd == "algorithms":
        # Algoritmos de una herramienta (QGIS, ENVI, GeoLibre, arcpy) para la lista desplegable del editor.
        from atlasgeo_ai.gateway import workflow_catalog

        res = await workflow_catalog.algorithms(gw.router, str(obj.get("tool") or ""), str(obj.get("query") or ""))
        response = {"ok": "error" not in res, "auth": True, **res}
    elif cmd == "run_recipe":
        # El editor de workflows lanza una receta en un workspace (corre en el daemon, como si la lanzara el LLM).
        from atlasgeo_ai.gateway import workflow_catalog

        res = await workflow_catalog.run_recipe(gw.router, obj.get("args") or {})
        response = {"ok": "error" not in res, "auth": True, **res}
    elif cmd == "tool_import":
        # El usuario importa una tool a la caja AtlasGeo-AI (CLI o WebUI): mismo guardado que validate_script.
        from atlasgeo_ai.tools import tool_import

        res = await tool_import.run(gw.router, obj.get("args") or {})
        response = {"ok": "error" not in res, "auth": True, **res}
    elif cmd == "gis_open":
        # La WebUI o la CLI abren un archivo del workspace en QGIS o ArcGIS Pro (solo su tool de cargar capas).
        from atlasgeo_ai.gateway import gis_open

        res = await gis_open.open_layer(gw.router, str(obj.get("program") or ""), str(obj.get("path") or ""))
        response = {"ok": "error" not in res, "auth": True, **res}
    elif cmd == "reload":
        # Recarga en caliente (mismo efecto que la tool atlasgeo_reload): arranca MCPs nuevos, detiene los quitados y
        # reconecta los que cambiaron, sin cortar a los clientes conectados.
        try:
            response = {"ok": True, "auth": True, "reload": await gw.reload()}
        except Exception as exc:  # noqa: BLE001 - el daemon sigue vivo aunque la recarga falle
            response = {"ok": False, "auth": True, "error": f"reload fallo: {type(exc).__name__}: {exc}"}
    elif cmd == "stop":
        response = {"ok": True, "auth": True, "stopping": True}
    else:
        response = {"ok": False, "auth": True, "error": f"comando desconocido: {cmd!r}"}
    await _reply(writer, response)
    if cmd == "stop":
        state.request_shutdown()


# --------------------------------------------------------------- Relay


async def _open_session(port: int) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
    """Conecta al daemon y hace el handshake ``hello`` (token del lock + el
    ATLASGEO_WORKSPACE de ESTA ventana). Lanza ConnectionError si no se acepta."""
    reader, writer = await open_daemon_connection(port)
    resp = await handshake(
        reader,
        writer,
        daemon_token(),
        workspace=(os.environ.get("ATLASGEO_WORKSPACE") or "").strip(),
    )
    if not (resp and resp.get("ok") and resp.get("auth")):
        with contextlib.suppress(Exception):
            writer.close()
        raise ConnectionError(
            "el daemon no aceptó el handshake: "
            + (str(resp.get("error")) if resp and resp.get("error") else "sin respuesta")
        )
    return reader, writer


async def run_relay(port: int) -> None:
    """Ventana individual de un cliente LLM: reenvía mensajes MCP entre su
    propio stdio (el cliente, p. ej. Claude Desktop) y el daemon compartido.
    No arranca ni toca ningún backend. Si la conexión falla (carrera con el
    apagado por inactividad del daemon) reintenta UNA vez tras relanzarlo."""
    try:
        reader, writer = await _open_session(port)
    except (OSError, ConnectionError):
        await ensure_daemon(port)
        reader, writer = await _open_session(port)
    try:
        async with stdio_server() as (client_read, client_write):
            async with stream_pair_from_asyncio(reader, writer) as (daemon_read, daemon_write):
                await _pump_both_ways(client_read, daemon_write, daemon_read, client_write)
    finally:
        with contextlib.suppress(Exception):
            writer.close()


async def _pump_both_ways(a_in: Any, a_out: Any, b_in: Any, b_out: Any) -> None:
    """Reenvía mensajes en ambas direcciones hasta que cualquiera de los dos
    lados se cierre (ventana del cliente cerrada, o daemon caído/apagado)."""

    async def pump(src: Any, dst: Any, tg: anyio.abc.TaskGroup) -> None:
        try:
            async with src:
                async for message in src:
                    await dst.send(message)
        except (anyio.ClosedResourceError, anyio.BrokenResourceError):
            pass
        finally:
            tg.cancel_scope.cancel()

    async with anyio.create_task_group() as tg:
        tg.start_soon(pump, a_in, a_out, tg)
        tg.start_soon(pump, b_in, b_out, tg)


# --------------------------------------------------------------- Spawn desacoplado


def spawn_detached_daemon(port: int) -> None:
    """Lanza `python -m atlasgeo_ai.main` como daemon desacoplado (sobrevive al
    cierre de la ventana que lo disparó)."""
    env = {**os.environ, ENV_ROLE: "daemon", ENV_PORT: str(port)}
    # El foco de workspace es POR SESIÓN (handshake del relay): el daemon no
    # debe heredar el ATLASGEO_WORKSPACE de la ventana que lo disparó.
    env.pop("ATLASGEO_WORKSPACE", None)
    kwargs: dict[str, Any] = dict(
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        env=env,
        close_fds=True,
    )
    if os.name == "nt":
        CREATE_NEW_PROCESS_GROUP = 0x00000200
        CREATE_BREAKAWAY_FROM_JOB = 0x01000000
        CREATE_NO_WINDOW = 0x08000000
        # Solo CREATE_NO_WINDOW (consola oculta propia), NO DETACHED_PROCESS: sin consola, el python real que lanza el
        # trampolin del venv (y cada backend) pedia una consola nueva y Windows Terminal la mostraba como ventana.
        base_flags = CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW
        try:
            subprocess.Popen(
                [sys.executable, "-m", "atlasgeo_ai.main"],
                creationflags=base_flags | CREATE_BREAKAWAY_FROM_JOB,
                **kwargs,
            )
        except OSError:
            # El job actual no permite breakaway (p. ej. algunos launchers de
            # cliente LLM); reintenta sin esa flag -- sigue desacoplado de la
            # consola, aunque puede heredar el job del proceso padre.
            subprocess.Popen(
                [sys.executable, "-m", "atlasgeo_ai.main"], creationflags=base_flags, **kwargs
            )
    else:
        subprocess.Popen(
            [sys.executable, "-m", "atlasgeo_ai.main"], start_new_session=True, **kwargs
        )


async def wait_for_daemon(port: int, timeout: float = DAEMON_SPAWN_TIMEOUT_S) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if await probe_daemon(port):
            return True
        await asyncio.sleep(0.5)
    return False


async def _port_accepts(port: int) -> bool:
    try:
        _r, w = await asyncio.wait_for(asyncio.open_connection("127.0.0.1", port), timeout=1.0)
    except (OSError, asyncio.TimeoutError):
        return False
    w.close()
    with contextlib.suppress(Exception):
        await w.wait_closed()
    return True


async def ensure_daemon(port: int, *, allow_spawn: bool = True) -> None:
    """Garantiza un daemon autenticable en `port` (lo lanza si no existe).

    - Daemon nuevo que acepta el token: nada que hacer.
    - Daemon VIEJO (sin token: responde ``ok`` sin ``auth``): se le manda ``stop``
      (aún lo obedece), se espera a que libere el puerto y se lanza uno nuevo.
    - Daemon que rechaza el token (lock ausente/ajeno): tras reintentar unos
      segundos (el lock se escribe justo después del bind) se avisa claro.
    - Puerto ocupado por algo que no es AtlasGeo: error, sin lanzar nada.
    `allow_spawn=False` (rol daemon que perdió la carrera) solo espera."""
    deadline = time.monotonic() + 5.0
    while True:
        info = await _transport.probe_status(port, daemon_token())
        if info and info.get("ok") and info.get("auth"):
            return
        if info and info.get("legacy"):
            # Daemon de antes de actualizar: no sabe responder al desafio. Se termina por su PID del lock (es nuestro
            # propio registro) y se lanza uno nuevo.
            await asyncio.to_thread(_stop_legacy_daemon)
            for _ in range(40):
                if not await _port_accepts(port):
                    break
                await asyncio.sleep(0.25)
            info = None
        if info and info.get("ok") and not info.get("auth"):
            await _transport.send_control_command(port, {"cmd": "stop"})
            for _ in range(40):
                if not await _port_accepts(port):
                    break
                await asyncio.sleep(0.25)
            else:
                raise RuntimeError(
                    f"[gateway] hay un daemon antiguo (sin autenticación) en el puerto {port} "
                    "que no se apagó; ejecuta 'atlasgeo gateway stop' o termina su proceso"
                )
            info = None
        if info and info.get("auth"):
            if time.monotonic() < deadline:
                await asyncio.sleep(0.25)
                continue
            raise RuntimeError(
                f"[gateway] el daemon del puerto {port} rechaza el token de {gateway_lock_path()}; "
                "ejecuta 'atlasgeo gateway stop' (o termina su proceso) y vuelve a intentar"
            )
        break
    if await _port_accepts(port):
        raise RuntimeError(
            f"[gateway] el puerto {port} está ocupado por un proceso que no es el daemon de AtlasGeo; "
            f"libera el puerto o define {ENV_PORT}"
        )
    if allow_spawn:
        spawn_detached_daemon(port)
    if not await wait_for_daemon(port):
        raise RuntimeError(
            f"[gateway] no se pudo arrancar el daemon compartido en el puerto "
            f"{port} a tiempo; revisa ~/.atlasgeo/logs/gateway.log"
        )
