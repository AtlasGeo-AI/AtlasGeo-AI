"""Referencias de Earth Engine en el cerebro: un nodo por tool o analisis con su ruta, descripcion, PARAMS, salidas y las
tools que importa (nunca el codigo); se actualizan al guardar, mover, borrar y listar."""
from __future__ import annotations

import pytest

from atlasgeo_ai.brain import brain as brain_mod
from atlasgeo_ai.tools import gee_brain, gee_scripts_repo

TOOLS = "users/u/AtlasGeo-AI"
NUBES = """// AtlasGeo-AI: mascara de nubes por sensor (lo mantiene AtlasGeo; no lo edites aqui).
// Uso: var nubes = require('users/<usuario>/<repo>:preproceso/nubes');
exports.sentinel2 = 1;
"""
ANALISIS = """// Valores para el Code Editor (en AtlasGeo, AOI y PARAMS llegan solos y estas lineas no se usan).
// Dibuja tu area como `geometry` (o cambia AOI por tu capa) y ajusta PARAMS.
var AOI = (typeof AOI !== 'undefined') ? AOI : null;

// NDVI mensual de Sentinel-2 sin nubes sobre el area
var nubes = require('users/u/AtlasGeo-AI:preproceso/nubes');
var img = ee.Image(PARAMS.date_start ?? '2024-01-01');
var EXPORT = {ndvi: img, rgb: img};
"""


