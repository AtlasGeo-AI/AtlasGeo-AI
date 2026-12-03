"""Base comun de los servidores MCP de AtlasGeo: cada llamada a una tool queda en el log de su servidor.

- Servidor FastMCP: ``mcp = AtlasGeoFastMCP("<servidor>", "<Titulo>")`` en lugar de ``FastMCP(...)``.
- Servidor de bajo nivel (``mcp.server.Server``): ``@traced_tools("<servidor>")`` bajo ``@server.call_tool()`` y
  ``setup_process_logging("<servidor>")`` al arrancar.

``<servidor>`` es el nombre de su carpeta en ``builtin_mcps/`` (y de su archivo ``<servidor>.log``). Se registra la
duracion y el resultado de cada llamada; si falla, el traceback completo y los argumentos (los secretos, ocultos).
"""

from __future__ import annotations

import asyncio
import functools
import logging
import time
from collections.abc import Awaitable, Callable
from typing import Any

from mcp.server.fastmcp import FastMCP
from pydantic import ValidationError

from atlasgeo_ai.core.logs import setup_process_logging
from atlasgeo_ai.gateway.tool_results import failure, payload_failure

ARG_CHARS = 200
SECRET_KEY_HINTS = ("password", "passwd", "pwd", "token", "secret", "api_key", "apikey", "authorization", "credential")

_log = logging.getLogger(__name__)

ToolHandler = Callable[[str, dict[str, Any]], Awaitable[Any]]


def describe_arguments(arguments: Any) -> str:
    """Argumentos de una llamada para el log: cada valor recortado y los que parecen secretos, ocultos."""
    if not isinstance(arguments, dict):
        return "{}"
    parts = []
    for key, value in arguments.items():
        secret = any(hint in str(key).lower() for hint in SECRET_KEY_HINTS)
        parts.append(f"{key}={'***' if secret else repr(value)[:ARG_CHARS]}")
    return ", ".join(parts)


def result_failure(result: Any) -> str | None:
    """Error que una tool devolvio sin lanzar excepcion (``{"error": ...}``, ``status`` error, ``isError``).

    Acepta lo que devuelve FastMCP (contenido o la tupla contenido + salida estructurada) y lo que devuelve un handler
    de bajo nivel (lista de contenidos o CallToolResult)."""
    content, structured = result if isinstance(result, tuple) else (result, None)
    if isinstance(content, dict):
        return payload_failure(content)
    if hasattr(content, "content"):
        return failure(content)
    return payload_failure(structured) or failure({"content": list(content or [])})


def _validation_summary(error: ValidationError) -> str:
    return "; ".join(f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in error.errors())


async def traced_call(server: str, tool: str, arguments: Any, call: Callable[[], Awaitable[Any]]) -> Any:
    """Ejecuta ``call`` y deja en ``<server>.log`` su duracion y su resultado. Nunca cambia la respuesta."""
    extra = {"server": server}
    started = time.monotonic()

    def elapsed_ms() -> float:
        return (time.monotonic() - started) * 1000

    try:
        result = await call()
    except asyncio.CancelledError:
        _log.info("%s cancelada tras %.0f ms", tool, elapsed_ms(), extra=extra)
        raise
    except Exception as exc:
        if isinstance(exc.__cause__, ValidationError):  # argumentos mal formados: el traceback no aporta nada
            _log.warning("%s rechazada, argumentos invalidos: %s | %s", tool, _validation_summary(exc.__cause__),
                         describe_arguments(arguments), extra=extra)
        else:
            _log.exception("%s fallo tras %.0f ms | %s", tool, elapsed_ms(), describe_arguments(arguments),
                           extra=extra)
        raise
    error = result_failure(result)
    if error:
        _log.warning("%s devolvio error tras %.0f ms: %s | %s", tool, elapsed_ms(), error,
                     describe_arguments(arguments), extra=extra)
    else:
        _log.info("%s ok (%.0f ms)", tool, elapsed_ms(), extra=extra)
    return result


def traced_tools(server: str) -> Callable[[ToolHandler], ToolHandler]:
    """Decorador del handler ``call_tool(name, arguments)`` de un servidor de bajo nivel."""

    def decorate(handler: ToolHandler) -> ToolHandler:
        @functools.wraps(handler)
        async def wrapper(name: str, arguments: dict[str, Any]) -> Any:
            return await traced_call(server, name, arguments, lambda: handler(name, arguments))

        return wrapper

    return decorate


class AtlasGeoFastMCP(FastMCP):
    """FastMCP cuyas tools quedan registradas en ``<server>.log`` sin decorar cada una."""

    def __init__(self, server: str, name: str | None = None, **settings: Any) -> None:
        self.server_id = server
        super().__init__(name or server, **settings)

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> Any:
        parent = super().call_tool
        return await traced_call(self.server_id, name, arguments, lambda: parent(name, arguments))

    def run(self, *args: Any, **kwargs: Any) -> None:
        # Solo el proceso que sirve el MCP configura su logger raiz (importar el modulo, p. ej. en tests, no).
        setup_process_logging(self.server_id)
        super().run(*args, **kwargs)
