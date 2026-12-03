# ==============================================================================
# SCRIPT_ID: rustgis_mcp_bridge
# DESCRIPTION: Puente MCP (stdio) entre el gateway de AtlasGeo y `rustgis-cli mcp` (RustGIS). Si la app de
#   escritorio esta abierta con el MCP Relay activo, trabaja sobre ella (`--attach`) y el usuario ve los
#   resultados en su ventana; si no, usa un proyecto propio en memoria. Siempre con `--yes` (el LLM lee y escribe
#   archivos). Renombra las tools con el prefijo `rustgis_` para no chocar con las de otros backends. Anade las
#   tools del plugin AtlasGeo-AI: plantilla, guardado (solo via el gateway) y run_rustgis_tool.
# INPUTS: {"env": "RUSTGIS_CLI_PATH, RUSTGIS_RELAY_PORT, RUSTGIS_MCP_MODE (auto|attach|standalone)"}
# OUTPUTS: {"tools": "rustgis_* (ver rustgis_status)"}
# DEPENDENCIES: [mcp]
# EPSG_TARGET: n/a
# ==============================================================================
"""MCP puente: RustGIS (rustgis-cli mcp) a traves de AtlasGeo."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
import socket
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

import anyio
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server
from mcp.types import TextContent, Tool

from atlasgeo_ai.builtin_mcps.rustgis.toolbox import ops as toolbox_ops
from atlasgeo_ai.builtin_mcps.server_kit import traced_tools
from atlasgeo_ai.core.logs import setup_process_logging

log = logging.getLogger(__name__)

SERVER_ID = "rustgis"
server: Server = Server(SERVER_ID)

PREFIX = "rustgis_"
STATUS_TOOL = "rustgis_status"
DEFAULT_RELAY_PORT = 8767
START_TIMEOUT_S = 30.0
# Errores de un hijo `rustgis-cli` muerto o con la conexion al relay rota. Su str() suele ser VACIO, por eso se
# reportan siempre con el nombre del tipo.
_DEAD_CHILD = (anyio.ClosedResourceError, anyio.BrokenResourceError, anyio.EndOfStream, ConnectionError, OSError)


def cli_path() -> str | None:
    """Ruta de rustgis-cli: RUSTGIS_CLI_PATH (la fija el instalador) o el PATH."""
    explicit = os.getenv("RUSTGIS_CLI_PATH", "").strip()
    if explicit and Path(explicit).is_file():
        return explicit
    return shutil.which("rustgis-cli")


def relay_port() -> int:
    try:
        return int(os.getenv("RUSTGIS_RELAY_PORT", "") or DEFAULT_RELAY_PORT)
    except ValueError:
        return DEFAULT_RELAY_PORT


def relay_open(port: int | None = None) -> bool:
    """¿Hay una app de RustGIS con el MCP Relay encendido? (solo loopback, puerto 8767 por defecto)."""
    try:
        with socket.create_connection(("127.0.0.1", port or relay_port()), timeout=0.4):
            return True
    except OSError:
        return False


def app_running() -> bool:
    """¿Hay una ventana/proceso de RustGIS (no el CLI)? Solo Windows; en otros sistemas devuelve False."""
    if sys.platform != "win32":
        return False
    try:
        out = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, text=True, timeout=5).stdout
    except Exception:  # noqa: BLE001
        return False
    for line in out.splitlines():
        name = line.split(",", 1)[0].strip('" ').lower()
        if "rustgis" in name and "cli" not in name:
            return True
    return False


def wanted_mode() -> str:
    """attach si la app esta abierta con el relay; standalone si no. RUSTGIS_MCP_MODE fuerza uno."""
    forced = os.getenv("RUSTGIS_MCP_MODE", "auto").strip().lower()
    if forced in ("attach", "standalone"):
        return forced
    return "attach" if relay_open() else "standalone"


def cli_args(mode: str) -> list[str]:
    args = ["mcp", "--yes"]
    if mode == "attach":
        args.insert(1, "--attach")
    return args


class _Child:
    """`rustgis-cli mcp` como cliente MCP.

    El ciclo de vida (stdio_client + ClientSession) vive en UNA tarea propia: anyio exige abrir y cerrar sus
    cancel scopes en la misma tarea, y las llamadas del gateway llegan desde tareas distintas."""

    def __init__(self) -> None:
        self.mode: str | None = None
        self.session: ClientSession | None = None
        self._task: asyncio.Task | None = None
        self._stop = asyncio.Event()
        self._ready = asyncio.Event()
        self._error: str | None = None
        self._lock = asyncio.Lock()

    async def _run(self, exe: str, mode: str) -> None:
        params = StdioServerParameters(command=exe, args=cli_args(mode), env=dict(os.environ))
        try:
            async with stdio_client(params) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    self.session = session
                    self._ready.set()
                    await self._stop.wait()
        except Exception as exc:  # noqa: BLE001
            self._error = f"{type(exc).__name__}: {exc}"
            log.warning("rustgis-cli (%s) termino con error: %s", mode, self._error)
        finally:
            self.session = None
            self._ready.set()

    async def stop(self) -> None:
        if self._task is not None:
            self._stop.set()
            try:
                await asyncio.wait_for(self._task, timeout=5)
            except Exception:  # noqa: BLE001
                self._task.cancel()
        self._task, self.session, self.mode = None, None, None

    async def ensure(self) -> ClientSession:
        """Sesion viva en el modo que toca ahora; reinicia el hijo si el modo cambio o murio."""
        async with self._lock:
            mode = wanted_mode()
            alive = self.session is not None and self._task is not None and not self._task.done()
            if alive and mode == self.mode:
                return self.session  # type: ignore[return-value]
            await self.stop()
            exe = cli_path()
            if not exe:
                raise RuntimeError("No se encontro rustgis-cli. Define RUSTGIS_CLI_PATH o ejecuta: atlasgeo install rustgis")
            self._stop, self._ready, self._error = asyncio.Event(), asyncio.Event(), None
            self._task = asyncio.create_task(self._run(exe, mode))
            try:
                await asyncio.wait_for(self._ready.wait(), timeout=START_TIMEOUT_S)
            except asyncio.TimeoutError:
                await self.stop()
                raise RuntimeError(f"rustgis-cli mcp no respondio en {START_TIMEOUT_S:.0f}s") from None
            if self.session is None:
                err = self._error or "salio sin mensaje"
                await self.stop()
                raise RuntimeError(f"rustgis-cli mcp no arranco ({mode}): {err}")
            self.mode = mode
            log.info("rustgis-cli mcp arrancado en modo %s", mode)
            return self.session


_child = _Child()
_full_warned = False

_NOTE_TOOLS = (" [AtlasGeo: si el resultado trae un AVISO de RustGIS, comunicaselo al usuario antes de seguir; "
               "sin ventana el usuario NO ve estos cambios en la app.]")


def _notice(mode: str, changed_from: str | None, first: bool) -> str | None:
    """Aviso para el usuario cuando se trabaja SIN su ventana de RustGIS (o cuando se cambia de modo)."""
    if mode == "attach":
        if changed_from == "standalone":
            return ("AVISO de RustGIS: ahora se trabaja en la ventana abierta de RustGIS. "
                    "Lo hecho antes en el proyecto propio (en memoria) no esta en la ventana.")
        return None
    if app_running():
        motivo = ("La app de RustGIS esta abierta pero el MCP Relay esta apagado. Pidele al usuario: "
                  "Ayuda > MCP Relay (o Ctrl+K) en RustGIS; la proxima llamada se conectara sola.")
    else:
        motivo = ("No hay ventana de RustGIS abierta. Si el usuario quiere ver los resultados en la app: "
                  "que abra RustGIS y active Ayuda > MCP Relay (Ctrl+K).")
    if first:
        return ("AVISO de RustGIS: se esta trabajando en un proyecto PROPIO en memoria, no en la ventana del usuario; "
                "el usuario NO vera estos cambios en la app. " + motivo +
                " Informale esto al usuario ahora y pregunta si prefiere conectar la ventana o seguir asi "
                "(el resultado se puede exportar a archivo).")
    return "AVISO de RustGIS: sigue sin ventana (proyecto propio en memoria). " + motivo


def _status() -> dict[str, Any]:
    relay = relay_open()
    app = app_running()
    if relay:
        trabajo = "en la ventana de RustGIS (attach)"
    elif app:
        trabajo = "proyecto propio; la app esta abierta pero sin MCP Relay (Ctrl+K > MCP Relay para verla)"
    else:
        trabajo = "proyecto propio en memoria (sin ventana de RustGIS)"
    return {
        "rustgis_cli": cli_path(),
        "app_abierta": app,
        "mcp_relay_activo": relay,
        "puerto_relay": relay_port(),
        "modo_actual": _child.mode,
        "trabajando": trabajo,
        "avisar_al_usuario": None if relay else _notice("standalone", None, True),
        "nota": "Si abres la app despues, activa MCP Relay (Ctrl+K) y la siguiente llamada se conecta sola.",
    }


# ---- tools del plugin AtlasGeo-AI (las atiende este servidor, no rustgis-cli) -------------------------------------
TEMPLATE_TOOL = toolbox_ops.TEMPLATE_TOOL
SAVE_TOOL = "save_atlasgeo_tool_rustgis"
RUN_TOOL = toolbox_ops.RUN_TOOL
TARGETS = ("auto", "live", "standalone")
_UNKNOWN_IN_APP = "no tool '"            # respuesta de la app cuando aun no cargo una tool nueva

LOCAL_TOOLS = [
    Tool(name=TEMPLATE_TOOL,
         description=("Plantilla comentada de una tool de AtlasGeo-AI para RustGIS (una clase con `parameters`, cada "
                      "uno con su `kind`, y `execute(self, ctx, params)`). Usala para convertir un proceso que se va a "
                      "repetir en tool y guardala con validate_script(server='rustgis', save=true, test_parameters=...)."),
         inputSchema={"type": "object", "properties": {}, "additionalProperties": False}),
    Tool(name=SAVE_TOOL,
         description=("INTERNA del gateway: la llama validate_script(server='rustgis', save=true). Valida la tool con "
                      "rustgis-cli sin ventana y la instala en el plugin AtlasGeo-AI. Llamada directa: se rechaza."),
         inputSchema={"type": "object", "additionalProperties": False, "required": ["code", "tool_name"],
                      "properties": {
                          "code": {"type": "string"}, "tool_name": {"type": "string"},
                          "test_parameters": {"type": "object"}, "overwrite": {"type": "boolean", "default": False},
                          "reason": {"type": "string", "default": ""}}}),
    Tool(name=RUN_TOOL,
         description=("Ejecuta una tool guardada de AtlasGeo-AI en RustGIS (las muestran list_generated_scripts y "
                      "find_tool_for_task) con sus `params`. Una capa se da por su nombre en el mapa o por la ruta de "
                      "un archivo. En la ventana abierta (MCP Relay) si RustGIS ya la conoce; si no, sin ventana: las "
                      "capas resultado se guardan en `output_dir` y, con la app abierta, se anaden a su mapa."),
         inputSchema={"type": "object", "additionalProperties": False, "required": ["tool"],
                      "properties": {
                          "tool": {"type": "string", "description": "Nombre de la tool (p. ej. contar_por_clase)."},
                          "params": {"type": "object", "description": "Valores de sus parametros."},
                          "output_dir": {"type": "string",
                                         "description": "Carpeta de salida (obligatoria sin ventana)."},
                          "target": {"type": "string", "enum": list(TARGETS), "default": "auto"},
                          "timeout": {"type": "number", "minimum": 1, "maximum": 86400, "default": 1800}}}),
]


def _json_content(data: dict[str, Any]) -> list[TextContent]:
    return [TextContent(type="text", text=json.dumps(data, ensure_ascii=False, indent=2, default=str))]


def _text_of(result: Any) -> str:
    return " ".join(getattr(c, "text", "") for c in result.content).strip()


async def _save_tool(args: dict[str, Any]) -> dict[str, Any]:
    from atlasgeo_ai.tools import internal_call

    code = args.get("code") or ""
    if internal_call.check(code, args.get("reason") or "") != internal_call.SIGNED:
        return {"saved": False, "error": "Usa validate_script(server='rustgis', save=true, test_parameters=...): el "
                                         "gateway revisa el codigo antes de guardarlo como tool."}
    return await asyncio.to_thread(toolbox_ops.save_impl, args.get("tool_name") or "", code,
                                   dict(args.get("test_parameters") or {}), bool(args.get("overwrite", False)),
                                   app_running())


async def _window_session() -> ClientSession | None:
    """La sesion con la ventana de RustGIS (MCP Relay), o None si se trabaja sin ventana."""
    session = await _child.ensure()
    return session if _child.mode == "attach" else None


async def _run_in_window(session: ClientSession, rustgis_id: str,
                         values: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
    """(resultado, "") si la ventana la ejecuto; (None, motivo) si no pudo (p. ej. aun no carga la tool)."""
    result = await session.call_tool("run_tool", {"tool": rustgis_id, "params": values})
    text = _text_of(result)
    if result.isError or text.startswith(_UNKNOWN_IN_APP):
        return None, text or "RustGIS no ejecuto la tool"
    try:
        return {"status": "ok", "target": "live", "result": json.loads(text)}, ""
    except json.JSONDecodeError:
        return {"status": "ok", "target": "live", "result": text}, ""


async def _add_to_window(session: ClientSession, layers: list[dict[str, Any]]) -> list[str]:
    """Anade las capas resultado (archivos) al mapa abierto; devuelve las que se anadieron."""
    added = []
    for layer in layers:
        res = await session.call_tool("run_command", {"command": "layer.addData",
                                                      "params": {"path": layer["path"], "name": layer["name"]}})
        if not res.isError:
            added.append(layer["name"])
    return added


async def _export_window_layers(session: ClientSession, params: dict[str, Any], parameters: list[dict[str, Any]],
                                folder: Path) -> tuple[dict[str, Any], str | None]:
    """Las capas de entrada dadas por su nombre en el mapa se exportan a GeoJSON para ejecutar sin ventana:
    (params con las rutas, motivo si una no se pudo exportar)."""
    from atlasgeo_ai.builtin_mcps.rustgis.toolbox.host import layer_file
    from atlasgeo_ai.builtin_mcps.rustgis.toolbox.tools import LAYER_KINDS

    values = dict(params)
    for spec in parameters:
        layer = values.get(spec["name"])
        if spec.get("type") not in LAYER_KINDS or not layer or Path(str(layer)).is_file():
            continue
        path = folder / layer_file(layer)
        res = await session.call_tool("run_command", {"command": "share.exportLayer",
                                                      "params": {"layer": layer, "path": str(path)}})
        if res.isError or not path.is_file():
            return values, f"No se pudo exportar la capa {layer!r} de la ventana: {_text_of(res)}"
        values[spec["name"]] = str(path)
    return values, None


async def _run_tool(args: dict[str, Any]) -> dict[str, Any]:
    name, target = args.get("tool") or "", args.get("target") or "auto"
    if target not in TARGETS:
        return {"error": f"target debe ser uno de {list(TARGETS)}"}
    card = toolbox_ops.card_of(name)
    if card is None:
        return {"error": f"No existe la tool {toolbox_ops.tool_id(name)} (list_generated_scripts muestra las instaladas)."}
    params = dict(args.get("params") or {})
    try:
        values, data = toolbox_ops.prepare_inputs(params, card["parameters"])
    except ValueError as exc:
        return {"error": str(exc)}
    note = None
    window = await _window_session() if target != "standalone" and relay_open() else None
    if window is not None and not data:
        done, why = await _run_in_window(window, card["rustgis_id"], values)
        if done:
            return done
        if target == "live" or not why.startswith(_UNKNOWN_IN_APP):
            return {"error": why}
        note = "RustGIS aun no carga esta tool (aparece al reiniciar la app): se ejecuto sin ventana."
    elif target == "live":
        return {"error": "Para ejecutarla en la ventana: RustGIS abierto con MCP Relay y las capas por su nombre en el mapa."}
    if not args.get("output_dir"):
        return {"error": "Sin ventana las capas resultado se guardan en archivos: indica output_dir (una carpeta de "
                         "salida del workspace).", **({"note": note} if note else {})}
    with tempfile.TemporaryDirectory(prefix="atlasgeoai_rustgis_inputs_") as inputs:
        if window is not None:
            params, problem = await _export_window_layers(window, params, card["parameters"], Path(inputs))
            if problem:
                return {"error": problem}
        res = await asyncio.to_thread(toolbox_ops.run_standalone, name, params, args.get("output_dir"),
                                      float(args.get("timeout") or 1800))
    if res.get("status") == "ok" and window is not None:
        res["added_to_map"] = await _add_to_window(window, res.get("layers", []))
    if note:
        res["note"] = note
    return res


@server.list_tools()
async def _list_tools() -> list[Tool]:
    status = Tool(
        name=STATUS_TOOL,
        description="Estado de RustGIS a traves de AtlasGeo: ruta del CLI, si la app esta abierta, si el MCP Relay esta activo y donde se trabaja.",
        inputSchema={"type": "object", "properties": {}},
    )
    out = [status, *LOCAL_TOOLS]
    try:
        session = await _child.ensure()
        tools = (await session.list_tools()).tools
    except Exception as exc:  # noqa: BLE001
        log.warning("rustgis: no se listaron tools: %s", exc)
        return out
    for t in tools:
        out.append(Tool(name=PREFIX + t.name, description=(t.description or "") + _NOTE_TOOLS, inputSchema=t.inputSchema))
    return out


@server.call_tool()
@traced_tools(SERVER_ID)
async def _call_tool(name: str, arguments: dict[str, Any] | None) -> list[Any]:
    if name == STATUS_TOOL:
        return [TextContent(type="text", text=json.dumps(_status(), ensure_ascii=False, indent=2))]
    if name == TEMPLATE_TOOL:
        return _json_content({"template": toolbox_ops.template(),
                              "save_with": "validate_script(server='rustgis', script_id=<nombre de la clase>, "
                                           "script=<codigo>, save=true, test_parameters={<parametro>: <valor; para "
                                           "una capa, la ruta de un archivo>, ...})",
                              "run_with": toolbox_ops.run_with("<nombre>")})
    if name == SAVE_TOOL:
        return _json_content(await _save_tool(arguments or {}))
    if name == RUN_TOOL:
        return _json_content(await _run_tool(arguments or {}))
    if not name.startswith(PREFIX):
        raise ValueError(f"herramienta desconocida: {name}")
    previous = _child.mode
    session = await _child.ensure()
    result = None
    for attempt in (1, 2):
        try:
            result = await session.call_tool(name[len(PREFIX):], arguments or {})
            break
        except _DEAD_CHILD as exc:
            # El hijo murio o perdio el relay (app cerrada/reabierta, relay reiniciado) pero la sesion seguia "viva":
            # se reinicia y se reintenta UNA vez, para que el usuario no tenga que reiniciar AtlasGeo.
            log.warning("rustgis-cli dejo de responder (%s: %s); reiniciando (intento %s)", type(exc).__name__, exc, attempt)
            await _child.stop()
            if attempt == 2:
                raise RuntimeError(
                    f"rustgis-cli dejo de responder ({type(exc).__name__}). Comprueba que RustGIS siga abierta con "
                    "Ayuda > MCP Relay activo y repite la orden."
                ) from exc
            session = await _child.ensure()
        except Exception as exc:  # noqa: BLE001 - nunca devolver un error sin texto
            raise RuntimeError(f"{type(exc).__name__}: {exc}") from exc
    mode = _child.mode or "standalone"
    # El aviso completo sale una vez por tramo sin ventana (list_tools ya pudo haber arrancado el hijo).
    global _full_warned
    first = not _full_warned
    aviso = _notice(mode, previous, first)
    _full_warned = mode == "standalone"
    if result.isError:
        text = " ".join(getattr(c, "text", "") for c in result.content).strip()
        prefijo = f"{aviso}\n" if aviso else ""
        raise RuntimeError(prefijo + (text or "rustgis-cli devolvio un error"))
    content = list(result.content)
    lost = _geometry_lost(content)
    if lost:
        raise RuntimeError(lost)
    return ([TextContent(type="text", text=aviso)] + content) if aviso else content


_LOST_GEOMETRY = "couldn't be converted to longitude/latitude"


def _geometry_lost(content: list[Any]) -> str | None:
    """GeoLibre responde 'exito' cuando no pudo pasar las geometrias a longitud/latitud (raster en un CRS proyectado):
    devuelve una tabla sin geometria y ninguna capa. Se convierte en error con la causa y el arreglo."""
    for block in content:
        try:
            data = json.loads(getattr(block, "text", "") or "")
        except ValueError:
            continue
        if not isinstance(data, dict) or data.get("layers"):
            continue
        notice = next((n for n in data.get("notices") or [] if _LOST_GEOMETRY in str(n)), None)
        if notice:
            return (f"RustGIS no creo ninguna capa: {notice.strip()}. Sus herramientas de vectorizacion necesitan el raster "
                    "en longitud/latitud (EPSG:4326): carga el raster en ese CRS (en una receta, CRS manual 4326 en la "
                    "caja que lo carga).")
    return None


async def _main() -> None:
    setup_process_logging(SERVER_ID)
    try:
        async with stdio_server() as (read, write):
            await server.run(read, write, server.create_initialization_options())
    finally:
        await _child.stop()


if __name__ == "__main__":
    asyncio.run(_main())
