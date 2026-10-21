# ==============================================================================
# SCRIPT_ID: gateway_server
# DESCRIPTION: Servidor MCP stdio del gateway construido con FastMCP. Expone el
#   catálogo agregado de herramientas (list_tools) y despacha cada llamada
#   (call_tool) al backend correcto vía el Router. Se subclasea FastMCP y se
#   sobreescriben list_tools/call_tool para conservar los schemas JSON y el
#   CallToolResult originales de cada MCP (passthrough fiel).
# INPUTS: {"router": "Router"}
# OUTPUTS: {"FastMCP": "Servidor MCP listo para run_stdio_async()"}
# DEPENDENCIES: [mcp]
# ==============================================================================

from __future__ import annotations

import asyncio
import logging
import os
import weakref
from typing import Any

from mcp.server.fastmcp import FastMCP
from mcp.types import CallToolResult, Tool

from atlasgeo_ai.gateway import session as _session
from atlasgeo_ai.gateway.router import Router

_LOG = logging.getLogger("atlasgeo.gateway")
GATEWAY_NAME = "atlasgeo-gateway"
GATEWAY_VERSION = "0.1.0"

def _list_tools_wait_s() -> float:
    """Tope de espera de list_tools al arranque de los backends (ATLASGEO_LIST_TOOLS_WAIT_S, default 90)."""
    try:
        return max(0.0, float(os.getenv("ATLASGEO_LIST_TOOLS_WAIT_S", "").strip() or 90.0))
    except ValueError:
        return 90.0


