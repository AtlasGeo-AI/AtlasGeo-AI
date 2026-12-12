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

import asyncio
import contextlib
import json
import re
import time
from uuid import uuid4
from typing import Any

from mcp.shared.exceptions import McpError
from mcp.types import Tool

from atlasgeo_ai.core.metrics import MetricsCollector
from atlasgeo_ai.gateway.check_first import CheckFirst
from atlasgeo_ai.gateway import session as _session
from atlasgeo_ai.gateway import settings, tool_results
from atlasgeo_ai.gateway import workspace_gate, write_guard
from atlasgeo_ai.gateway.client import BackendClient, BackendDownError
from atlasgeo_ai.tools import native_registry, tool_registry


LOCAL = "__local__"  # nombre de "servidor" para tools propias del gateway
NATIVE_DETAILS_TIMEOUT_S = 30.0   # tope para pedir el detalle de un algoritmo nativo (en segundo plano)


def _pick_export_layers_to_gpkg(arguments: dict[str, Any]) -> str | None:
    """QGIS referencia capas del proyecto por `layer_id` y lee archivos (.gpkg, .shp, .geojson...) directamente;
    ArcGIS Pro, feature classes (`memory\\x`, .gdb). Sin este criterio la ruta dependeria del orden de registro."""
    items = [i for i in (arguments.get("items") or []) if isinstance(i, dict)]
    paths = [str(i.get("path", "")).lower() for i in items]
    if any(p.startswith("memory") or ".gdb" in p for p in paths):
        return "arcgispro"
    if any(i.get("layer_id") for i in items) or any(paths):
        return "qgis"
    return None


# tool compartida entre MCPs -> funcion que elige el servidor segun los argumentos (None = ruta por defecto)
SHARED_TOOL_PICKERS = {"export_layers_to_gpkg": _pick_export_layers_to_gpkg}


class CircuitBreaker:
    """Registra fallos de conexión consecutivos por backend (Fase 1.2): tras
    ``threshold`` fallos seguidos se abre (OPEN) durante ``timeout`` segundos
    y se dejan de reenviar llamadas a ese backend sin ni siquiera intentarlo,
    para no encadenar errores al LLM. Pasado el timeout se deja pasar un
    intento de sondeo (HALF_OPEN) antes de volver a CLOSED o reabrir."""

    def __init__(self, threshold: int | None = None, timeout: float | None = None) -> None:
        # Por defecto salen de gateway.settings (ATLASGEO_CIRCUIT_THRESHOLD / ATLASGEO_CIRCUIT_TIMEOUT_S).
        self.threshold = threshold if threshold is not None else settings.get_int("ATLASGEO_CIRCUIT_THRESHOLD")
        self.timeout = timeout if timeout is not None else settings.get_float("ATLASGEO_CIRCUIT_TIMEOUT_S")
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

# Nombres amigables de los backends integrados (el resto usa su ServerSpec.description).
_FRIENDLY = {
    "qgis": "el motor geoespacial QGIS",
    "arcgispro": "ArcGIS Pro",
    "spatialite": "la base espacial SpatiaLite",
    "postgis": "la base PostGIS",
    "lidar": "el procesador LiDAR",
    "remote_sensing": "el módulo de teledetección (STAC/Sentinel)",
    "gee": "Google Earth Engine",
    "colab": "Google Colab",
    "odm": "el servicio de fotogrametría ODM/WebODM",
    "metashape": "Agisoft Metashape",
    "envi": "ENVI/IDL",
    "executor": "el ejecutor de scripts",
}


def _down_message(server: str, tool_name: str, description: str = "") -> dict[str, Any]:
    """Mensaje claro para el LLM cuando un backend está caído o desconectado."""
    friendly = _FRIENDLY.get(server) or (
        f"el backend '{server}'" + (f" ({description})" if description else "")
    )
    return {
        "isError": True,
        "content": [
            {
                "type": "text",
                "text": (
                    f"{friendly[:1].upper() + friendly[1:]} está caído o desconectado y no pudo "
                    f"responder a la herramienta '{tool_name}'. NO es un error de "
                    f"tu código ni del gateway: el backend no está disponible "
                    f"ahora mismo. Informa al usuario de que abra o reconecte la "
                    f"aplicación o el servicio correspondiente (consulta gateway_health "
                    f"para el estado) y vuelve a intentarlo cuando esté disponible."
                ),
            }
        ],
    }


