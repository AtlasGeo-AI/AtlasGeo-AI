"""
AtlasGeo AI Gateway — Orquestador y enrutador central de servidores MCP.

Arquitectura:
    LLM client (opencode/claude)  →  gateway (este paquete)  →  MCPs backend (qgis, postgis, lidar, ...)

El gateway es un servidor MCP stdio. Lanza cada backend MCP como subproceso
(`asyncio.create_subprocess_exec`), se conecta a ellos con el cliente stdio
unificado, agrega su catálogo de herramientas vía `list_tools()` y enruta cada
llamada entrante al servidor que corresponde mediante una tabla de mapeo interna.
"""

from atlasgeo_ai import __version__  # noqa: F401 - una sola version: la del paquete
