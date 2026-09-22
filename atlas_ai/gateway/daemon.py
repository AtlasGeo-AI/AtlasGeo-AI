# ==============================================================================
# SCRIPT_ID: gateway_daemon
# DESCRIPTION: Rol daemon/relay del gateway (Fase "N ventanas, un backend").
#   El daemon arranca los backends UNA vez y sirve N sesiones MCP concurrentes
#   por TCP local; cada ventana de un cliente LLM (Claude Desktop, ...) corre
#   como un relay stdio<->socket liviano que no toca backends. Ver
#   atlas_ai/gateway/transport.py para el framing JSON-RPC compartido y
#   atlas_ai/main.py para el árbol de decisión (sondeo -> relay / bind -> daemon).
# INPUTS: {"port": "int (ATLAS_GATEWAY_DAEMON_PORT, default 8791)"}
# OUTPUTS: {"lock file": "~/.atlasai/gateway/daemon.json (pid, puerto, hora)"}
# DEPENDENCIES: [anyio, mcp]
# ==============================================================================

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import subprocess
import sys
import time
from typing import Any

import anyio
from mcp.server.stdio import stdio_server

from atlas_ai.gateway.transport import (
    STREAM_LIMIT,
    open_daemon_connection,
    probe_daemon,
    send_control_command,
    stream_pair_from_asyncio,
)
from atlas_ai.paths import gateway_lock_path

__all__ = [
    "daemon_port",
    "idle_timeout_s",
    "no_daemon_mode",
    "write_lock_file",
    "read_lock_file",
    "remove_lock_file",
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
ENV_PORT = "ATLAS_GATEWAY_DAEMON_PORT"
ENV_IDLE_TIMEOUT = "ATLAS_GATEWAY_IDLE_TIMEOUT_S"
ENV_NO_DAEMON = "ATLAS_GATEWAY_NO_DAEMON"
ENV_ROLE = "ATLAS_GATEWAY_ROLE"
DEFAULT_IDLE_TIMEOUT_S = 1800.0
DAEMON_SPAWN_TIMEOUT_S = 30.0
_WATCHDOG_POLL_S = 5.0  # module-level para que los tests lo puedan acelerar


def daemon_port() -> int:
    raw = os.getenv(ENV_PORT, "").strip()
    return int(raw) if raw else DEFAULT_PORT


def idle_timeout_s() -> float:
    raw = os.getenv(ENV_IDLE_TIMEOUT, "").strip()
    return float(raw) if raw else DEFAULT_IDLE_TIMEOUT_S


def no_daemon_mode() -> bool:
    return os.getenv(ENV_NO_DAEMON, "").strip().lower() in ("1", "true", "yes")


# --------------------------------------------------------------- Lock file


def write_lock_file(pid: int, port: int) -> None:
    path = gateway_lock_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"pid": pid, "port": port, "started": time.time()}), encoding="utf-8"
    )


