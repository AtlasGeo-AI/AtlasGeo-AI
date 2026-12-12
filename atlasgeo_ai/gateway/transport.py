# ==============================================================================
# SCRIPT_ID: gateway_transport
# DESCRIPTION: Framing JSON-RPC (newline-delimited) sobre streams asyncio
#   genéricos (sockets TCP), con la misma forma que mcp.server.stdio.stdio_server
#   (produce un par de memory-object-streams de anyio). Se usa tanto del lado
#   daemon (una instancia por conexión de cliente aceptada) como del lado relay
#   (la única conexión hacia el daemon) -- es la generalización del framing que
#   ya existe en BackendClient._stdout_reader/_stdin_writer, aplicado ahora a
#   un socket en vez de al stdout/stdin de un subproceso.
# INPUTS: {"reader": "asyncio.StreamReader", "writer": "asyncio.StreamWriter"}
# OUTPUTS: {"(read_stream, write_stream)": "par de anyio memory object streams"}
# DEPENDENCIES: [anyio, mcp]
# ==============================================================================

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import hmac
import json
import secrets
from contextlib import asynccontextmanager
from typing import Any

import anyio
from mcp.shared.message import SessionMessage
from mcp.types import JSONRPCMessage

_ENCODING = "utf-8"

# Ver atlasgeo_ai/gateway/process.py: el default de asyncio (2**16 = 64 KiB) revienta
# con mensajes JSON-RPC grandes (catálogos de tools, listados extensos) y deja la
# conexión "Connection closed" para siempre. Mismo límite en todos los saltos TCP.
STREAM_LIMIT = 16 * 1024 * 1024  # 16 MiB

# Primera linea (handshake) del daemon: sin ella la conexion se cierra.
HANDSHAKE_TIMEOUT_S = 10.0


@asynccontextmanager
async def stream_pair_from_asyncio(
    reader: asyncio.StreamReader, writer: asyncio.StreamWriter, *, seed_line: str | None = None
):
    """Adapta un socket TCP (asyncio.StreamReader/Writer) al mismo contrato que
    mcp.server.stdio.stdio_server(): produce ``(read_stream, write_stream)`` de
    anyio listos para pasar a ``Server.run(...)`` o a un ``ClientSession``.

    ``seed_line``: una línea ya leída de ``reader`` (p. ej. porque el llamador
    tuvo que espiarla para distinguir un mensaje MCP de un comando de control)
    que se procesa primero, antes de seguir leyendo del socket.
    """
    read_stream_writer, read_stream = anyio.create_memory_object_stream(0)
    write_stream, write_stream_reader = anyio.create_memory_object_stream(0)

    def _parse_line(raw_line: str) -> JSONRPCMessage | Exception | None:
        stripped = raw_line.strip()
        if not stripped:
            return None
        try:
            return JSONRPCMessage.model_validate_json(stripped)
        except Exception as exc:  # noqa: BLE001
            return exc

    async def sock_reader() -> None:
        try:
            async with read_stream_writer:
                if seed_line is not None:
                    parsed = _parse_line(seed_line)
                    if parsed is not None:
                        await read_stream_writer.send(
                            parsed if isinstance(parsed, Exception) else SessionMessage(parsed)
                        )
                while True:
                    raw = await reader.readline()
                    if not raw:
                        break
                    parsed = _parse_line(raw.decode(_ENCODING, errors="replace"))
                    if parsed is None:
                        continue
                    await read_stream_writer.send(
                        parsed if isinstance(parsed, Exception) else SessionMessage(parsed)
                    )
        except (anyio.ClosedResourceError, asyncio.CancelledError):
            await anyio.lowlevel.checkpoint()
        except (OSError, ValueError, asyncio.IncompleteReadError):
            # Corte abrupto del par (ConnectionResetError en Windows) o linea mas
            # larga que STREAM_LIMIT: se trata como EOF de ESTA conexion; si no,
            # escapaba como ExceptionGroup y tumbaba el relay con un traceback.
            await anyio.lowlevel.checkpoint()

    async def sock_writer() -> None:
        try:
            async with write_stream_reader:
                async for session_message in write_stream_reader:
                    payload = session_message.message.model_dump_json(by_alias=True, exclude_none=True)
                    writer.write((payload + "\n").encode(_ENCODING, errors="replace"))
                    await writer.drain()
        except (anyio.ClosedResourceError, asyncio.CancelledError, ConnectionError):
            await anyio.lowlevel.checkpoint()

    async with anyio.create_task_group() as tg:
        tg.start_soon(sock_reader)
        tg.start_soon(sock_writer)
        try:
            yield read_stream, write_stream
        finally:
            tg.cancel_scope.cancel()
            with contextlib.suppress(Exception):
                writer.close()


async def open_daemon_connection(
    port: int, host: str = "127.0.0.1"
) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
    """Abre una conexión TCP al daemon con el límite de stream ya elevado."""
    return await asyncio.open_connection(host, port, limit=STREAM_LIMIT)