_CODE_KEYS = ("sql", "code", "query", "script", "expression")
_SECRET_RE = re.compile(r"pass|token|secret|key|pwd|credential", re.I)


def _call_detail(arguments: Any, limit: int = 300) -> str:
    """Vista previa corta de lo que ejecuta una llamada (SQL/codigo o parametros escalares) para la tarjeta
    «En ejecucion». Nunca incluye valores de argumentos que parezcan secretos."""
    if not isinstance(arguments, dict):
        return ""
    for k in _CODE_KEYS:
        v = arguments.get(k)
        if isinstance(v, str) and v.strip():
            text = " ".join(v.split())
            break
    else:
        parts = []
        for k, v in arguments.items():
            if _SECRET_RE.search(str(k)):
                continue
            if isinstance(v, (str, int, float, bool)):
                parts.append(f"{k}={v}")
            elif isinstance(v, (list, dict)):
                parts.append(f"{k}={json.dumps(v, ensure_ascii=False, default=str)}")
        text = " · ".join(parts)
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _caller() -> dict[str, str]:
    """Quien hizo la llamada (cliente LLM y sesion) para el Workflow; vacio fuera del daemon."""
    info = _session.current()
    if info is None or not info.client:
        return {}
    return {"client": info.client, "session": info.id}


# Tools que dependen del workspace en foco: GEE (area/asset activos y carpeta de salida) y ArcGIS Pro (donde se guarda el
# .aprx por defecto): cada workspace maneja lo suyo.
_WORKSPACE_TOOLS = {
    ("gee", "gee_status"), ("gee", "gee_download_export"), ("gee", "gee_run_code"), ("gee", "gee_export"),
    ("gee", "gee_preview"), ("colab", "colab_download"), ("colab", "colab_drive_download"),
    ("colab", "colab_get_layer"), ("colab", "colab_report"),
    ("arcgispro", "save_arcgis_project"), ("arcgispro", "load_layers_in_arcgis"),
}


