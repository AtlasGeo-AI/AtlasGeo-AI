# ==============================================================================
# SCRIPT_ID: tool_registry_tests
# DESCRIPTION: Tools del toolbox AtlasGeo-AI: el registro las lee de sus fichas (sin la ficha o sin el codigo no
#   cuentan), las busca por palabras y el gateway las antepone en find_tool_for_task, las lista en
#   list_generated_scripts y desvia run_generated_script a su herramienta nativa.
# INPUTS: {}
# OUTPUTS: {"asserts": "tool_registry y su uso en el gateway"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest

from atlasgeo_ai.tools import tool_registry

CARD = {
    "tool_id": "atlasgeoai:area_poligonos", "name": "area_poligonos", "server": "qgis",
    "display_name": "Area de poligonos (ha)", "description": "Agrega el campo area_ha a una capa de poligonos.",
    "parameters": [{"name": "INPUT", "description": "Capa", "type": "source", "optional": False}],
    "outputs": [{"name": "OUTPUT", "description": "Salida", "type": "outputVector"}],
    "run_tool": "run_processing", "run_with": "run_processing(algorithm='atlasgeoai:area_poligonos', parameter={...})",
}


@pytest.fixture()
def perfil(tmp_path, monkeypatch):
    from atlasgeo_ai.brain import brain as brain_mod

    monkeypatch.setenv("ATLASGEO_HOME", str(tmp_path))
    brain_mod.clear_brain_cache()
    folder = tmp_path / "tools" / "qgis"
    folder.mkdir(parents=True)
    (folder / "area_poligonos.py").write_text("class A: pass\n", encoding="utf-8")
    (folder / "area_poligonos.json").write_text(json.dumps(CARD), encoding="utf-8")
    (folder / "sin_codigo.json").write_text(json.dumps({**CARD, "tool_id": "atlasgeoai:sin_codigo"}), encoding="utf-8")
    (folder / "rota.json").write_text("{no es json", encoding="utf-8")
    return tmp_path


def test_lee_solo_las_tools_instaladas(perfil):
    tools = tool_registry.iter_tools()
    assert [t["tool_id"] for t in tools] == ["atlasgeoai:area_poligonos"]
    assert tools[0]["path"].endswith("area_poligonos.py")
    assert tool_registry.find("area_poligonos")["tool_id"] == tool_registry.find("atlasgeoai:area_poligonos")["tool_id"]
    assert tool_registry.find("otra") is None
    assert tool_registry.iter_tools("arcgispro") == []


def test_busca_sin_acentos_y_por_raiz(perfil):
    assert [c["name"] for _, c in tool_registry.search("calcular el área de los polígonos")] == ["area_poligonos"]
    assert tool_registry.search("curvas de nivel") == []
    info = tool_registry.summary(CARD)
    assert info["run_tool"] == "run_processing" and info["parameters"][0]["name"] == "INPUT"


def test_el_gateway_la_responde_del_cerebro_lista_y_desvia_las_tools(perfil):
    from atlasgeo_ai.gateway import local_tools

    tool_registry.sync_brain()
    found = asyncio.run(local_tools._handle_find_tool({"query": "agrega el campo area_ha a una capa de poligonos"}))
    hit = json.loads(found["content"][0]["text"])["reutilizar"]
    assert hit["server"] == "qgis" and hit["ejecutar"] == CARD["run_with"] and hit["entradas"] == ["INPUT"]

    listing = asyncio.run(local_tools._handle_list_scripts({"query": "poligonos"}))
    data = json.loads(listing["content"][0]["text"])
    assert data[local_tools.ATLASGEO_TOOLS_KEY][0]["tool_id"] == "atlasgeoai:area_poligonos"

    sandbox = SimpleNamespace(default_timeout=60)
    res = asyncio.run(local_tools._handle_run_script(None, sandbox, None, {"script_id": "area_poligonos"}))
    assert res["isError"] is True and "run_processing(algorithm='atlasgeoai:area_poligonos'" in res["content"][0]["text"]


def test_quitar_una_tool_archiva_su_codigo(perfil):
    out = tool_registry.remove("atlasgeoai:area_poligonos")
    folder = perfil / "tools" / "qgis"
    assert out["removed"] == "atlasgeoai:area_poligonos" and tool_registry.find("area_poligonos") is None
    assert not (folder / "area_poligonos.py").exists() and not (folder / "area_poligonos.json").exists()
    assert (folder / "_versions").is_dir() and out["archived"].startswith(str(folder / "_versions"))
    assert "error" in tool_registry.remove("area_poligonos")


