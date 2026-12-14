#!/usr/bin/env python3
"""
QGIS MCP Client - Simple client to connect to the QGIS MCP server.

Uses length-prefixed framing: each message is preceded by a 4-byte
big-endian unsigned int indicating the JSON payload size in bytes.

Una conexion = una peticion a la vez (Lock). Si una peticion expira o falla a
mitad, la conexion se CIERRA: leer luego en el mismo socket entregaria la
respuesta tardia como si fuera la del comando siguiente.
"""

import asyncio
import json
import logging
import socket

from atlasgeo_ai.builtin_mcps.qgis.mcp_qgis.config import (
    HEADER_STRUCT,
    auth_enabled,
    read_token,
    HOST,
    PORT,
    TIMEOUT_DEFAULT,
)

logger = logging.getLogger(__name__)

AUTH_TIMEOUT = 5.0  # segundos para el handshake de autenticacion
MAX_RESPONSE_BYTES = 64 * 1024 * 1024  # tope de una respuesta: un prefijo de longitud absurdo no agota la memoria


class QgisMCPClient:
    def __init__(self, host=HOST, port=PORT):
        self.host = host
        self.port = port
        self.reader = None
        self.writer = None
        self._lock = asyncio.Lock()

    async def connect(self):
        async with self._lock:
            try:
                self.reader, self.writer = await asyncio.open_connection(
                    self.host, self.port
                )
                # Disable Nagle's algorithm for low latency (TCP_NODELAY)
                sock = self.writer.get_extra_info("socket")
                if sock is not None:
                    sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                if not await self._handshake():
                    await self._drop()
                    return False
                return True
            except Exception as exc:  # noqa: BLE001 - cualquier fallo de conexion se informa como 'no conectado'
                logger.warning("No se pudo conectar a QGIS en %s:%s: %s", self.host, self.port, exc)
                return False

    async def _handshake(self) -> bool:
        """Primer mensaje de la conexion: {"auth": token}. El plugin cierra si no coincide."""
        if not auth_enabled():
            return True
        token = read_token()
        if not token:
            logger.warning(
                "Sin token de QGIS (QGIS_MCP_TOKEN o ~/.atlasgeo/gateway/qgis_mcp_token): "
                "activa el plugin en QGIS al menos una vez, o usa QGIS_MCP_AUTH=0 solo para depurar"
            )
            return False
        try:
            data = json.dumps({"auth": token}).encode("utf-8")
            async with asyncio.timeout(AUTH_TIMEOUT):
                self.writer.write(HEADER_STRUCT.pack(len(data)) + data)
                await self.writer.drain()
                length = HEADER_STRUCT.unpack(await self.reader.readexactly(4))[0]
                if length > MAX_RESPONSE_BYTES:
                    raise ValueError(f"respuesta de handshake de {length} bytes")
                reply = json.loads((await self.reader.readexactly(length)).decode("utf-8"))
        except Exception as exc:  # noqa: BLE001 - cierre del plugin, timeout o respuesta rara
            logger.warning("Handshake con QGIS fallido (%s: %s); token invalido o plugin sin autenticacion", type(exc).__name__, exc)
            return False
        if not isinstance(reply, dict) or reply.get("status") != "success":
            logger.warning("QGIS rechazo el token: %s", reply)
            return False
        return True

    async def _drop(self):
        """Cierra el socket sin lanzar: la conexion queda inutilizable y el llamador reconecta."""
        writer, self.writer, self.reader = self.writer, None, None
        if writer:
            try:
                writer.close()
                await writer.wait_closed()
            except Exception:  # noqa: BLE001
                logger.debug("_drop: fallo no critico ignorado", exc_info=True)

    async def disconnect(self):
        await self._drop()

    async def send_command(
        self, command_type: str, params: dict | None = None, timeout=None
    ):
        """Envia un comando y devuelve la respuesta. Lanza excepcion si expira o la conexion falla."""
        timeout = TIMEOUT_DEFAULT if timeout is None else timeout
        async with self._lock:
            if not self.writer or not self.reader:
                raise ConnectionError("Not connected to server")

            command = {"type": command_type, "params": params or {}}
            data = json.dumps(command).encode("utf-8")
            header = HEADER_STRUCT.pack(len(data))

            try:
                async with asyncio.timeout(timeout):
                    self.writer.write(header + data)
                    await self.writer.drain()
                    resp_header = await self.reader.readexactly(4)
                    resp_len = HEADER_STRUCT.unpack(resp_header)[0]
                    if resp_len > MAX_RESPONSE_BYTES:
                        raise ValueError(f"respuesta de {resp_len} bytes supera el maximo ({MAX_RESPONSE_BYTES})")
                    resp_data = await self.reader.readexactly(resp_len)
                return json.loads(resp_data.decode("utf-8"))

            except TimeoutError:
                # La respuesta tardia llegaria al siguiente comando: se invalida el socket.
                logger.warning("%s: sin respuesta de QGIS tras %ss; se cierra la conexion", command_type, timeout)
                await self._drop()
                raise TimeoutError(
                    f"QGIS no respondio a '{command_type}' en {timeout:g}s (se cerro la conexion). "
                    "Si la operacion es larga, sube QGIS_MCP_TIMEOUT / QGIS_MCP_TIMEOUT_LONG."
                ) from None
            except asyncio.IncompleteReadError:
                await self._drop()
                raise ConnectionError("Connection closed by server") from None
            except (OSError, ConnectionError):
                await self._drop()
                raise  # el llamador decide si reintenta
            except Exception as exc:
                logger.warning("Error enviando '%s': %s", command_type, exc)
                await self._drop()
                raise RuntimeError(f"Respuesta invalida de QGIS: {exc}") from exc
