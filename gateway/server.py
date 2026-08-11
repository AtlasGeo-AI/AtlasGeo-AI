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

from typing import Any

from mcp.server.fastmcp import FastMCP
from mcp.types import CallToolResult, Tool

from gateway.router import Router

GATEWAY_NAME = "atlas-gateway"
GATEWAY_VERSION = "0.1.0"

INSTRUCTIONS = (
    "AtlasAI Gateway — Orquestador de servidores MCP geoespaciales.\n"
    "Expone herramientas agregadas de los MCPs backend (qgis, spatialite, obsidian, ...).\n"
    "Cada llamada se enruta automáticamente al servidor que posee la herramienta.\n"
    "\n"
    "PROTOCOLO CHECK-FIRST (reusar ANTES de crear):\n"
    "1) Antes de escribir código o crear algo, REVISA qué herramientas ya tienes disponibles: "
    "usa list_tools / list_generated_scripts para ver el catálogo agregado del gateway.\n"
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
    "PROTOCOLO DE MEMORIA ENTRE SESIONES (Obsidian, Fase 3):\n"
    "10) Al INICIAR un requerimiento, llama read_memory para recuperar contexto previo "
    "(lecciones de AtlasAI/Memoria/ y ejecuciones de AtlasAI/Logs/).\n"
    "11) Tras COMPLETAR cualquier tarea, registra un resumen indexado con log_execution "
    "(lineage REGLA 3.1): fuentes, parámetros, script exacto y duración. Incluye memory_note "
    "cuando dejes una lección o contexto útil para el futuro.\n"
    "12) Para documentos externos (normas, PDFs, reportes) usa ingest_document: los convierte "
    "a Markdown local y los parte en notas pequeñas en Atlas/docs/. NUNCA envíes binarios "
    "pesados al contexto del LLM.\n"
    "13) La estructura del vault (AtlasAI/{Logs,Scripts,Memoria} y Atlas/docs/) se asegura "
    "automáticamente al arrancar; ensure_vault_structure solo se usa para verificarla."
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

    async def list_tools(self) -> list[Tool]:
        return self._router.list_tools()

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> Any:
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