def read_lock_file() -> dict[str, Any] | None:
    try:
        return json.loads(gateway_lock_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def remove_lock_file() -> None:
    with contextlib.suppress(OSError):
        gateway_lock_path().unlink()


# --------------------------------------------------------------- Daemon


class _DaemonState:
    """Cuenta clientes conectados y da al watchdog/al comando 'stop' un modo
    de pedir el apagado ordenado del accept loop (ver run_daemon)."""

    def __init__(self) -> None:
        self.clients = 0
        self.idle_since: float | None = time.monotonic()
        self.serve_task: asyncio.Task | None = None
        self.started_at = time.time()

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
    o al recibir un comando de control ``stop``.

    Si el bind falla (alguien más ya es el daemon) lanza DaemonPortTaken SIN
    haber tocado ningún backend todavía -- no hay nada que limpiar."""
    from atlas_ai.gateway.server import GatewayFastMCP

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

    write_lock_file(pid=os.getpid(), port=port)
    gw.logger.info(
        f"[gateway] daemon compartido escuchando en 127.0.0.1:{port}; arrancando backends..."
    )

    state.serve_task = asyncio.create_task(server.serve_forever())
    watchdog = asyncio.create_task(_idle_watchdog(state, gw))
    try:
        await gw.start_backends()
        gw.logger.info(
            f"[gateway] daemon compartido listo (idle_timeout={idle_timeout_s():.0f}s)"
        )
        await state.serve_task
    except asyncio.CancelledError:
        pass
    finally:
        watchdog.cancel()
        with contextlib.suppress(BaseException):
            await watchdog
        server.close()
        with contextlib.suppress(Exception):
            await server.wait_closed()
        await gw.shutdown()
        remove_lock_file()
        gw.logger.info("[gateway] daemon compartido apagado")


async def _idle_watchdog(state: _DaemonState, gw: Any) -> None:
    timeout = idle_timeout_s()
    while True:
        await asyncio.sleep(_WATCHDOG_POLL_S)
        if state.clients == 0 and state.idle_since is not None:
            if time.monotonic() - state.idle_since >= timeout:
                gw.logger.info(
                    f"[gateway] {timeout:.0f}s sin clientes conectados; apagando daemon"
                )
                state.request_shutdown()
                return


async def _handle_connection(
    reader: asyncio.StreamReader,
    writer: asyncio.StreamWriter,
    mcp: Any,
    state: _DaemonState,
    gw: Any,
) -> None:
    try:
        raw = await reader.readline()
        if not raw:
            return
        line = raw.decode("utf-8", errors="replace")
        obj: Any = None
        with contextlib.suppress(ValueError):
            obj = json.loads(line)

        if isinstance(obj, dict) and "cmd" in obj and "jsonrpc" not in obj:
            await _handle_control(obj, writer, state, gw)
            return

        state.client_connected()
        try:
            async with stream_pair_from_asyncio(reader, writer, seed_line=line) as (
                read_stream,
                write_stream,
            ):
                await mcp._mcp_server.run(
                    read_stream, write_stream, mcp._mcp_server.create_initialization_options()
                )
        finally:
            state.client_disconnected()
    except (ConnectionError, asyncio.IncompleteReadError):
        pass
    finally:
        with contextlib.suppress(Exception):
            writer.close()


async def _handle_control(
    obj: dict[str, Any], writer: asyncio.StreamWriter, state: _DaemonState, gw: Any
) -> None:
    cmd = obj.get("cmd")
    if cmd == "status":
        response = {
            "ok": True,
            "pid": os.getpid(),
            "clients": state.clients,
            "uptime_s": time.time() - state.started_at,
            **gw.router.health(),
        }
    elif cmd == "stop":
        response = {"ok": True, "stopping": True}
    else:
        response = {"ok": False, "error": f"comando desconocido: {cmd!r}"}
    writer.write((json.dumps(response) + "\n").encode("utf-8"))
    await writer.drain()
    if cmd == "stop":
        state.request_shutdown()


# --------------------------------------------------------------- Relay


async def run_relay(port: int) -> None:
    """Ventana individual de un cliente LLM: reenvía mensajes MCP entre su
    propio stdio (el cliente, p. ej. Claude Desktop) y el daemon compartido.
    No arranca ni toca ningún backend."""
    reader, writer = await open_daemon_connection(port)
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
    """Lanza `python -m atlas_ai.main` como daemon desacoplado (sobrevive al
    cierre de la ventana que lo disparó)."""
    env = {**os.environ, ENV_ROLE: "daemon", ENV_PORT: str(port)}
    kwargs: dict[str, Any] = dict(
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        env=env,
        close_fds=True,
    )
    if os.name == "nt":
        DETACHED_PROCESS = 0x00000008
        CREATE_NEW_PROCESS_GROUP = 0x00000200
        CREATE_BREAKAWAY_FROM_JOB = 0x01000000
        CREATE_NO_WINDOW = 0x08000000
        base_flags = DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW
        try:
            subprocess.Popen(
                [sys.executable, "-m", "atlas_ai.main"],
                creationflags=base_flags | CREATE_BREAKAWAY_FROM_JOB,
                **kwargs,
            )
        except OSError:
            # El job actual no permite breakaway (p. ej. algunos launchers de
            # cliente LLM); reintenta sin esa flag -- sigue desacoplado de la
            # consola, aunque puede heredar el job del proceso padre.
            subprocess.Popen(
                [sys.executable, "-m", "atlas_ai.main"], creationflags=base_flags, **kwargs
            )
    else:
        subprocess.Popen(
            [sys.executable, "-m", "atlas_ai.main"], start_new_session=True, **kwargs
        )


async def wait_for_daemon(port: int, timeout: float = DAEMON_SPAWN_TIMEOUT_S) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if await probe_daemon(port):
            return True
        await asyncio.sleep(0.5)
    return False
