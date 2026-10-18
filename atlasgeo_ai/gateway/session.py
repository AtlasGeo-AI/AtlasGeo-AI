# ==============================================================================
# SCRIPT_ID: gateway_session
# DESCRIPTION: Contexto de SESION del daemon compartido. Cada conexion de una
#   ventana de cliente LLM (relay) es una sesion con id y foco de workspace
#   propios (el relay manda su ATLASGEO_WORKSPACE en el handshake). El daemon fija
#   la sesion en un contextvar antes de correr el servidor MCP de esa conexion;
#   asyncio copia el contexto a cada tarea hija, asi que las tools que corren
#   dentro (check_first, workspace.focus_workspace) la ven sin pasar argumentos.
#   Fuera del daemon (CLI, WebUI, modo un-proceso) no hay sesion: current() es None.
# INPUTS: {"id": "str", "workspace": "str", "client": "str (nombre del cliente LLM)"}
# OUTPUTS: {"current()": "SessionInfo | None"}
# DEPENDENCIES: [contextvars]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import contextvars
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Iterator


@dataclass
class SessionInfo:
    id: str
    workspace: str = ""
    client: str = ""       # clientInfo.name del initialize MCP (p. ej. "claude-code"); se completa en la 1a peticion


_CURRENT: contextvars.ContextVar[SessionInfo | None] = contextvars.ContextVar(
    "atlasgeo_gateway_session", default=None
)


def current() -> SessionInfo | None:
    """Sesion del contexto actual (None fuera de una conexion del daemon)."""
    return _CURRENT.get()


@contextmanager
def bind(info: SessionInfo) -> Iterator[SessionInfo]:
    """Fija `info` como sesion actual mientras dura el bloque."""
    token = _CURRENT.set(info)
    try:
        yield info
    finally:
        _CURRENT.reset(token)
