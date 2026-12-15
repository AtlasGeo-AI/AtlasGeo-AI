"""Referencias de lo reutilizable en el cerebro, iguales para todos los servidores: un nodo por tool, script,
analisis o workflow con su ficha (nunca el codigo), su arbol, su ciclo de vida y la consulta directa de uno solo."""
from __future__ import annotations

import pytest

from atlasgeo_ai.brain import brain as brain_mod
from atlasgeo_ai.brain import references as refs
from atlasgeo_ai.brain.references import Folder, Reference


@pytest.fixture()
def cerebro(tmp_path, monkeypatch):
    monkeypatch.setenv("ATLASGEO_HOME", str(tmp_path / "home"))
    brain_mod.clear_brain_cache()
    yield brain_mod.get_brain()
    brain_mod.clear_brain_cache()


def _tool(server: str, name: str = "area_por_clase", summary: str = "Area por clase de cobertura", **kw) -> Reference:
    return Reference(server=server, ref=name, kind="tool", summary=summary, run_with=f"run_{server}('{name}')",
                     params=("INPUT", "CLASS_FIELD"), outputs=("OUTPUT",), keywords=("area", "clase"), **kw)


def _aristas(store, rel):
    return {(e["src"], e["dst"]) for e in store.edges() if e["rel"] == rel}


def test_el_mismo_nombre_en_dos_programas_son_dos_nodos(cerebro):
    qgis, arcgis = refs.register(_tool("qgis")), refs.register(_tool("arcgispro"))
    assert qgis != arcgis
    store = cerebro.write_store
    assert store.get_node(qgis)["meta"]["run_with"] == "run_qgis('area_por_clase')"
    assert store.get_node(arcgis)["meta"]["server"] == "arcgispro"
    assert {(qgis, "mcp:qgis"), (arcgis, "mcp:arcgispro")} <= _aristas(store, "part_of")


def test_la_ficha_no_lleva_codigo_y_dice_como_ejecutarlo(cerebro):
    node = cerebro.write_store.get_node(refs.register(_tool("qgis")))
    assert "INPUT, CLASS_FIELD" in node["body"] and "`run_qgis('area_por_clase')`" in node["body"]
    assert "```" not in node["body"] and node["tags"] == sorted({"qgis", "tool", "area", "clase"})


def test_reregistrar_reemplaza_etiquetas_y_no_las_acumula(cerebro):
    refs.register(_tool("qgis"))
    nid = refs.register(Reference(server="qgis", ref="area_por_clase", kind="tool", summary="x", run_with="r",
                                  keywords=("superficie",)))
    assert cerebro.write_store.get_node(nid)["tags"] == ["qgis", "superficie", "tool"]


def test_arbol_de_workflows_sin_mcp_y_un_nodo_por_flujo(cerebro):
    raiz, sub = Folder("workflows", "workflows", keep=True), Folder("workflows/metashape", "metashape")
    nid = refs.register(Reference(server="workflows", ref="dem_ortofoto", kind="workflow", summary="DEM y ortofoto",
                                  run_with="workflow_run(nombre='dem_ortofoto')", folders=(raiz, sub),
                                  under_mcp=False))
    store = cerebro.write_store
    assert nid == "workflow:dem_ortofoto" and store.get_node(nid)["type"] == "workflow"
    raiz_id, sub_id = refs.folder_id("workflows", "workflows"), refs.folder_id("workflows", "workflows/metashape")
    assert _aristas(store, "part_of") == {(nid, sub_id), (sub_id, raiz_id)}
    refs.forget("workflows", "dem_ortofoto", "workflow")
    assert store.get_node(sub_id) is None and store.get_node(raiz_id) is not None   # la raiz se conserva


def test_mover_de_carpeta_quita_la_vacia_en_cadena(cerebro):
    store = cerebro.write_store
    a, b = Folder("caja", "caja", keep=True), Folder("caja/vectores", "vectores")
    refs.register(_tool("qgis", folders=(a, b)))
    refs.register(_tool("qgis", folders=(a, Folder("caja/raster", "raster"))))
    assert store.get_node(refs.folder_id("qgis", "caja/vectores")) is None
    assert store.get_node(refs.folder_id("qgis", "caja/raster")) is not None


def test_usa_solo_lo_registrado_del_mismo_servidor(cerebro):
    base = refs.register(_tool("gee", "nubes", "mascara de nubes"))
    nid = refs.register(_tool("gee", "ndvi", "ndvi mensual", uses=("nubes", "no_existe")))
    assert _aristas(cerebro.write_store, "uses") == {(nid, base)}
    refs.register(_tool("gee", "ndvi", "ndvi mensual"))
    assert _aristas(cerebro.write_store, "uses") == set()


