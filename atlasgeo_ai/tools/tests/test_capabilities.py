# ==============================================================================
# SCRIPT_ID: tools_capabilities_tests
# DESCRIPTION: Tests del catalogo de capacidades (F4): descubrimiento de tools
#   por AST, busqueda tarea->tool, cobertura y, sobre todo, el invariante de que
#   ninguna entrada del catalogo apunta a una tool que ya no existe (si se
#   renombra una tool, este test falla en vez de degradarse en silencio).
# INPUTS: {}
# OUTPUTS: {"asserts": "cobertura de atlasgeo_ai.tools.capabilities"}
# DEPENDENCIES: [pytest, tools.capabilities]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from atlasgeo_ai.tools import capabilities as cap  # noqa: E402

SOURCE = '''
mcp = object()

@mcp.tool()
async def hace_algo(x): ...

@server.tool
def otra(): ...

def no_es_tool(): ...
'''


def test_tools_in_source_lee_decoradores():
    assert sorted(cap._tools_in_source(SOURCE)) == ["hace_algo", "otra"]
    assert cap._tools_in_source("def broken(:") == []


def test_discover_tools_ve_los_mcp_reales():
    tools = cap.discover_tools()
    assert {"qgis", "lidar", "remote_sensing", "postgis", "arcgispro", "odm"} <= set(tools)
    assert "canopy_height_model" in tools["lidar"] and "clip_points" in tools["lidar"]
    assert {"search_stac", "download_assets", "download_scene", "clip_raster", "merge_rasters"} <= set(tools["remote_sensing"])
    assert not {"compute_spectral_index", "compute_index", "change_detection"} & set(tools["remote_sensing"])
    assert "run_processing" in tools["qgis"]


def test_catalogo_no_apunta_a_tools_inexistentes():
    tools = cap.discover_tools()
    rotas = [
        f"{e['mcp']}.{e['tool']}" for e in cap.all_entries(tools)
        if e["mcp"] and e["tool"] and e["status"] != "available"
    ]
    assert rotas == [], f"entradas del catálogo con tool que no existe: {rotas}"
    # y los gaps declarados no llevan mcp/tool
    assert all(e["mcp"] is None for e in cap.all_entries(tools) if e["status"] == "gap")


def test_find_tool_for_task():
    top = cap.find_tool_for_task("calcular el indice ndvi")[0]
    assert (top["mcp"], top["tool"]) == ("qgis", "run_processing") and "rastercalculator" in top["hint"]
    top = cap.find_tool_for_task("recortar la nube de puntos lidar")[0]
    assert top["tool"] == "clip_points"
    top = cap.find_tool_for_task("hacer un buffer")[0]
    assert top["tool"] == "run_processing" and "native:buffer" in top["hint"]
    assert cap.find_tool_for_task("") == []
    assert cap.find_tool_for_task("zzzz qqqq") == []


def test_gap_se_reporta_como_gap():
    res = cap.find_tool_for_task("correccion atmosferica dos1 sen2cor l1c")
    assert any(m["status"] == "gap" for m in res)


def test_coverage_report():
    rep = cap.coverage_report()
    assert rep["total_tasks"] == sum(d["total"] for d in rep["by_domain"].values())
    assert 0 < rep["coverage_pct"] <= 100
    assert rep["gaps"] and all(g["status"] == "gap" for g in rep["gaps"])


def test_tool_mcp_find_tool_for_task():
    from atlasgeo_ai.gateway import local_tools

    res = asyncio.run(local_tools._handle_find_tool({"query": "cambios entre dos fechas deforestacion"}))
    data = json.loads(res["content"][0]["text"])
    assert data["matches"][0]["tool"] == "run_processing" and "rastercalculator" in data["matches"][0]["hint"]
    gap = asyncio.run(local_tools._handle_find_tool({"query": "importar shapefile a base de datos"}))
    assert "gap" in json.loads(gap["content"][0]["text"]).get("note", "")


def test_el_plugin_de_qgis_se_instala_tambien_en_el_perfil_de_qgis4(tmp_path, monkeypatch):
    """QGIS 4 usa QGIS4/profiles; antes solo se cubria QGIS3 y el plugin de QGIS4 quedaba obsoleto."""
    from atlasgeo_ai.tools import installer

    for major in ("QGIS3", "QGIS4"):
        (tmp_path / "QGIS" / major / "profiles" / "default").mkdir(parents=True)
    monkeypatch.setenv("APPDATA", str(tmp_path))
    monkeypatch.setattr(installer, "_is_win", lambda: True)
    dirs = installer._detect_qgis_profile_dirs()
    assert {d.parent.parent.name for d in dirs} == {"QGIS3", "QGIS4"}
