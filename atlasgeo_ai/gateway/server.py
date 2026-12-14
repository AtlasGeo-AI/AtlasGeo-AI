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

from atlasgeo_ai import __version__
from atlasgeo_ai.gateway import lazy_catalog
from atlasgeo_ai.gateway import session as _session
from atlasgeo_ai.gateway.router import Router

_LOG = logging.getLogger(__name__)
GATEWAY_NAME = "atlasgeo-gateway"
GATEWAY_VERSION = __version__

def _list_tools_wait_s() -> float:
    """Tope de espera de list_tools al arranque de los backends (ATLASGEO_LIST_TOOLS_WAIT_S, default 90)."""
    try:
        return max(0.0, float(os.getenv("ATLASGEO_LIST_TOOLS_WAIT_S", "").strip() or 90.0))
    except ValueError:
        return 90.0


INSTRUCTIONS = (
    "AtlasGeo AI Gateway: orquesta MCPs geoespaciales; cada llamada se enruta al servidor dueño de la tool.\n"
    "\n"
    "1) WORKSPACE: antes de usar o guardar archivos hace falta uno (el gateway lo exige). Si el mensaje trae "
    "'/nombre' o '//nombre', workspace_select(name); si no, pregunta (workspace_list) o crea (workspace_create: "
    "nombre, zona UTM, carpeta opcional). Consultar el cerebro o lo existente no lo necesita. Trabaja solo en tu "
    "foco; workspace_catalog da rutas absolutas (no las inventes). Nunca guardes fuera del workspace. "
    "BIBLIOTECA GLOBAL: datos que el usuario comparte entre workspaces (rasters/DEM, nubes, fotos de dron, "
    "documentos); antes de descargar o pedir un dato búscalo con biblioteca_find (texto, tipo, bbox del AOI) o "
    "resolve_resource(nombre). Es de SOLO LECTURA: úsalo como entrada y guarda los productos en el workspace. "
    "WORKFLOWS: recetas del usuario (workflow_list/workflow_info); si hay una para el caso, úsala sin cambiarla "
    "(workflow_validate y workflow_run). CREAR o EDITAR un workflow se hace SIEMPRE EN VIVO, para que el usuario vea "
    "lo que haces: workflow_canvas action=open (si el editor de la WebUI no esta abierto, pidele que lo abra en "
    "Workflows y espera), begin, un update por cada caja que agregas, cambias o unes, validate y save solo cuando el "
    "usuario lo apruebe; nunca escribas el .atlas.json por fuera. workflow_save es solo para guardar algo que ya salió "
    "bien en el chat cuando el usuario no tiene el editor abierto. PROCESOS LARGOS: tras lanzarlos llama job_watch(job_id); si el workspace "
    "tiene modo vigilante, deja su comando en segundo plano y no consultes el job mientras. Ante un error sigue "
    "workspace_settings: errores=resolver -> corrige y retoma (from_step); errores=confirmar -> deja tu arreglo "
    "con job_confirmation(action='propose') y relanza solo cuando el usuario lo apruebe. "
    "Al empezar una sesión revisa job_events por si terminó algo mientras no estabas.\n"
    "2) REUTILIZA ANTES DE PROGRAMAR (el gateway lo exige para run_qgis_code, run_arcpy_code, run_idl_code, colab_run_code y validate_script), "
    "en este orden: (1) CEREBRO: find_tool_for_task; si responde `reutilizar` (una tool, script, analisis o workflow "
    "que ya existe) ejecutalo de frente con su `ejecutar` y sus `entradas`, sin buscar mas. (2) BUSQUEDA NATIVA del "
    "programa (search_geoprocessing_tools, search_arcpy_tools, search_envi_tasks, search_metashape_api, list_tables; "
    "en Earth Engine, gee_catalog/gee_search y las tools que find_tool_for_task da para importar con require). "
    "(3) ESCRIBIRLO, como ultimo recurso (guia de metodo: list_skills/read_skill, empieza por "
    "gis-metodo-de-trabajo-geoespacial). Si el dato vive en un servidor (SpatiaLite/GeoPackage, PostGIS, Supabase...), resuélvelo con "
    "SUS tools propias antes de ir a otro MCP (QGIS, ArcGIS) o de escribir código/archivos intermedios; si a esas "
    "tools les falta una capacidad, dilo y pregunta al usuario antes de cambiar de servidor. Python pesado (analisis "
    "espacial, estadistica, entrenar modelos) que no tiene tool: colab_run_code, en la maquina gratuita de Colab del "
    "usuario (CPU salvo que el permita GPU); sus graficos y mapas se ven en la pestaña Colab de la WebUI.\n"
    "3) SCRIPTS: valida con validate_script; si falla, corrige (máx. 3 intentos). Guarda (save=true) solo lo que se "
    "va a repetir y funcionó. En QGIS, ArcGIS Pro, Metashape y RustGIS se guarda como TOOL de la caja AtlasGeo-AI, "
    "con todo lo variable como parámetro y test_parameters (plantillas: atlasgeo_tool_template, "
    "atlasgeo_tool_template_arcgis, atlasgeo_tool_template_metashape y atlasgeo_tool_template_rustgis); el "
    "código suelto no se guarda. Otros servidores: el script se guarda SOLO si el usuario lo pide, en la carpeta de "
    "scripts de su Biblioteca (<carpeta>/<servidor>/; si no la eligió, pídele que la marque en Biblioteca), con "
    "cabecera obligatoria SCRIPT_ID, "
    "DESCRIPTION, INPUTS, OUTPUTS, DEPENDENCIES, EPSG_TARGET.\n"
    "4) MEMORIA: al iniciar, read_memory (y buscar_en_cerebro si se parece a algo previo). El gateway registra "
    "solo el linaje de cada tool, script, análisis o workflow guardado que se ejecuta, y sus fallos: no lo repitas. "
    "log_execution solo si la tarea dejó una lección o un error que recordar (memory_note corta, 1-3 frases, sin "
    "código; script_id o server dice de qué trata) o si el usuario pide dejar constancia de una tarea. "
    "Documentos externos: ingest_document (nunca binarios pesados al contexto).\n"
    "5) BASES ESPACIALES: spatial_db_list -> spatial_db_schema -> spatial_db_query (usa 'attach' para cruzar BDs; "
    "crea índice con spatial_db_create_index antes de ST_Intersects en tablas grandes). ANTES de intersectar, unir, "
    "disolver o hacer buffer: geometry_preflight sobre el SUBCONJUNTO que vas a usar (where; la tabla entera solo si el "
    "usuario lo pide): informa geometrías inválidas e índice espacial, no modifica nada; con inválidas usa "
    "ST_MakeValid dentro de la consulta sin tocar el original, y si falta el índice en una tabla grande propónlo y "
    "espera la confirmación. ESCRIBIR: SpatiaLite/GPKG con "
    "spatial_db_write, PostGIS con execute_write_query (MCP postgis, una sentencia por llamada); antes de escribir dile "
    "al usuario qué cambiarás. BORRAR o sobrescribir (DROP, DELETE aunque lleve WHERE, TRUNCATE, REPLACE, UPDATE sin WHERE, "
    "salida que ya existe) se rechaza hasta que el USUARIO confirme y repitas con confirm_destructive=true "
    "(QGIS: parameter.CONFIRM_DESTRUCTIVE=true); no uses native:postgisexecutesql para esquivarlo. PostGIS: "
    "postgis_conn_list primero; las conexiones las registra el usuario por CLI/WebUI, nunca tú. Las tools espaciales de "
    "PostGIS (spatial_buffer_search, find_nearest_neighbors, spatial_join, cluster_points_dbscan...) trabajan en el CRS de la "
    "capa (UTM 32618/32718, 4326...): el punto va en input_srid (4326 por defecto). Ver una tabla PostGIS en QGIS: "
    "load_postgis_layer. Migraciones: db_migrate (tables, where por tabla para filtrar filas, columns para elegir "
    "columnas: migra solo la parte pedida, sin crear copias intermedias; target = conexión PostGIS o ruta .gpkg (BD registrada o dentro de un workspace) para "
    "exportar) con dry_run=true, muestra el plan y repite con dry_run=false solo con la confirmación del usuario. "
    "Extensiones espaciales (raster, topología, 3D, rutas, H3): enable_extension (lista cerrada; muestra el plan y "
    "solo instala con confirm_install=true tras la confirmación del usuario; CREATE EXTENSION por SQL está bloqueado). "
    ".gdb: QGIS gdal:convertformat. supabase_* (si existen) son de solo lectura; nunca pidas ni muestres el token.\n"
    "6) RECARGA: atlasgeo_reload tras añadir MCPs o editar la config (luego abre una conversación nueva); skills, "
    "BDs y workspaces se releen solos. Rutas del perfil y cerebro: atlasgeo_get_paths. No escribas archivos en el "
    "cerebro: usa log_execution y validate_script.\n"
    "7) EXPORTACIONES GEE A DRIVE: siguen corriendo en Google tras terminar tu turno. Al lanzarlas, dile al usuario "
    "el task_id y que su estado se ve en la WebUI (Google Earth Engine > Exportaciones); no hagas sondeos "
    "repetidos con gee_task_status: consúltalo solo si te lo pide o para diagnosticar un fallo.\n"
    "8) UN RESULTADO FINAL POR ETAPA: si la tarea cruza varios softwares/MCPs (p. ej. GEE -> ENVI -> QGIS), de "
    "cada etapa se guarda en el workspace SOLO su resultado final, que es lo que recibe la siguiente. Los pasos "
    "intermedios de una etapa (reproyectar, recortar, índices parciales) no se escriben en el workspace: quedan "
    "temporales dentro del software y el usuario decide si los guarda. GEE: recorta al AOI dentro de GEE, "
    "ANTES de procesar y exportar (gee_run_code/gee_export con region=archivo del AOI, no bbox): no vuelvas a recortar en "
    "QGIS/ENVI. QGIS: deja OUTPUT vacío o 'TEMPORARY_OUTPUT' (la salida es el id de una capa temporal que pasas "
    "como INPUT al siguiente paso) y al final escribe los vectores finales con export_layers_to_gpkg, en UN solo "
    "GeoPackage. ArcGIS Pro: workspace 'memory' y al final export_layers_to_gpkg (mismo nombre y parámetros que en "
    "QGIS). RustGIS (lee y escribe .gpkg) y ENVI: objetos de la sesión; los vectores finales, a un solo .gpkg. "
    "GEE NO tiene temporales locales: todo el calculo (indices, umbrales, SAR, clases, vectorizado con "
    "reduceToVectors, areas) se queda DENTRO de Earth Engine (gee_run_code) y solo se DESCARGA el resultado final "
    "(un .tif o un vector); nunca bajes rasters intermedios para vectorizar o calcular en QGIS/ENVI: QGIS solo "
    "muestra/maqueta lo ya descargado. "
    "Nunca borres datos que "
    "trajo el usuario; si pide conservar todo, guárdalo."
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
        if lazy_catalog.is_lazy():
            instructions = f"{instructions}\n{lazy_catalog.LAZY_NOTICE}"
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
            _LOG.debug("sesion cerrada o cliente sin soporte: no es un error", exc_info=True)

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
                _LOG.debug("la telemetria nunca rompe una peticion", exc_info=True)

    async def list_tools(self) -> list[Tool]:
        await self._note_client()
        try:
            self._sessions.add(self._mcp_server.request_context.session)
        except Exception:  # noqa: BLE001 - sin contexto de peticion (tests): no hay a quien avisar
            _LOG.debug("sin contexto de peticion (tests): no hay a quien avisar", exc_info=True)
        # Un cliente que lista durante el arranque veria solo las tools locales y no volveria a listar.
        wait = getattr(self._router, "wait_backends_ready", None)
        if wait is not None and not await wait(_list_tools_wait_s()):
            _LOG.warning("[gateway] list_tools respondio antes de que terminaran de arrancar todos los backends")
        return lazy_catalog.filter_visible(self._router.list_tools())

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