def test_reconciliar_quita_lo_borrado_y_devuelve_lo_nuevo(cerebro):
    nid = refs.register(_tool("qgis"))
    assert refs.reconcile("qgis", ["otra"]) == (["otra"], ["area_por_clase"])
    assert cerebro.write_store.get_node(nid) is None                          # D11: sale, no queda `missing`
    assert refs.lookup("area por clase de cobertura") is None
    assert refs.reconcile("qgis", ["area_por_clase"]) == (["area_por_clase"], [])   # reaparece: se registra de nuevo


def test_lo_aprendido_de_lo_borrado_queda_en_su_programa(cerebro):
    nid = refs.register(_tool("qgis"))
    error = refs.record_run("qgis", "area_por_clase", ok=False, error="capa sin CRS")
    refs.reconcile("qgis", [])
    store = cerebro.write_store
    assert store.get_node(nid) is None and store.get_node(error) is not None
    assert ("learned_from", "mcp:qgis") in {(e["rel"], e["dst"]) for e in store.edges() if e["src"] == error}


def test_una_marca_missing_vieja_se_limpia_si_reaparece(cerebro):
    nid = refs.register(_tool("qgis"))
    node = cerebro.write_store.get_node(nid)
    cerebro.write_store.upsert_node(type=node["type"], title=node["title"], node_id=nid, meta={"missing": True})
    refs.reconcile("qgis", ["area_por_clase"])
    assert cerebro.write_store.get_node(nid)["meta"]["missing"] is False


def test_consulta_devuelve_uno_solo_el_mas_usado_en_empate(cerebro):
    refs.register(_tool("qgis"))
    refs.register(_tool("arcgispro"))
    refs.record_run("arcgispro", "area_por_clase", ok=True)
    hit = refs.lookup("calcula el area por clase de cobertura de mi capa")
    assert hit["server"] == "arcgispro" and hit["ejecutar"] == "run_arcgispro('area_por_clase')"
    assert hit["entradas"] == ["INPUT", "CLASS_FIELD"]
    assert refs.lookup("area por clase", server="qgis")["server"] == "qgis"
    assert refs.lookup("buffer de 50 m a los rios") is None


def test_lo_que_se_importa_no_responde_una_tarea(cerebro):
    refs.register(Reference(server="gee", ref="nubes", kind="tool", summary="mascara de nubes por sensor",
                            run_with="require('x')", runnable=False))
    assert refs.lookup("mascara de nubes por sensor") is None
    assert [n["meta"]["ref"] for n in refs.related("nubes", server="gee", kind="tool", limit=5)] == ["nubes"]


def test_el_nodo_guarda_la_primera_frase_y_la_ficha_el_texto_completo(cerebro):
    largo = ("Para un campo numerico calcula el porcentaje de cada elemento sobre el total. Agrega los campos "
             "porcentaje y ranking a una copia de la capa.")
    node = cerebro.write_store.get_node(refs.register(_tool("qgis", summary=largo)))
    assert node["summary"] == "Para un campo numerico calcula el porcentaje de cada elemento sobre el total."
    assert "ranking a una copia" in node["body"]                            # la busqueda sigue viendo todo
    frase = "palabra " * 40
    corta = refs.short_summary(frase)
    assert len(corta) <= refs.SUMMARY_MAX and corta.endswith("palabra...")


def test_aviso_si_falta_la_descripcion():
    assert refs.description_notice("Calcula el NDVI", "x") is None
    assert "Sin descripcion" in refs.description_notice("  ", "linea `# DESCRIPTION:`")


def test_la_consulta_encuentra_palabras_que_solo_estan_en_el_nombre(cerebro):
    refs.register(_tool("qgis", "densidad_por_km2", "Densidad de un campo numerico por kilometro cuadrado"))
    assert refs.lookup("densidad por km2")["ref"] == "densidad_por_km2"


def test_reutilizar_y_hasta_cinco_parecidas_sobre_el_piso(cerebro):
    refs.register(_tool("qgis", "densidad_por_km2", "Densidad de un campo numerico por kilometro cuadrado"))
    refs.register(_tool("qgis", "ranking_por_campo", "Ranking de los elementos por un campo numerico"))
    refs.register(_tool("qgis", "centroides", "Centroide de cada entidad"))
    found = refs.candidates("densidad de un campo numerico")
    assert found["reutilizar"]["ref"] == "densidad_por_km2"
    assert [p["ref"] for p in found["parecidas"]] == ["ranking_por_campo"]           # comparte 'campo numerico'
    assert found["parecidas"][0]["relacion"] == "67%" and "ejecutar" in found["parecidas"][0]
    vacio = refs.candidates("buffer de una capa de rios")
    assert vacio == {"reutilizar": None, "parecidas": []}                           # nada sobre el piso: nada


def test_filtrar_por_programa(cerebro):
    refs.register(_tool("arcgispro", "area_hectareas", "Area en hectareas de cada poligono"))
    assert refs.candidates("hectareas de cada poligono", server="qgis")["reutilizar"] is None
    assert refs.candidates("hectareas de cada poligono", server="arcgispro")["reutilizar"]["server"] == "arcgispro"