def _with_session_workspace(server: str, tool: str, arguments: dict[str, Any] | None) -> dict[str, Any] | None:
    """Pasa el workspace de ESTA sesion a las tools que lo necesitan (si el LLM no lo indico)."""
    if (server, tool) not in _WORKSPACE_TOOLS:
        return arguments
    args = dict(arguments or {})
    if not str(args.get("workspace") or "").strip():
        from atlasgeo_ai.gateway.workspace import focus_workspace

        ws = focus_workspace()
        if ws:
            args["workspace"] = ws
    return args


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
        # Arranque de backends: por defecto "listo" (tests, modo sin arranque); start_backends lo arma.
        self._ready = asyncio.Event()
        self._ready.set()
        self._on_change: list[Any] = []   # callbacks sin args: el catalogo cambio (list_changed)
        self._background: set[asyncio.Task] = set()   # ayudas del cerebro que no hacen esperar la respuesta

    # ------------------------------------------------------------- Registro

    def expect_backends(self) -> None:
        """Marca que los backends estan arrancando: list_tools espera a mark_backends_ready."""
        self._ready.clear()

    def mark_backends_ready(self) -> None:
        self._ready.set()
        self._notify_changed()

    async def wait_backends_ready(self, timeout: float) -> bool:
        """Espera (con tope) a que termine el arranque; True si ya estan listos."""
        if self._ready.is_set():
            return True
        try:
            await asyncio.wait_for(self._ready.wait(), timeout=timeout)
        except asyncio.TimeoutError:
            return False
        return True

    def _notify_changed(self) -> None:
        for cb in list(self._on_change):
            try:
                cb()
            except Exception:  # noqa: BLE001 - avisar del cambio nunca rompe el registro
                pass

    def register(self, client: BackendClient) -> None:
        """Indexa las herramientas de un backend en la tabla de rutas.

        Si el cliente ya estaba registrado (reconexion), primero se retiran sus
        rutas anteriores: una tool que el backend dejo de exponer no queda como
        ruta fantasma. Una tool local gana siempre ante un backend homonimo."""
        self.unregister_routes(client.name)
        self._clients[client.name] = client
        for tool in client.tools:
            current = self.routes.get(tool.name)
            if current == LOCAL:
                self.logger.warning(
                    "[gateway] la herramienta '%s' de '%s' se ignora: ya existe una herramienta local con ese nombre.",
                    tool.name, client.name
                )
                continue
            if current is not None and current != client.name:
                self.logger.warning(
                    "[gateway] herramienta duplicada '%s': la expone '%s' y '%s'. Gana la última registrada.",
                    tool.name, current, client.name
                )
            self.routes[tool.name] = client.name
            self._schemas[tool.name] = self._with_last_resort_notice(tool)
        self.logger.info(
            "[gateway] router: %s herramientas totales (%s servidores)", len(self.routes), len(self._clients)
        )
        self._notify_changed()

    def unregister_routes(self, server_name: str) -> None:
        """Quita las rutas cuyo DUEÑO actual es ``server_name`` (no el cliente).

        Nunca toca rutas ganadas por otro servidor con el mismo nombre de tool;
        si otro backend registrado tambien expone esa tool, la ruta pasa a el."""
        removed = [t for t, s in self.routes.items() if s == server_name]
        for tool_name in removed:
            self.routes.pop(tool_name, None)
            self._schemas.pop(tool_name, None)
        for tool_name in removed:
            for other_name, other in self._clients.items():
                if other_name == server_name:
                    continue
                match = next((t for t in other.tools if t.name == tool_name), None)
                if match is not None:
                    self.routes[tool_name] = other_name
                    self._schemas[tool_name] = self._with_last_resort_notice(match)
                    break

    def unregister(self, server_name: str) -> None:
        """Quita un servidor: sus rutas y su cliente."""
        self._clients.pop(server_name, None)
        self.unregister_routes(server_name)

    def register_local(self, tool: Tool, handler) -> None:
        """Registra una herramienta propia del gateway (no de un backend)."""
        if tool.name in self.routes:
            self.logger.warning(
                "[gateway] herramienta local '%s' sobreescribe la ruta existente", tool.name
            )
        self.routes[tool.name] = LOCAL
        self._schemas[tool.name] = self._with_last_resort_notice(tool)
        self._local_handlers[tool.name] = handler
        self.logger.info("[gateway] herramienta local registrada: '%s'", tool.name)

    async def call_local(self, name: str, arguments: dict[str, Any]) -> Any:
        """Ejecuta una herramienta local por una accion que lanza el USUARIO desde la CLI o la WebUI (p. ej. importar
        una tool). Sin las reglas de la sesion del LLM (consulta previa, workspace elegido); las protecciones propias
        de la herramienta (inspeccion del codigo, validacion) se aplican igual."""
        handler = self._local_handlers.get(name)
        if handler is None:
            return {"isError": True, "content": [{"type": "text", "text": f"herramienta local desconocida: {name}"}]}
        return await handler(arguments)

    @staticmethod
    def _with_last_resort_notice(tool: Tool) -> Tool:
        """Las tools que programan anuncian en su descripcion que son el ultimo recurso."""
        tool = write_guard.with_global_flag(tool)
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

    def resolve(self, tool_name: str, arguments: dict[str, Any] | None = None) -> BackendClient | None:
        """Reconoce a qué MCP pertenece una herramienta (None si es local).

        Una tool COMPARTIDA (mismo nombre en QGIS y ArcGIS Pro) se enruta por sus argumentos (`SHARED_TOOL_PICKERS`);
        si no hay criterio, se usa el último servidor registrado."""
        server_name = self.routes.get(tool_name)
        if server_name is None or server_name == LOCAL:
            return None
        picker = SHARED_TOOL_PICKERS.get(tool_name)
        if picker is not None:
            preferred = picker(arguments or {})
            if preferred and preferred in self._clients and any(t.name == tool_name for t in self._clients[preferred].tools):
                server_name = preferred
        return self._clients.get(server_name)

    # ------------------------------------------------------------- Despacho

    async def call_tool(self, name: str, arguments: dict[str, Any] | None) -> Any:
        """Reenvía una llamada entrante del cliente al MCP de origen."""
        call_id = uuid4().hex[:8]
        self.check_first.note(name)
        blocked = self.check_first.block_message(name)
        if blocked:
            self.logger.warning("[gateway] check-first: '%s' rechazada (sin consulta previa de lo existente)", name)
            await self._publish_call(LOCAL, name, time.monotonic(), success=False, error="check-first", call_id=call_id)
            return {"isError": True, "content": [{"type": "text", "text": blocked}]}
        no_ws = workspace_gate.block_message(name)
        if no_ws:
            self.logger.warning("[gateway] workspace: '%s' rechazada (sesión sin workspace elegido)", name)
            await self._publish_call(LOCAL, name, time.monotonic(), success=False, error="sin-workspace", call_id=call_id)
            return {"isError": True, "content": [{"type": "text", "text": no_ws}]}
        blocked_write, arguments = write_guard.check(name, arguments)
        if blocked_write:
            self.logger.warning("[gateway] write-guard: '%s' rechazada (operacion destructiva sin confirmacion)", name)
            await self._publish_call(LOCAL, name, time.monotonic(), success=False, error="write-guard", call_id=call_id)
            return {"isError": True, "content": [{"type": "text", "text": blocked_write}]}
        handler = self._local_handlers.get(name)
        if handler is not None:
            started = time.monotonic()
            await self._publish_started(LOCAL, name, call_id, arguments)
            try:
                result = await handler(arguments or {})
            except asyncio.CancelledError:
                await self._publish_call(LOCAL, name, started, success=False, error="cancelada", call_id=call_id)
                raise
            except Exception as exc:  # noqa: BLE001
                await self._publish_call(
                    LOCAL, name, started, success=False, error=str(exc) or type(exc).__name__, call_id=call_id
                )
                raise
            failure = tool_results.failure(result)
            await self._publish_call(LOCAL, name, started, success=failure is None, error=failure, call_id=call_id)
            return result
        client = self.resolve(name, arguments)
        if client is None:
            return {
                "isError": True,
                "content": [{"type": "text", "text": f"[gateway] herramienta desconocida: '{name}'"}],
            }
        if self.circuit.is_open(client.name):
            self.logger.warning(
                "[gateway] circuito abierto para '%s'; se omite '%s' sin reintentar", client.name, name
            )
            await self._publish_call(
                client.name, name, time.monotonic(), success=False, circuit_open=True,
                error="circuito abierto: backend marcado caído tras fallos consecutivos",
                call_id=call_id,
            )
            return _down_message(client.name, name, self._description(client.name))
        arguments = _with_session_workspace(client.name, name, arguments)
        started = time.monotonic()
        await self._publish_started(client.name, name, call_id, arguments)
        try:
            result = await client.call_tool(name, arguments)
        except BackendDownError as exc:
            self.circuit.record_failure(exc.server)
            self.logger.warning("[gateway] backend caído al llamar '%s': %s", name, exc)
            await self._publish_call(
                client.name, name, started, success=False, error=str(exc), call_id=call_id
            )
            return _down_message(exc.server, name, self._description(exc.server))
        except asyncio.CancelledError:
            # No es culpa del backend: no cuenta para el circuito, pero la llamada se cierra.
            await self._publish_call(
                client.name, name, started, success=False, error="cancelada", call_id=call_id
            )
            raise
        except TimeoutError as exc:
            # Tope de tiempo de UNA llamada (ATLASGEO_BACKEND_CALL_TIMEOUT_S): el backend
            # sigue vivo, asi que no cuenta para el circuito.
            self.logger.warning("[gateway] timeout al llamar '%s': %s", name, exc)
            await self._publish_call(
                client.name, name, started, success=False, error=str(exc), call_id=call_id
            )
            return {"isError": True, "content": [{"type": "text", "text": f"[gateway] {exc}"}]}
        except Exception as exc:  # noqa: BLE001 - McpError, crash del backend...
            # Un McpError es la respuesta de un backend VIVO (parametros invalidos, tool desconocida): no lo marca
            # caido. Solo cuentan los fallos de conexion o de proceso.
            if not isinstance(exc, McpError):
                self.circuit.record_failure(client.name)
            self.logger.warning("[gateway] fallo inesperado al llamar '%s': %r", name, exc)
            await self._publish_call(
                client.name, name, started, success=False,
                error=str(exc) or type(exc).__name__, call_id=call_id,
            )
            return {
                "isError": True,
                "content": [{"type": "text", "text": (
                    f"[gateway] la herramienta '{name}' de '{client.name}' falló: "
                    f"{type(exc).__name__}: {exc}"
                )}],
            }
        self.circuit.record_success(client.name)
        # failure() tambien lee el error que algunos backends (ArcGIS Pro, ENVI) dejan en el JSON sin marcar isError.
        failure = tool_results.failure(result)
        await self._publish_call(client.name, name, started, success=failure is None, error=failure, call_id=call_id)
        if name in tool_registry.RUN_ARGS:
            with contextlib.suppress(Exception):     # uso y linaje son ayudas del cerebro: nunca cambian la respuesta
                await asyncio.to_thread(tool_registry.record_use, name, arguments, error=failure,
                                        duration_s=time.monotonic() - started)
        await self._remember_native(client, name, arguments, result, time.monotonic() - started)
        return result

    async def _remember_native(self, client: BackendClient, name: str, arguments: dict[str, Any] | None,
                               result: Any, duration_s: float) -> None:
        """Algoritmos nativos que se usan de verdad: el detalle que trajo su busqueda y cada corrida (los que funcionan
        suben al cerebro y, si nadie los describio, se pide su detalle en segundo plano). Ayuda del cerebro: nunca
        cambia ni demora la respuesta."""
        if name not in native_registry.CALLS and name not in native_registry.DETAILS:
            return
        with contextlib.suppress(Exception):
            if name in native_registry.DETAILS:
                await asyncio.to_thread(native_registry.record_details, client.name, name, arguments,
                                        tool_results.payload(result))
                return
            failure = tool_results.failure(result)
            await asyncio.to_thread(native_registry.record_call, client.name, name, arguments, error=failure,
                                    duration_s=duration_s)
            request = None if failure else await asyncio.to_thread(native_registry.details_request, client.name,
                                                                   name, arguments)
            if request is not None:
                task = asyncio.create_task(self._describe_native(client, *request))
                self._background.add(task)
                task.add_done_callback(self._background.discard)

    async def aclose(self) -> None:
        """Cancela y espera las ayudas del cerebro en segundo plano (al apagar no quedan llamadas colgadas)."""
        tasks = list(self._background)
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self._background.clear()

    async def _describe_native(self, client: BackendClient, tool: str, arguments: dict[str, Any]) -> None:
        """Pide al programa el detalle de un algoritmo nativo recien subido al cerebro y completa su ficha."""
        try:
            result = await asyncio.wait_for(client.call_tool(tool, arguments), NATIVE_DETAILS_TIMEOUT_S)
            await asyncio.to_thread(native_registry.record_details, client.name, tool, arguments,
                                    tool_results.payload(result))
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - es una ayuda: no afecta a la llamada del LLM
            self.logger.debug("[gateway] no se pudo describir %s.%s", client.name, tool, exc_info=True)

    def _description(self, server: str) -> str:
        client = self._clients.get(server)
        spec = getattr(getattr(client, "managed", None), "spec", None)
        return str(getattr(spec, "description", "") or "")

    async def _publish_started(
        self, server: str, tool: str, call_id: str, arguments: dict[str, Any] | None
    ) -> None:
        """Marca la llamada como EN EJECUCIÓN (F1). Solo se envían los nombres de
        los argumentos (nunca sus valores: pueden ser rutas, SQL o credenciales)."""
        if self.event_bus is None:
            return
        try:
            keys = sorted(str(k) for k in arguments.keys())[:12] if isinstance(arguments, dict) else []
            await self.event_bus.publish(
                "tool_started",
                {"call_id": call_id, "server": server, "tool": tool, "arg_keys": keys,
                 "detail": _call_detail(arguments), **_caller()},
            )
        except Exception as exc:  # noqa: BLE001 - la telemetria nunca rompe una llamada
            self.logger.debug("[gateway] tool_started no publicado: %r", exc)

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
        try:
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
                    **_caller(),
                },
            )
        except Exception as exc:  # noqa: BLE001 - la telemetria nunca rompe una llamada
            self.logger.debug("[gateway] tool_called no publicado: %r", exc)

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
