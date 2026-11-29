# ==============================================================================
# SCRIPT_ID: qgis_server_registry_tests
# DESCRIPTION: El servidor ensamblado registra sus herramientas con descripcion.
# INPUTS: {}
# OUTPUTS: {"asserts": "comportamiento del MCP de QGIS"}
# DEPENDENCIES: [pytest, mcp]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

from qgis_testkit import Q, run

def test_las_tools_conservan_su_descripcion():
    """Regresion: un import antes del docstring dejaba run_qgis_code sin descripcion MCP."""
    tools = {t.name: t for t in run(Q.server.mcp.list_tools())}
    for name in ("run_qgis_code", "run_processing", "remove_layer", "delete_file"):
        assert name in tools and (tools[name].description or "").strip(), name
