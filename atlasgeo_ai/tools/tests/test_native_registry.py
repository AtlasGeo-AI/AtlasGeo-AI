"""Algoritmos nativos que se usan de verdad: se anotan solos, suben al cerebro tras PROMOTE_AFTER corridas que
funcionaron, se buscan en ingles y nunca compiten con las tools del usuario."""
from __future__ import annotations

import json

import pytest

from atlasgeo_ai.brain import brain as brain_mod
from atlasgeo_ai.brain import lineage, references
from atlasgeo_ai.tools import native_registry as nr

DISSOLVE = {"algorithm": "native:dissolve", "parameter": {"INPUT": "a.gpkg", "FIELD": ["x"], "OUTPUT": "b.gpkg"}}


@pytest.fixture()
def perfil(tmp_path, monkeypatch):
    monkeypatch.setenv("ATLASGEO_HOME", str(tmp_path))
    brain_mod.clear_brain_cache()
    yield brain_mod.get_brain().write_store
    brain_mod.clear_brain_cache()


def _run(times: int, call: str = "run_processing", args: dict | None = None, server: str = "qgis") -> str | None:
    out = None
    for _ in range(times):
        out = nr.record_call(server, call, args or DISSOLVE, duration_s=1.0)
    return out


def test_identifica_cada_programa_y_deja_fuera_la_caja_atlasgeo():
    assert nr.identify("run_processing", DISSOLVE) == ("native:dissolve",
                                                       "run_processing(algorithm='native:dissolve', parameter={...})")
    assert nr.identify("run_arcpy_tool", {"toolbox": "analysis", "tool_name": "PairwiseDissolve"})[0] == \
        "analysis.PairwiseDissolve"
    assert nr.identify("call_metashape_method", {"method": "buildDem"})[0] == "chunk.buildDem"
    assert nr.identify("run_processing", {"algorithm": "atlasgeoai:area"}) is None
    assert nr.identify("run_arcpy_tool", {"toolbox": "AtlasGeoAI", "tool_name": "area"}) is None
    assert nr.identify("load_layers", {"x": 1}) is None


def test_sube_al_cerebro_tras_las_corridas_que_funcionaron(perfil):
    assert _run(nr.PROMOTE_AFTER - 1) is None and not perfil.nodes(type="native")
    nr.record_call("qgis", "run_processing", DISSOLVE, error="capa invalida")       # un fallo no suma
    assert not perfil.nodes(type="native")
    nid = _run(1)
    node = perfil.get_node(nid)
    assert node["type"] == "native" and node["meta"]["params"] == ["FIELD", "INPUT", "OUTPUT"]
    assert "run_processing(algorithm='native:dissolve'" in node["meta"]["run_with"]
    assert [r["status"] for r in lineage.recent()].count("ok") == nr.PROMOTE_AFTER   # cada corrida, al linaje


def test_se_busca_en_ingles_y_no_compite_con_las_tools_del_usuario(perfil):
    nr.record_details("qgis", "get_algorithm_details", {"alg_id": "native:dissolve"},
                      {"id": "native:dissolve", "name": "Dissolve", "parameters": []})
    _run(nr.PROMOTE_AFTER)
    found = references.natives("dissolve")
    assert [n["ref"] for n in found] == ["native:dissolve"] and found[0]["que_hace"].startswith("Dissolve")
    assert references.natives("dissolve", server="arcgispro") == []
    assert references.candidates("dissolve")["reutilizar"] is None                 # no entra en reutilizar/parecidas
    assert references.candidates("dissolve")["parecidas"] == []


def test_sus_errores_quedan_conectados_a_el_y_se_puede_quitar(perfil):
    nid = _run(nr.PROMOTE_AFTER)
    nr.record_call("qgis", "run_processing", DISSOLVE, error="geometria invalida")
    error = perfil.nodes(type="error")[0]
    assert {(e["src"], e["dst"]) for e in perfil.edges() if e["rel"] == "learned_from"} == {(error["id"], nid)}
    assert nr.listing("qgis")[0]["en_cerebro"] is True
    assert nr.remove("qgis", "native:dissolve") and perfil.get_node(nid) is None and nr.listing() == []
    assert nr.remove("qgis", "native:dissolve") is False


def test_el_detalle_de_metashape_y_la_sugerencia_de_guardarlo_como_tool(perfil):
    args = {"method": "buildDem", "kwargs": {"source_data": "PointCloudData"}}
    nr.record_details("metashape", "get_metashape_api_details", {"name": "Chunk.buildDem"},
                      {"name": "Chunk.buildDem", "description": "Generate elevation model for the chunk."})
    _run(nr.SUGGEST_TOOL_AFTER, "call_metashape_method", args, "metashape")
    found = references.natives("build dem elevation")
    assert found[0]["ref"] == "chunk.buildDem" and "elevation" in found[0]["que_hace"]
    assert found[0]["frecuente"] is True
    assert json.loads(nr.usage_path().read_text(encoding="utf-8"))["runs"]["metashape|chunk.builddem"]["ok"] == \
        nr.SUGGEST_TOOL_AFTER


