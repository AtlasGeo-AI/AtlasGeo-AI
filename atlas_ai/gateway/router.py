# ==============================================================================
# SCRIPT_ID: gateway_router
# DESCRIPTION: Enrutador central del gateway. Construye la tabla de mapeo
#   tool_name -> server_name a partir de list_tools() de cada backend y
#   despacha cada llamada entrante del cliente al MCP que corresponde.
# INPUTS: {"clients": "list[BackendClient]"}
# OUTPUTS: {"routes": "dict[str, str]", "call_tool(name, args)"}
# DEPENDENCIES: [mcp]
# ==============================================================================

from __future__ import annotations

from typing import Any

from mcp.types import Tool

from atlas_ai.gateway.client import BackendClient, BackendDownError


LOCAL = "__local__"  # nombre de "servidor" para tools propias del gateway

# Nombres amigables de los cerebros/backends para el LLM.
_FRIENDLY = {
    "obsidian": "el cerebro de Obsidian",
    "qgis": "el motor geoespacial QGIS",
    "spatialite": "la base espacial SpatiaLite",
    "postgis": "la base PostGIS",
    "mcp_sqlite": "el servidor SQLite (mcp_sqlite)",
    "pix4d_mcp": "el servidor Pix4D",
    "graphify": "el grafo de conocimiento",
    "executor": "el ejecutor de scripts",
}


def _down_message(server: str, tool_name: str) -> dict[str, Any]:
    """Mensaje claro para el LLM cuando un backend está caído o desconectado."""
    friendly = _FRIENDLY.get(server, f"el backend '{server}'")
    return {
        "isError": True,
        "content": [
            {
                "type": "text",
                "text": (
                    f"{friendly.capitalize()} está caído o desconectado y no pudo "
                    f"responder a la herramienta '{tool_name}'. NO es un error de "
                    f"tu código ni del gateway: el backend no está disponible "
                    f"ahora mismo. Informa al usuario de que abra o reconecte la "
                    f"aplicación correspondiente (p. ej. Obsidian con el plugin "
                    f"'MCP Connector' activo) y vuelve a intentarlo cuando esté "
                    f"disponible."
                ),
            }
        ],
    }


class Router:
    """Tabla central: nombre de herramienta -> servidor que la expone.

    Además de los backends, el gateway puede registrar herramientas locales
    (propias del gateway, p. ej. validate_script) mediante ``register_local``.
    """

    def __init__(self, logger: Any) -> None:
        self.logger = logger
        # tool_name -> server_name (LOCAL para tools propias del gateway)
        self.routes: dict[str, str] = {}
        # server_name -> BackendClient
        self._clients: dict[str, BackendClient] = {}
        # tool_name -> schema de la herramienta (para list_tools agregado)
        self._schemas: dict[str, Tool] = {}
        # tool_name -> handler (solo tools locales del gateway)
        self._local_handlers: dict[str, Any] = {}

    # ------------------------------------------------------------- Registro

    def register(self, client: BackendClient) -> None:
        """Indexa las herramientas de un backend en la tabla de rutas."""
        self._clients[client.name] = client
        for tool in client.tools:
            if tool.name in self.routes:
                self.logger.warning(
                    f"[gateway] herramienta duplicada '{tool.name}': "
                    f"la expone '{self.routes[tool.name]}' y '{client.name}'. "
                    "Gana la última registrada."
                )
            self.routes[tool.name] = client.name
            self._schemas[tool.name] = tool
        self.logger.info(
            f"[gateway] router: {len(self.routes)} herramientas totales "
            f"({len(self._clients)} servidores)"
        )

    def unregister(self, server_name: str) -> None:
        """Quita todas las rutas pertenecientes a un servidor."""
        for tool_name in [t for t, s in self.routes.items() if s == server_name]:
            self.routes.pop(tool_name, None)
            self._schemas.pop(tool_name, None)
        self._clients.pop(server_name, None)

    def register_local(self, tool: Tool, handler) -> None:
        """Registra una herramienta propia del gateway (no de un backend)."""
        if tool.name in self.routes:
            self.logger.warning(
                f"[gateway] herramienta local '{tool.name}' sobreescribe la ruta existente"
            )
        self.routes[tool.name] = LOCAL
        self._schemas[tool.name] = tool
        self._local_handlers[tool.name] = handler
        self.logger.info(f"[gateway] herramienta local registrada: '{tool.name}'")

    # --------------------------------------------------------------- Salida

    def list_tools(self) -> list[Tool]:
        """Catálogo agregado de herramientas de todos los backends."""
        return list(self._schemas.values())

    def resolve(self, tool_name: str) -> BackendClient | None:
        """Reconoce a qué MCP pertenece una herramienta (None si es local)."""
        server_name = self.routes.get(tool_name)
        if server_name is None or server_name == LOCAL:
            return None
        return self._clients.get(server_name)

    # ------------------------------------------------------------- Despacho

    async def call_tool(self, name: str, arguments: dict[str, Any] | None) -> Any:
        """Reenvía una llamada entrante del cliente al MCP de origen."""
        handler = self._local_handlers.get(name)
        if handler is not None:
            return await handler(arguments or {})
        client = self.resolve(name)
        if client is None:
            return {
                "isError": True,
                "content": [{"type": "text", "text": f"[gateway] herramienta desconocida: '{name}'"}],
            }
        try:
            return await client.call_tool(name, arguments)
        except BackendDownError as exc:
            self.logger.warning(f"[gateway] backend caído al llamar '{name}': {exc}")
            return _down_message(exc.server, name)

    # --------------------------------------------------------------- Extras

    def status(self) -> dict[str, Any]:
        return {
            "servers": {
                name: client.describe()
                for name, client in self._clients.items()
            },
            "local_tools": sorted(self._local_handlers.keys()),
            "tool_count": len(self.routes),
        }