@pytest.fixture()
def cerebro(tmp_path, monkeypatch):
    monkeypatch.setenv("ATLASGEO_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(gee_scripts_repo, "code_editor_user", lambda: "users/u")
    brain_mod.clear_brain_cache()
    yield brain_mod.get_brain()
    brain_mod.clear_brain_cache()


def test_descripcion_sale_del_primer_comentario_propio():
    assert gee_brain.describe(NUBES) == "mascara de nubes por sensor"
    assert gee_brain.describe(ANALISIS) == "NDVI mensual de Sentinel-2 sin nubes sobre el area"
    assert gee_brain.describe("var x = 1;\n// tarde") == ""


def test_registrar_tool_y_analisis_enlazados_sin_codigo(cerebro):
    gee_brain.register("AtlasGeo-AI/preproceso/nubes", NUBES, tool=True, repo=TOOLS)
    gee_brain.register("Mios/Analisis/ndvi", ANALISIS, tool=False, repo="users/u/Mios")
    tool = cerebro.write_store.get_node(gee_brain.node_id("AtlasGeo-AI/preproceso/nubes"))
    analisis = cerebro.write_store.get_node(gee_brain.node_id("Mios/Analisis/ndvi"))
    assert tool["meta"]["kind"] == "tool" and "require('users/u/AtlasGeo-AI:preproceso/nubes')" in tool["body"]
    assert analisis["summary"] == "NDVI mensual de Sentinel-2 sin nubes sobre el area"
    assert analisis["meta"]["run_with"] == "gee_run_code(script_id='Mios/Analisis/ndvi', params=...)"
    assert "date_start" in analisis["body"] and "ndvi, rgb" in analisis["body"] and "exports" not in analisis["body"]
    assert any(e["src"] == analisis["id"] and e["dst"] == tool["id"] and e["rel"] == "uses"
               for e in cerebro.write_store.edges())
    assert cerebro.write_store.search("ndvi mensual sentinel")[0]["id"] == analisis["id"]


def test_listar_quita_lo_borrado_y_registra_lo_nuevo(cerebro):
    store = cerebro.write_store
    gee_brain.register("Mios/Analisis/ndvi", ANALISIS, tool=False)
    gee_brain.register("Mios/Pruebas/viejo", ANALISIS, tool=False)
    gee_brain.reconcile("Mios", ["Mios/Analisis/agua"], tools=False)
    assert store.get_node(gee_brain.node_id("Mios/Analisis/ndvi")) is None
    assert store.get_node(gee_brain.folder_id("Mios/Pruebas")) is None             # la carpeta vacia tambien sale
    assert store.get_node(gee_brain.folder_id("Mios")) is not None                # el repositorio sigue
    nuevo = store.get_node(gee_brain.node_id("Mios/Analisis/agua"))
    assert nuevo["meta"]["kind"] == "analisis" and nuevo["meta"]["missing"] is False


def test_repositorio_que_ya_no_existe_sale_del_cerebro(cerebro):
    gee_brain.register("Mios/Analisis/ndvi", ANALISIS, tool=False)
    gee_brain.register("Viejo/Analisis/agua", ANALISIS, tool=False)
    assert gee_brain.repo_labels() == {"Mios", "Viejo"}
    assert gee_brain.forget_repos_except({"Mios"}) == ["Viejo"]
    assert cerebro.write_store.get_node(gee_brain.node_id("Viejo/Analisis/agua")) is None
    assert gee_brain.repo_labels() == {"Mios"}


def test_la_corrida_va_al_linaje_y_su_fallo_al_cerebro(cerebro):
    from atlasgeo_ai.brain import lineage

    gee_brain.register("Mios/Analisis/ndvi", ANALISIS, tool=False)
    assert gee_brain.record_run("Mios/Analisis/ndvi", ok=True, params={"inicio": "2026-05-01", "code": "x"}) is None
    run = lineage.recent()[-1]
    assert run["params"] == {"inicio": "2026-05-01"} and run["server"] == "gee"         # el codigo nunca entra
    error = gee_brain.record_run("Mios/Analisis/ndvi", ok=False, error="banda swir1 no existe")
    assert cerebro.write_store.get_node(error)["type"] == "error" and not cerebro.write_store.nodes(type="job")
    assert gee_brain.record_run("Mios/Analisis/no_esta", ok=False, error="x") is None    # sin referencia: nada
    gee_brain.forget("Mios/Analisis/ndvi")
    assert cerebro.write_store.get_node(gee_brain.node_id("Mios/Analisis/ndvi")) is None


def _aristas(store, rel):
    return {(e["src"], e["dst"]) for e in store.edges() if e["rel"] == rel}


def test_arbol_gee_repositorio_carpeta_y_usa_solo_donde_hay_require(cerebro):
    store = cerebro.write_store
    gee_brain.register("AtlasGeo-AI/preproceso/nubes", NUBES, tool=True, repo=TOOLS)
    gee_brain.register("Mios/Analisis/ndvi", ANALISIS, tool=False, repo="users/u/Mios")
    tool, analisis = gee_brain.node_id("AtlasGeo-AI/preproceso/nubes"), gee_brain.node_id("Mios/Analisis/ndvi")
    grupo, repo_tools = gee_brain.folder_id("AtlasGeo-AI/preproceso"), gee_brain.folder_id("AtlasGeo-AI")
    carpeta, repo_mios = gee_brain.folder_id("Mios/Analisis"), gee_brain.folder_id("Mios")
    part_of = _aristas(store, "part_of")
    assert {(tool, grupo), (grupo, repo_tools), (repo_tools, "mcp:gee"),
            (analisis, carpeta), (carpeta, repo_mios), (repo_mios, "mcp:gee")} <= part_of
    assert not any(src in (tool, analisis) and dst == "mcp:gee" for src, dst in part_of)   # nada cuelga suelto de gee
    assert store.get_node(repo_tools)["meta"]["role"] == "tools" and store.get_node(repo_mios)["meta"]["role"] == "analisis"
    assert _aristas(store, "uses") == {(analisis, tool)}                 # los repositorios no se conectan entre si
    gee_brain.register("Mios/Analisis/ndvi", "// otro\nvar EXPORT = ee.Image(1);", tool=False)
    assert _aristas(store, "uses") == set()                              # ya no importa la tool: se quita el vinculo


def test_mover_de_carpeta_y_quitar_la_vacia(cerebro):
    store = cerebro.write_store
    gee_brain.register("Mios/Analisis/ndvi", ANALISIS, tool=False)
    gee_brain.forget("Mios/Analisis/ndvi")
    gee_brain.register("Mios/Indices/ndvi", ANALISIS, tool=False)
    assert store.get_node(gee_brain.folder_id("Mios/Analisis")) is None    # carpeta vacia: se quita
    assert store.get_node(gee_brain.folder_id("Mios")) is not None        # el repositorio se conserva
    gee_brain.register("Mios/suelto", ANALISIS, tool=False)               # en la raiz: cuelga del repositorio
    assert (gee_brain.node_id("Mios/suelto"), gee_brain.folder_id("Mios")) in _aristas(store, "part_of")


def test_quitar_una_arista_persiste_al_releer_el_cerebro(cerebro):
    gee_brain.register("AtlasGeo-AI/preproceso/nubes", NUBES, tool=True, repo=TOOLS)
    gee_brain.register("Mios/Analisis/ndvi", ANALISIS, tool=False)
    gee_brain.register("Mios/Analisis/ndvi", "// otro\nvar EXPORT = ee.Image(1);", tool=False)
    brain_mod.clear_brain_cache()
    assert _aristas(brain_mod.get_brain().write_store, "uses") == set()


def test_consulta_directa_un_solo_analisis_o_las_tools(cerebro):
    from atlasgeo_ai.brain import references

    gee_brain.register("AtlasGeo-AI/preproceso/nubes", NUBES, tool=True, repo=TOOLS)
    gee_brain.register("Mios/Analisis/ndvi", ANALISIS, tool=False)
    hit = references.lookup("haz un analisis ndvi mensual con sentinel-2 de octubre 2026")
    assert hit["ref"] == "Mios/Analisis/ndvi" and "gee_run_code" in hit["ejecutar"] and hit["salidas"] == ["ndvi", "rgb"]
    assert references.lookup("ndvi mensual con landsat 9") is None            # mismo indice, otro sensor: no es el mismo
    assert gee_brain.import_tools("ndvi mensual con landsat 9") == [
        {"tool": "AtlasGeo-AI/preproceso/nubes", "que_hace": "mascara de nubes por sensor",
         "importar": "require('users/u/AtlasGeo-AI:preproceso/nubes')"}]
    gee_brain.reconcile("Mios", [], tools=False)                              # borrado a mano: ya no se ofrece
    assert references.lookup("analisis ndvi mensual sentinel") is None


def test_find_tool_responde_directo_con_uno_solo_del_cerebro(monkeypatch):
    import asyncio
    import json as _json

    from atlasgeo_ai.gateway import local_tools as lt

    hit = {"ref": "Mios/Analisis/ndvi", "server": "gee", "kind": "analisis", "que_hace": "NDVI",
           "ejecutar": "gee_run_code(...)", "entradas": [], "salidas": ["ndvi"]}
    monkeypatch.setattr(lt.brain.references, "candidates", lambda q, server=None: {"reutilizar": hit, "parecidas": []})
    out = _json.loads(asyncio.run(lt._handle_find_tool({"query": "ndvi sentinel"}))["content"][0]["text"])
    assert out["reutilizar"]["ref"] == "Mios/Analisis/ndvi" and "matches" not in out
    tools = [{"tool": "AtlasGeo-AI/preproceso/nubes", "que_hace": "nubes", "importar": "require(...)"}]
    monkeypatch.setattr(lt.brain.references, "candidates", lambda q, server=None: {"reutilizar": None, "parecidas": []})
    monkeypatch.setattr(gee_brain, "import_tools", lambda q: tools)
    out = _json.loads(asyncio.run(lt._handle_find_tool({"query": "ndvi con landsat"}))["content"][0]["text"])
    assert out["tools_gee"]["tools"] == tools and "matches" in out and "No existe en el cerebro" in out["cerebro"]
    out = _json.loads(asyncio.run(lt._handle_find_tool({"query": "severidad de quema dnbr con sentinel-2"}))["content"][0]["text"])
    assert out["tools_gee"]["tools"] == tools                                # 'sentinel' se normaliza a 'senti': igual se reconoce
    out = _json.loads(asyncio.run(lt._handle_find_tool({"query": "buffer de 50 m a los rios"}))["content"][0]["text"])
    assert "tools_gee" not in out                                            # tarea que no es de GEE: sin ruido


def test_aviso_si_el_script_no_dice_que_hace():
    assert gee_brain.description_notice(ANALISIS) is None
    assert "primer comentario" in gee_brain.description_notice("var EXPORT = ee.Image(1);")