def test_comando_tools(perfil, capsys):
    from types import SimpleNamespace as NS

    from atlasgeo_ai.commands import tools_cmd

    tools_cmd.tools_list(NS(server=None))
    tools_cmd.tools_show(NS(nombre="area_poligonos", server="qgis"))
    out = capsys.readouterr().out
    assert "atlasgeoai:area_poligonos" in out and "INPUT: Capa [source]" in out
    tools_cmd.tools_remove(NS(nombre="area_poligonos", server=None, yes=True))
    assert tool_registry.iter_tools() == []
    with pytest.raises(SystemExit):
        tools_cmd.tools_show(NS(nombre="area_poligonos", server=None))


def test_una_palabra_suelta_no_antepone_una_tool_ajena(perfil):
    # "por" y "area" sueltas coincidian con la ficha: ahora hace falta la mitad de las palabras con contenido.
    assert tool_registry.search("resumen del vuelo de dron por camaras alineadas y su area") == []
    assert tool_registry.search("por para con los") == []                                  # solo palabras vacias


def test_regla_del_grupo_de_una_tool():
    assert tool_registry.group_problem(None) is None and tool_registry.group_problem("Hidrologia") is None
    for anidado in ("Hidrologia/Cuencas", "A>B", "A › B", "A|B"):
        assert "un solo nivel" in tool_registry.group_problem(anidado)
    assert "un nombre" in tool_registry.group_problem("   ")
    assert "40 caracteres" in tool_registry.group_problem("x" * 41)


# ---- cerebro: una referencia por tool, sin codigo ------------------------------------------------------------
def _nodo(nombre="area_poligonos", server="qgis"):
    from atlasgeo_ai.brain import get_brain, references

    return get_brain().write_store.get_node(references.node_id(server, nombre))


def test_guardar_quitar_y_sincronizar_la_referencia(perfil):
    assert tool_registry.remember("area_poligonos", "qgis") == "script:qgis_area_poligonos"
    nodo = _nodo()
    assert nodo["meta"]["run_with"] == CARD["run_with"] and nodo["meta"]["params"] == ["INPUT"]
    assert "class A" not in nodo["body"] and nodo["meta"]["tool_id"] == "atlasgeoai:area_poligonos"
    (perfil / "tools" / "qgis" / "area_poligonos.py").unlink()          # borrada por fuera de AtlasGeo
    assert tool_registry.sync_brain() == {"tools": 0, "missing": 1}
    assert _nodo()["meta"]["missing"] is True


def test_quitar_con_atlasgeo_borra_el_nodo(perfil):
    tool_registry.remember("area_poligonos", "qgis")
    tool_registry.remove("area_poligonos")
    assert _nodo() is None


def test_el_grupo_ordena_la_tool_dentro_de_la_caja(perfil):
    from atlasgeo_ai.brain import get_brain, references

    card = {**CARD, "group": "Vectores", "path": "x.py"}
    nid = references.register(tool_registry.brain_reference(card))
    grupo, caja = references.folder_id("qgis", "AtlasGeo-AI/Vectores"), references.folder_id("qgis", "AtlasGeo-AI")
    part_of = {(e["src"], e["dst"]) for e in get_brain().write_store.edges() if e["rel"] == "part_of"}
    assert {(nid, grupo), (grupo, caja), (caja, "mcp:qgis")} <= part_of


def test_ejecutar_la_tool_deja_su_linaje_y_su_fallo_queda_conectado_a_ella(perfil):
    from atlasgeo_ai.brain import get_brain, lineage

    tool_registry.remember("area_poligonos", "qgis")
    tool_registry.record_use("run_processing", {"algorithm": "atlasgeoai:area_poligonos",
                                                "parameter": {"INPUT": "a.gpkg", "OUTPUT": "b.gpkg"}}, duration_s=1.5)
    tool_registry.record_use("run_processing", {"algorithm": "native:buffer"})                     # no es de la caja
    tool_registry.record_use("run_arcpy_tool", {"toolbox": "analysis", "tool_name": "area_poligonos"})
    for _ in range(2):                                                  # el mismo fallo, dos veces: un solo nodo
        tool_registry.record_use("run_processing", {"algorithm": "atlasgeoai:area_poligonos"}, error="capa invalida")
    runs = [r for r in lineage.recent() if r["name"] == "area_poligonos"]
    assert [r["status"] for r in runs] == ["ok", "error", "error"]                  # solo las de la caja
    assert runs[0]["params"] == {"INPUT": "a.gpkg", "OUTPUT": "b.gpkg"} and runs[0]["duration_s"] == 1.5
    store = get_brain().write_store
    errors = store.nodes(type="error")
    assert len(errors) == 1 and "capa invalida" in errors[0]["summary"] and not store.nodes(type="job")
    assert {(e["src"], e["dst"]) for e in store.edges() if e["rel"] == "learned_from"} == {(errors[0]["id"], _nodo()["id"])}
    assert len(errors[0]["meta"]["history"]) == 2 and "occurrences" not in errors[0]["meta"]
    assert set(tool_registry.RUN_ARGS) == {"run_processing", "run_arcpy_tool", "run_metashape_tool", "run_rustgis_tool",
                                          "colab_run_script"}