async def _roundtrip(
    reader: asyncio.StreamReader, writer: asyncio.StreamWriter, command: dict[str, Any], timeout: float
) -> dict[str, Any] | None:
    """Manda una linea JSON y lee UNA linea de respuesta (dict) o None."""
    writer.write((json.dumps(command) + "\n").encode(_ENCODING))
    await writer.drain()
    raw = await asyncio.wait_for(reader.readline(), timeout=timeout)
    if not raw:
        return None
    obj = json.loads(raw.decode(_ENCODING, errors="replace"))
    return obj if isinstance(obj, dict) else None


CHALLENGE_CMD = "challenge"
MAX_NONCE_CHARS = 128


def daemon_proof(token: str, nonce: str) -> str:
    """Prueba de que quien escucha en el puerto conoce el token: HMAC(token, nonce) sin revelar el token."""
    return hmac.new((token or "").encode(_ENCODING), f"atlasgeo-daemon:{nonce}".encode(_ENCODING),
                    hashlib.sha256).hexdigest()


LEGACY_DAEMON = {"ok": False, "auth": True, "legacy": True,
                 "error": "daemon de una version anterior (sin desafio-respuesta)"}


async def _verify_daemon(reader: asyncio.StreamReader, writer: asyncio.StreamWriter, token: str,
                         timeout: float) -> dict[str, Any] | None:
    """Desafio-respuesta ANTES de mandar el token: si otro proceso ocupo el puerto del daemon, no recibe el token
    (no podria hacerse pasar por el gateway ni leer el trafico MCP). None = es el daemon; si no, por que no se sigue
    (`LEGACY_DAEMON` si responde como un daemon de AtlasGeo anterior a este protocolo)."""
    if not token:
        return {"ok": False, "auth": False, "error": "sin token"}
    nonce = secrets.token_hex(16)
    resp = await _roundtrip(reader, writer, {"cmd": CHALLENGE_CMD, "nonce": nonce}, timeout)
    proof = str((resp or {}).get("proof") or "")
    if proof and hmac.compare_digest(proof, daemon_proof(token, nonce)):
        return None
    if resp and resp.get("auth") is True and "proof" not in resp:
        return dict(LEGACY_DAEMON)
    return {"ok": False, "auth": False, "error": "quien escucha en el puerto no demostro ser el daemon"}


async def handshake(
    reader: asyncio.StreamReader,
    writer: asyncio.StreamWriter,
    token: str,
    *,
    workspace: str = "",
    timeout: float = HANDSHAKE_TIMEOUT_S,
) -> dict[str, Any] | None:
    """Handshake de una sesion MCP: primera linea ``{"cmd":"hello","token":...,
    "workspace":...}``. Devuelve la respuesta del daemon (``ok``/``auth``) o None
    si no contesta. Tras un ``ok`` la conexion queda lista para JSON-RPC."""
    try:
        if await _verify_daemon(reader, writer, token, timeout) is not None:
            return None
        return await _roundtrip(
            reader, writer, {"cmd": "hello", "token": token or "", "workspace": workspace or ""}, timeout
        )
    except (OSError, asyncio.TimeoutError, ValueError):
        return None


async def probe_status(
    port: int, token: str = "", host: str = "127.0.0.1", timeout: float = 3.0
) -> dict[str, Any] | None:
    """Handshake real (``{"cmd":"status"}`` con token) contra host:port.

    Devuelve la respuesta del daemon, o None si no hay nadie escuchando o lo que
    escucha no habla el protocolo de AtlasGeo. Un daemon nuevo siempre marca
    ``"auth": true``; un daemon viejo (sin token) responde ``ok`` sin ``auth``."""
    return await send_control_command(
        port, {"cmd": "status"}, host=host, timeout=timeout, token=token
    )


async def probe_daemon(
    port: int, token: str = "", host: str = "127.0.0.1", timeout: float = 3.0
) -> bool:
    """True solo si hay un daemon de AtlasGeo que ACEPTA este token (handshake
    completo; no basta con que el puerto conecte)."""
    info = await probe_status(port, token, host=host, timeout=timeout)
    return bool(info and info.get("ok") and info.get("auth"))


async def send_control_command(
    port: int,
    command: dict[str, Any],
    host: str = "127.0.0.1",
    timeout: float = 5.0,
    token: str = "",
) -> dict[str, Any] | None:
    """Manda una peticion de control de una sola linea (``{"cmd": ...}``, con el
    token de la instalacion) y devuelve la respuesta JSON, o None si el daemon no
    responde/no existe."""
    try:
        # Mismo limite de linea que las sesiones: una respuesta grande (p. ej. el catalogo con todos los esquemas)
        # supera los 64 KiB por defecto de asyncio y se perderia como "sin daemon".
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(host, port, limit=STREAM_LIMIT), timeout=timeout
        )
    except (OSError, asyncio.TimeoutError):
        return None
    try:
        refused = await _verify_daemon(reader, writer, token, timeout)
        if refused is not None:
            return refused if refused.get("legacy") else None
        return await _roundtrip(reader, writer, {**command, "token": token or ""}, timeout)
    except (OSError, asyncio.TimeoutError, ValueError):
        return None
    finally:
        writer.close()
        with contextlib.suppress(Exception):
            await writer.wait_closed()
