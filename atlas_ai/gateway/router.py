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

import time
from uuid import uuid4
from typing import Any

from mcp.types import Tool

from atlas_ai.core.metrics import MetricsCollector
from atlas_ai.gateway.check_first import CheckFirst
from atlas_ai.gateway.client import BackendClient, BackendDownError


LOCAL = "__local__"  # nombre de "servidor" para tools propias del gateway


class CircuitBreaker:
    """Registra fallos de conexión consecutivos por backend (Fase 1.2): tras
    ``threshold`` fallos seguidos se abre (OPEN) durante ``timeout`` segundos
    y se dejan de reenviar llamadas a ese backend sin ni siquiera intentarlo,
    para no encadenar errores al LLM. Pasado el timeout se deja pasar un
    intento de sondeo (HALF_OPEN) antes de volver a CLOSED o reabrir."""

    def __init__(self, threshold: int = 5, timeout: float = 60.0) -> None:
        self.threshold = threshold
        self.timeout = timeout
        self._failures: dict[str, int] = {}
        self._opened_at: dict[str, float] = {}

    def is_open(self, server: str) -> bool:
        opened_at = self._opened_at.get(server)
        if opened_at is None:
            return False
        if time.monotonic() - opened_at >= self.timeout:
            self._opened_at.pop(server, None)  # ventana cumplida -> HALF_OPEN
            return False
        return True

    def record_success(self, server: str) -> None:
        self._failures.pop(server, None)
        self._opened_at.pop(server, None)

    def record_failure(self, server: str) -> None:
        count = self._failures.get(server, 0) + 1
        self._failures[server] = count
        if count >= self.threshold:
            self._opened_at[server] = time.monotonic()

    def state(self, server: str) -> str:
        if server in self._opened_at:
            return "open"
        if self._failures.get(server, 0) >= self.threshold:
            return "half_open"
        return "closed"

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

    def __init__(
        self,
        logger: Any,
        circuit_breaker: CircuitBreaker | None = None,
        event_bus: Any = None,
    ) -> None:
        self.logger = logger
        # tool_name -> server_name (LOCAL para tools propias del gateway)
        self.routes: dict[str, str] = {}
        # server_name -> BackendClient
        self._clients: dict[str, BackendClient] = {}
        # tool_name -> schema de la herramienta (para list_tools agregado)
        self._schemas: dict[str, Tool] = {}
        # tool_name -> handler (solo tools locales del gateway)
        self._local_handlers: dict[str, Any] = {}
        self.circuit = circuit_breaker or CircuitBreaker()
        self.check_first = CheckFirst()   # programar es el ultimo recurso (se aplica por codigo)
        self.event_bus = event_bus  # opcional (EventBus); None = sin notificar (tests, etc.)
        self.metrics = MetricsCollector()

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
            self._schemas[tool.name] = self._with_last_resort_notice(tool)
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
        self._schemas[tool.name] = self._with_last_resort_notice(tool)
        self._local_handlers[tool.name] = handler
        self.logger.info(f"[gateway] herramienta local registrada: '{tool.name}'")

    @staticmethod
    def _with_last_resort_notice(tool: Tool) -> Tool:
        """Las tools que programan anuncian en su descripcion que son el ultimo recurso."""
        new = CheckFirst.describe(tool.name, tool.description or "")
        if new == (tool.description or ""):
            return tool
        try:
            return tool.model_copy(update={"description": new})
        except Exception:  # noqa: BLE001 - nunca romper el registro por un aviso
            return tool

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
        call_id = uuid4().hex[:8]
        self.check_first.note(name)
        blocked = self.check_first.block_message(name)
        if blocked:
            self.logger.warning(f"[gateway] check-first: '{name}' rechazada (sin consulta previa de lo existente)")
            await self._publish_call(LOCAL, name, time.monotonic(), success=False, error="check-first", call_id=call_id)
            return {"isError": True, "content": [{"type": "text", "text": blocked}]}
        handler = self._local_handlers.get(name)
        if handler is not None:
            started = time.monotonic()
            await self._publish_started(LOCAL, name, call_id, arguments)
            try:
                result = await handler(arguments or {})
            except Exception as exc:  # noqa: BLE001
                await self._publish_call(LOCAL, name, started, success=False, error=str(exc), call_id=call_id)
                raise
            failed = isinstance(result, dict) and bool(result.get("isError"))
            await self._publish_call(LOCAL, name, started, success=not failed, call_id=call_id)
            return result
        client = self.resolve(name)
        if client is None:
            return {
                "isError": True,
                "content": [{"type": "text", "text": f"[gateway] herramienta desconocida: '{name}'"}],
            }
        if self.circuit.is_open(client.name):
            self.logger.warning(
                f"[gateway] circuito abierto para '{client.name}'; se omite '{name}' sin reintentar"
            )
            await self._publish_call(
                client.name, name, time.monotonic(), success=False, circuit_open=True,
                error="circuito abierto: backend marcado caído tras fallos consecutivos",
                call_id=call_id,
            )
            return _down_message(client.name, name)
        started = time.monotonic()
        await self._publish_started(client.name, name, call_id, arguments)
        try:
            result = await client.call_tool(name, arguments)
            self.circuit.record_success(client.name)
            failed = bool(getattr(result, "isError", False))
            await self._publish_call(client.name, name, started, success=not failed, call_id=call_id)
            return result
        except BackendDownError as exc:
            self.circuit.record_failure(exc.server)
            self.logger.warning(f"[gateway] backend caído al llamar '{name}': {exc}")
            await self._publish_call(
                client.name, name, started, success=False, error=str(exc), call_id=call_id
            )
            return _down_message(exc.server, name)

    async def _publish_started(
        self, server: str, tool: str, call_id: str, arguments: dict[str, Any] | None
    ) -> None:
        """Marca la llamada como EN EJECUCIÓN (F1). Solo se envían los nombres de
        los argumentos (nunca sus valores: pueden ser rutas, SQL o credenciales)."""
        if self.event_bus is None:
            return
        await self.event_bus.publish(
            "tool_started",
            {
                "call_id": call_id,
                "server": server,
                "tool": tool,
                "arg_keys": sorted((arguments or {}).keys())[:12],
            },
        )

    async def _publish_call(
        self,
        server: str,
        tool: str,
        started: float,
        *,
        success: bool,
        circuit_open: bool = False,
        error: str | None = None,
        call_id: str | None = None,
    ) -> None:
        duration_ms = round((time.monotonic() - started) * 1000, 1)
        self.metrics.record(
            server, success=success, duration_ms=duration_ms, error=error,
            circuit_state=self.circuit.state(server) if server != LOCAL else "closed",
        )
        if self.event_bus is None:
            return
        await self.event_bus.publish(
            "tool_called",
            {
                "server": server,
                "tool": tool,
                "success": success,
                "circuit_open": circuit_open,
                "duration_ms": duration_ms,
                "call_id": call_id,
                "error": (error or "")[:200] or None,
            },
        )

    # --------------------------------------------------------------- Extras

    def status(self) -> dict[str, Any]:
        metrics_by_name = {m.name: m for m in self.metrics.snapshot()}
        return {
            "servers": {
                name: {
                    **client.describe(),
                    "circuit_state": self.circuit.state(name),
                    "metrics": (metrics_by_name[name].to_dict() if name in metrics_by_name else None),
                }
                for name, client in self._clients.items()
            },
            "local_tools": sorted(self._local_handlers.keys()),
            "tool_count": len(self.routes),
        }

    def health(self) -> dict[str, Any]:
        """Salud agregada de todos los backends (Fase 7): usado por la tool MCP
        local ``gateway_health`` para que el LLM pueda diagnosticar el sistema
        sin depender de la WebUI (proceso separado, sin memoria compartida)."""
        return {
            "backends": [m.to_dict() for m in self.metrics.snapshot() if m.name != LOCAL],
            "local_tools_calls": next(
                (m.to_dict() for m in self.metrics.snapshot() if m.name == LOCAL), None
            ),
            "servers_connected": sum(1 for c in self._clients.values() if c.connected),
            "servers_total": len(self._clients),
            "tool_count": len(self.routes),
        }