def test_find_tool_devuelve_los_nativos_con_el_termino_en_ingles(perfil):
    import asyncio

    from atlasgeo_ai.gateway import local_tools

    _run(nr.SUGGEST_TOOL_AFTER)

    def find(args: dict) -> dict:
        return json.loads(asyncio.run(local_tools._handle_find_tool(args))["content"][0]["text"])

    out = find({"query": "unir poligonos por un campo", "nativo": "dissolve", "programa": "qgis"})
    item = out["nativos"]["items"][0]
    assert item["ref"] == "native:dissolve" and "sugerencia" in item and "note" not in out
    assert "nativos" not in find({"query": "unir poligonos por un campo"})          # sin `nativo`: no se buscan


def test_el_router_anota_y_al_subir_pide_el_detalle_en_segundo_plano(perfil):
    import asyncio
    import logging

    from atlasgeo_ai.gateway.router import Router

    ok = {"isError": False, "content": [{"type": "text", "text": "{}"}]}
    details = {"id": "native:dissolve", "name": "Dissolve",
               "parameters": [{"name": "INPUT", "description": "Input layer"},
                              {"name": "FIELD", "description": "Dissolve field(s)"}]}
    asked = []

    class Cliente:
        name = "qgis"

        async def call_tool(self, tool, arguments):
            asked.append((tool, arguments))
            return {"isError": False, "content": [{"type": "text", "text": json.dumps(details)}]}

    async def correr():
        router = Router(logging.getLogger("test"))
        for _ in range(nr.PROMOTE_AFTER + 1):
            await router._remember_native(Cliente(), "run_processing", DISSOLVE, ok, 0.1)
        await router._remember_native(Cliente(), "load_layers", {}, ok, 0.1)       # no es nativa: nada
        await asyncio.gather(*router._background)

    asyncio.run(correr())
    assert asked == [("get_algorithm_details", {"alg_id": "native:dissolve"})]     # una sola vez: ya quedo descrito
    node = perfil.get_node(references.node_id("qgis", "native:dissolve", references.NATIVE_KIND))
    assert node["summary"].startswith("Dissolve") and "FIELD (Dissolve field(s))" in node["body"]
    assert len(nr.listing()) == 1


def test_el_detalle_se_pide_con_el_nombre_que_entiende_cada_programa(perfil):
    _run(nr.PROMOTE_AFTER, "call_metashape_method", {"method": "buildDem", "object_path": "point_cloud"}, "metashape")
    assert nr.details_request("metashape", "call_metashape_method", {"method": "buildDem",
                                                                      "object_path": "point_cloud"}) ==         ("get_metashape_api_details", {"name": "PointCloud.buildDem"})
    arcpy = {"toolbox": "analysis", "tool_name": "PairwiseDissolve"}
    _run(nr.PROMOTE_AFTER, "run_arcpy_tool", arcpy, "arcgispro")
    assert nr.details_request("arcgispro", "run_arcpy_tool", arcpy) ==         ("get_arcpy_tool_details", {"toolbox": "analysis", "tool_name": "PairwiseDissolve"})
    payload = {"status": "ok", "result": {"name": "analysis.PairwiseDissolve", "description": "Aggregates features.",
                                          "parameters": [{"name": "dissolve_field", "description": "The fields."}]}}
    nid = nr.record_details("arcgispro", "get_arcpy_tool_details", arcpy, payload)
    assert perfil.get_node(nid)["summary"].startswith("analysis.PairwiseDissolve: Aggregates features.")
    assert nr.details_request("qgis", "run_processing", DISSOLVE) is None           # aun no esta en el cerebro


def test_errores_distintos_con_la_misma_envoltura_van_a_nodos_distintos(perfil):
    _run(nr.PROMOTE_AFTER)
    wrap = "Error executing tool run_processing: Processing error: "
    for detail in ("Could not load source layer for INPUT", "Invalid geometry in feature 12", "Invalid geometry in feature 12"):
        nr.record_call("qgis", "run_processing", DISSOLVE, error=wrap + detail)
    titles = sorted(n["title"] for n in perfil.nodes(type="error"))
    assert len(titles) == 2 and all("Error executing" not in t for t in titles)
    assert any("Could not load source layer" in t for t in titles)


def test_un_archivo_de_uso_corrupto_se_aparta_y_no_se_pierde(perfil):
    """Antes, un native_usage.json ilegible se sobrescribia en la siguiente corrida y se perdian todos los contadores."""
    path = nr.usage_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('{"counts": {"qgis::native:buffer": 7', encoding="utf-8")   # cortado
    assert nr._read() == {}
    copies = list(path.parent.glob(path.name + ".corrupt*"))
    assert copies and 'native:buffer": 7' in copies[0].read_text(encoding="utf-8")

def test_misma_herramienta_en_otra_caja_no_es_el_mismo_algoritmo(perfil):
    """Solo en Metashape se compara por el metodo: en ArcGIS Pro analysis.Buffer y otra.Buffer son distintos."""
    _run(nr.PROMOTE_AFTER, "run_arcpy_tool", {"toolbox": "analysis", "tool_name": "Buffer", "params": {}}, "arcgispro")
    otra = {"toolbox": "otra", "tool_name": "Buffer"}
    assert nr.record_details("arcgispro", "get_arcpy_tool_details", otra,
                             {"name": "Buffer", "description": "Otra herramienta."}) is None