INSTRUCTIONS = (
    "AtlasGeo AI Gateway — Orquestador de servidores MCP geoespaciales.\n"
    "Expone herramientas agregadas de los MCPs backend (qgis, spatialite, obsidian, ...).\n"
    "Cada llamada se enruta automáticamente al servidor que posee la herramienta.\n"
    "\n"
    "══════════════════════════════════════════════════════════════════════\n"
    "REGLA -1 — WORKSPACE PRIMERO (el gateway lo APLICA: sin workspace elegido rechaza las herramientas que usan archivos; las de consulta del cerebro y de lo existente "
    "—search_memory, read_memory, buscar_en_cerebro, find_tool_for_task, list_generated_scripts, list_skills, "
    "read_skill— NO lo necesitan):\n"
    "  Si el usuario solo pregunta qué sabe el cerebro o qué hay disponible, responde SIN pedir workspace. "
    "Si va a usar o guardar archivos, y el mensaje del usuario trae un token '/nombre' o '//nombre' (en cualquier parte del "
    "texto) que coincide con un workspace, llama workspace_select(name). Si no lo trae, pregunta al usuario qué "
    "workspace usar (lista con workspace_list) o si prefiere crear uno (workspace_create: nombre, zona UTM y carpeta "
    "opcional). NUNCA guardes archivos en la raíz del usuario ni fuera del workspace elegido.\n"
    "\n"
    "REGLA 0 — NO PROGRAMES SIN CONSULTAR (el gateway lo APLICA: execute_code, run_idl_code y "
    "validate_script se rechazan hasta que consultes lo existente):\n"
    "  a) find_tool_for_task(query) → ¿ya hay una herramienta?  b) list_skills / read_skill → ¿hay un "
    "procedimiento? (empieza por gis-metodo-de-trabajo-geoespacial)  c) list_generated_scripts(query) → "
    "¿hay un script validado? Si lo hay, ÚSALO (run_generated_script).  d) algoritmos nativos del software "
    "(search_geoprocessing_tools, search_envi_tasks, search_arcpy_tools).\n"
    "  Programar es el ÚLTIMO recurso: solo cuando, tras consultar, NO exista nada que resuelva la tarea.\n"
    "\n"
    "REGLA PRINCIPAL — MEMORY-FIRST (no negociable, aplica SIEMPRE):\n"
    "Nunca termines una tarea sin guardar lo aprendido. Al COMPLETAR cualquier "
    "requerimiento (haya ido bien o mal), tu ÚLTIMA acción antes de responder al "
    "usuario es SIEMPRE llamar a log_execution: fuentes usadas, parámetros, "
    "script/consulta exacta y, si aprendiste algo reutilizable (un patrón, un "
    "error evitado, una decisión de diseño), inclúyelo en memory_note para que "
    "quede en el CEREBRO de AtlasGeo y esté disponible en la próxima sesión. Esto NO "
    "es opcional ni depende de que el usuario lo pida — es la única forma en "
    "que AtlasGeo AI acumula conocimiento entre conversaciones. Al INICIAR un "
    "requerimiento, llama SIEMPRE read_memory (y search_memory/buscar_en_cerebro "
    "si la tarea se parece a algo ya resuelto antes) para no repetir errores ya "
    "documentados como nodos 'error' del cerebro.\n"
    "══════════════════════════════════════════════════════════════════════\n"
    "\n"
    "PROTOCOLO CHECK-FIRST (reusar ANTES de crear):\n"
    "1) Antes de escribir código o crear algo, REVISA qué herramientas ya tienes disponibles: "
    "usa list_components para ver el descubrimiento híbrido (Fase 4) de MCPs y skills con su "
    "origen ('builtin' de fábrica o 'user' del perfil ~/.atlasgeo), y list_tools / "
    "list_generated_scripts para el catálogo agregado del gateway.\n"
    "2) Dentro de cada MCP, usa sus propias herramientas de catálogo: para QGIS llama "
    "search_geoprocessing_tools y get_algorithm_details para localizar algoritmos ya instalados "
    "(run_processing); para spatialite usa list_tables/get_table_schema; para obsidian usa "
    "search_vault/list_vault_files. No inventes operaciones que ya existen.\n"
    "3) REUTILIZA las herramientas y scripts existentes siempre que cubran la tarea. CREAR un "
    "script nuevo (validate_script) es el ÚLTIMO recurso, solo cuando no exista ninguna "
    "herramienta o flujo que resuelva el requerimiento.\n"
    "4) Aplica este protocolo a TODOS los MCPs del gateway (qgis, spatialite, obsidian, postgis, "
    "graphify, executor), no solo a QGIS.\n"
    "\n"
    "PROTOCOLO DE VALIDACIÓN OBLIGATORIO (Sandbox):\n"
    "5) Todo script de código generado DEBE validarse con 'validate_script' ANTES de guardarse.\n"
    "6) Si el resultado tiene success=false, lee stderr/error, corrige el script y vuelve a "
    "llamar validate_script (máximo 3 intentos).\n"
    "7) Solo guarda el script usando validate_script con save=true cuando exit_code == 0.\n"
    "8) Revisa contract_warnings: incluye en la cabecera del script SCRIPT_ID, DESCRIPTION, "
    "INPUTS, OUTPUTS, DEPENDENCIES y EPSG_TARGET.\n"
    "9) Para código PyQGIS usa server='qgis' (se valida contra el entorno QGIS vivo).\n"
    "\n"
    "PROTOCOLO DE MEMORIA ENTRE SESIONES (cerebro de AtlasGeo: grafo de conocimiento):\n"
    "10) Al INICIAR un requerimiento, llama read_memory para recuperar contexto previo "
    "(últimas lecciones, errores, ejecuciones y scripts del cerebro).\n"
    "11) Tras COMPLETAR cualquier tarea, registra un resumen indexado con log_execution "
    "(lineage REGLA 3.1): fuentes, parámetros, script exacto y duración. Incluye memory_note "
    "cuando dejes una lección o contexto útil para el futuro.\n"
    "12) Para documentos externos (normas, PDFs, reportes) usa ingest_document: los convierte "
    "a Markdown local y los guardan como nodos del cerebro (documento + secciones). NUNCA envíes binarios "
    "pesados al contexto del LLM.\n"
    "13) El cerebro se crea solo al arrancar; cada log_execution, validate_script, "
    "ingest_document o instalación de una skill agrega nodos y enlaces en vivo (la WebUI los "
    "muestra creciendo en 3D). Obsidian ya NO es el almacén: solo puede conectarse como fuente externa opcional."
    "\n"
    "13b) TRAZABILIDAD: al terminar un análisis registra el trabajo con log_execution (fuentes, "
    "parámetros, script y resultado): queda como nodo job en el cerebro, sin redactar nada más.\n"
    "13c) Programar es el ÚLTIMO recurso: antes de escribir código llama find_tool_for_task "
    "(¿ya hay una tool?) y list_generated_scripts con query='palabras clave de la tarea'. Para "
    "EJECUTAR un script ya guardado usa run_generated_script(script_id): NO reenvíes su código "
    "(ahorra tokens); el catálogo incluye los scripts del cerebro BASE y del de aprendizaje. Si "
    "no existe y tienes que crearlo, valida con validate_script(save=true) para que quede "
    "registrado y se reutilice la próxima vez.\n"
    "\n"
    "PROTOCOLO DE BASES DE DATOS ESPACIALES (multi-BD, SpatiaLite/GeoPackage):\n"
    "14) Cuando un requerimiento implique bases de datos espaciales, llama PRIMERO "
    "spatial_db_list para ver las BDs registradas (spatial_dbs en atlasgeo_config.json) con sus "
    "tablas, capas vectoriales y SRID.\n"
    "15) Inspecciona con spatial_db_schema (db + table para columnas, o solo db para tablas y "
    "capas). Para consultas usa spatial_db_query; acepta NOMBRES registrados o rutas directas. "
    "Habilita funciones ST_* (ST_Intersects, ST_Buffer, ...) si mod_spatialite está disponible. "
    "En geometrías usa ST_AsGeoJSON(geom) o ST_AsText(geom) para salida legible.\n"
    "16) NUNCA ejecutes escrituras (INSERT/UPDATE/DELETE) directas sobre las BDs registradas "
    "sin confirmación del usuario; si el flujo lo exige, genera un script validado con "
    "validate_script (no spatial_db_query). Excepción explícita: spatial_db_create_index SÍ "
    "puede llamarse directamente (CREATE INDEX/IF NOT EXISTS, nunca toca datos, reversible) -- "
    "úsalo ANTES de consultas ST_Intersects/ST_Contains/etc. sobre tablas grandes si "
    "spatial_db_schema no muestra ya un índice espacial, si no cada predicado espacial hace un "
    "escaneo completo. spatial_db_extent da el bounding box de una capa (WKT + bbox) sin traer "
    "geometrías.\n"
    "17) NO hay una BD por defecto: la vía para analizar BDs espaciales es siempre la "
    "combinación de workspace_list / workspace_catalog (rutas de los proyectos) + spatial_db_* "
    "(consulta por ruta o nombre). Para cruzar varias BDs en una sola consulta (JOIN espacial "
    "entre capas de archivos distintos) usa el parámetro 'attach' de spatial_db_query en vez de "
    "traer cada tabla por separado al contexto del LLM -- mucho más barato en tokens.\n"
    "17b) Conexiones PostGIS (PostgreSQL/PostGIS remoto): se registran por NOMBRE en "
    "atlasgeo_config.json (postgis_conns) con atlasgeo add-postgis (CLI) o la Web UI "
    "(atlasgeo ui), NUNCA con el LLM. Al INICIAR un requerimiento que pueda implicar "
    "PostGIS llama PRIMERO postgis_conn_list: si no hay conexiones registradas, avisa al "
    "usuario de que las configure por CLI o Web UI y explica el comando. Cuando sí haya, "
    "usa postgis_conn_schema (conn + schema + table opcional) para inspeccionar y "
    "postgis_conn_query para consultas SELECT/WITH (habilita funciones ST_*). "
    "postgis_conn_list NO expone contraseñas. Escribe en la BD solo vía script validado "
    "con validate_script, nunca con postgis_conn_query.\n"
    "17b) MIGRAR una BD espacial (SpatiaLite/GeoPackage/PostGIS) a otro PostGIS, p. ej. Supabase: "
    "db_migrate(source, target) con NOMBRES registrados. Primero dry_run=true (plan), muestra el "
    "resumen y con la confirmacion del usuario repite con dry_run=false. La carga es en Python "
    "por lotes: NO leas filas ni las reescribas en INSERT. PostGIS es REQUISITO en el destino: si el plan "
    "trae postgis_en_destino=false pide confirmacion al usuario y repite con install_postgis=true. El destino y sus contrasenas los "
    "configura el usuario en la WebUI; si no hay destino, indicale la pestana Supabase. Si el usuario "
    "conecto Supabase en AtlasGeo veras herramientas supabase_* (empieza por supabase_status): estan limitadas a "
    "un proyecto y en solo lectura salvo permiso explicito; nunca pidas ni muestres el token.\n"
    "\n"
    "\n"
    "PROTOCOLO DE WORKSPACES (carpetas de proyecto cargadas por el usuario):\n"
    "18) El usuario carga sus carpetas de trabajo con atlasgeo add-workspace (CLI o UI web), "
    "NUNCA con el LLM (para no gastar tokens). Al INICIAR un requerimiento llama "
    "workspace_list para ver qué proyectos tiene cargados y cuáles están ACTIVOS.\n"
    "18b) Puede haber VARIOS workspaces activos (foco global). Pero este proceso/cliente tiene "
    "TU FOCO PROPIO (workspace_list te lo dice en 'foco'): suele venir del identificador "
    "ATLASGEO_WORKSPACE de tu config. Trabaja SOLO en tu foco a menos que el usuario nombre otro "
    "explícitamente: llama workspace_catalog SIN 'workspace' (usa tu foco por defecto). "
    "No abras catálogos ajenos a tu foco: gasta tokens y no es tu proyecto.\n"
"19) Para obtener las rutas concretas de los datos usa workspace_catalog (workspace "
    "opcional, category opcional): devuelve rutas ABSOLUTAS de BDs espaciales, vectores, "
    "rasters, proyectos QGIS y scripts. Usa esas rutas directamente en spatial_db_query, "
    "run_processing/search_geoprocessing_tools (QGIS) o validate_script; NO inventes rutas.\n"
    "20) spatial_db_list ya incluye las BDs encontradas dentro de los workspaces (prefijo "
    "nombre:nombre_archivo); puedes consultarlas con spatial_db_query usando la ruta del "
    "catálogo. workspace_refresh re-escanea un proyecto si cambiaron los archivos.\n"
    "\n"
    "RECARGA EN CALIENTE Y RUTAS FÍSICAS (no hace falta reiniciar AtlasGeo):\n"
    "21) Cuando el usuario agregue un skill, MCP o edite atlasgeo_config.json, usa atlasgeo_reload "
    "para re-sincronizar los backends del gateway SIN reiniciarlo: arranca los MCPs nuevos "
    "integrados que ya estén listos, detiene los deshabilitados y reconecta los que "
    "cambiaron. Las skills y las BDs espaciales/PostGIS/workspaces ya se releen solas en cada "
    "llamada (list_components, spatial_db_list, postgis_conn_list, workspace_list) y NO "
    "necesitan atlasgeo_reload. Tras atlasgeo_reload, abre una conversación nueva para que el "
    "cliente vuelva a listar las herramientas del gateway y vea las nuevas.\n"
    "22) Para saber DÓNDE están el perfil y el cerebro en disco, llama atlasgeo_get_paths "
    "(~/.atlasgeo, grafo BASE/APRENDIZAJE, generated_scripts, logs, graphify_out) y el cerebro "
    "de escritura según el modo. NO escribas archivos ahí: usa log_execution (lineage y "
    "lecciones) y validate_script (scripts), que alimentan el grafo.\n"
)


class GatewayFastMCP(FastMCP):
    """FastMCP de reenvío: list_tools/call_tool delegados al Router central.

    FastMCP conecta estos dos métodos al Server de bajo nivel en __init__
    (_setup_handlers), así que basta sobreescribirlos para hacer passthrough:
      - list_tools devuelve los schemas Tool originales de los backends.
      - call_tool reenvía al backend y devuelve su CallToolResult tal cual
        (el Server de bajo nivel pasa CallToolResult sin re-normalizar).
    """

    def __init__(
        self, router: Router, name: str = GATEWAY_NAME, instructions: str = INSTRUCTIONS
    ):
        self._router = router
        super().__init__(name=name, instructions=instructions)
        self._mcp_server.version = GATEWAY_VERSION
        self._sessions: "weakref.WeakSet[Any]" = weakref.WeakSet()
        getattr(router, "_on_change", []).append(self._schedule_list_changed)

    def _schedule_list_changed(self) -> None:
        """Avisa (tools/list_changed) a las sesiones abiertas de que el catalogo cambio, para que el
        cliente vuelva a listar y vea las tools de los backends que terminaron de conectar."""
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        for session in list(self._sessions):
            loop.create_task(self._send_list_changed(session))

    @staticmethod
    async def _send_list_changed(session: Any) -> None:
        try:
            await session.send_tool_list_changed()
        except Exception:  # noqa: BLE001 - sesion cerrada o cliente sin soporte: no es un error
            pass

    async def _note_client(self) -> None:
        """Registra UNA vez por sesion que cliente LLM esta conectado (clientInfo del initialize) para el Workflow.
        Nunca rompe una peticion: sin nombre disponible simplemente reintenta en la siguiente."""
        info = _session.current()
        if info is None or info.client:
            return
        try:
            name = str(self._mcp_server.request_context.session.client_params.clientInfo.name or "").strip()
        except Exception:  # noqa: BLE001 - sin contexto de peticion o cliente sin clientInfo
            return
        if not name:
            return
        info.client = name[:40]
        bus = getattr(self._router, "event_bus", None)
        if bus is not None:
            try:
                await bus.publish("client_seen", {"session": info.id, "client": info.client})
            except Exception:  # noqa: BLE001 - la telemetria nunca rompe una peticion
                pass

    async def list_tools(self) -> list[Tool]:
        await self._note_client()
        try:
            self._sessions.add(self._mcp_server.request_context.session)
        except Exception:  # noqa: BLE001 - sin contexto de peticion (tests): no hay a quien avisar
            pass
        # Un cliente que lista durante el arranque veria solo las tools locales y no volveria a listar.
        wait = getattr(self._router, "wait_backends_ready", None)
        if wait is not None and not await wait(_list_tools_wait_s()):
            _LOG.warning("[gateway] list_tools respondio antes de que terminaran de arrancar todos los backends")
        return self._router.list_tools()

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> Any:
        await self._note_client()
        result = await self._router.call_tool(name, arguments)
        if isinstance(result, CallToolResult):
            return result
        if isinstance(result, dict):
            content = result.get("content")
            return CallToolResult(
                content=content or [{"type": "text", "text": repr(result)}],
                structuredContent=result.get("structuredContent"),
                isError=bool(result.get("isError", False)),
            )
        return CallToolResult(
            content=[{"type": "text", "text": repr(result)}],
            isError=False,
        )
