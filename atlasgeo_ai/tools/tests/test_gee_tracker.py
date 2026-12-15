"""Rastreo automatico de los repositorios del Code Editor: lo que se sube a mano o trae un colega llega al cerebro con
descripcion y palabras clave (del usuario o deducidas del codigo), sin LLM; los repositorios seguidos son solo lectura."""
from __future__ import annotations

import pytest

from atlasgeo_ai.brain import brain as brain_mod
from atlasgeo_ai.brain import references
from atlasgeo_ai.tools import gee_brain, gee_keywords, gee_refs, gee_tracker
from atlasgeo_ai.tools import gee_scripts_repo as sr

TOOLS, MIOS, COLEGA = "users/u/AtlasGeo-AI", "users/u/Mios", "users/colega/Compartido"
CLASIFICACION = """// Clasificacion supervisada de cobertura
// tags: clasificacion, cobertura, uso de suelo
var s2 = ee.ImageCollection('COPERNICUS/S2_SR_HARMONIZED').median();
var rf = ee.Classifier.smileRandomForest(100).train(muestras, 'clase', ['B4', 'B8']);
var EXPORT = {clases: s2.classify(rf)};
"""
SIN_DESCRIPCION = """var col = ee.ImageCollection('LANDSAT/LC08/C02/T1_L2');
var ndvi = col.median().normalizedDifference(['SR_B5', 'SR_B4']).rename('ndvi');
var EXPORT = ndvi.gt(0.4).selfMask().reduceToVectors({geometry: AOI, scale: 30});
"""
TOOL_COLEGA = """// Indice de quema por escena
exports.nbr = function (img) { return img.normalizedDifference(['nir', 'swir2']).rename('nbr'); };
"""


def test_palabras_clave_del_usuario_primero_y_luego_del_codigo():
    assert gee_keywords.user_tags(CLASIFICACION) == ["clasificacion", "cobertura", "uso de suelo"]
    words = gee_keywords.keywords(SIN_DESCRIPCION)
    assert {"landsat-8", "ndvi", "vectorizar", "mediana compuesto"} <= set(words)
    assert gee_keywords.keywords(CLASIFICACION)[:3] == ["clasificacion", "cobertura", "uso de suelo"]
    assert "clasificacion supervisada random forest" in gee_keywords.keywords(CLASIFICACION)
    assert "quema incendio severidad" in gee_keywords.from_code(TOOL_COLEGA)          # el indice trae su tema


@pytest.fixture()
def repos(tmp_path, monkeypatch):
    monkeypatch.setenv("ATLASGEO_HOME", str(tmp_path / "home"))
    brain_mod.clear_brain_cache()
    files = {TOOLS: {}, MIOS: {"Analisis/clasificacion": CLASIFICACION}, COLEGA: {"indices/nbr": TOOL_COLEGA}}
    monkeypatch.setattr(gee_refs, "code_editor_user", lambda: "users/u")             # tools: users/u/AtlasGeo-AI por su nombre
    monkeypatch.setattr(sr, "_remote_repos", lambda ee, user: [TOOLS, MIOS])
    monkeypatch.setattr(sr, "_remote_blobs", lambda ee, repo: (
        {rel: str(hash(code)) for rel, code in files[repo].items()} if repo in files else None))
    monkeypatch.setattr(sr, "_remote_file", lambda ee, repo, rel: files[repo].get(rel))
    yield files
    brain_mod.clear_brain_cache()


def _node(ref):
    return brain_mod.get_brain().write_store.get_node(gee_brain.node_id(ref))


def test_lo_subido_a_mano_llega_al_cerebro_y_solo_se_relee_lo_que_cambia(repos, monkeypatch):
    out = gee_tracker.track(None, force=True)
    assert out["read"] == 1 and not out["errors"]
    node = _node("Mios/Analisis/clasificacion")
    assert node["summary"] == "Clasificacion supervisada de cobertura" and node["meta"]["description"] == "usuario"
    assert "uso de suelo" in node["tags"] and "random forest" in node["body"]
    assert references.lookup("clasificacion de cobertura con sentinel-2")["ref"] == "Mios/Analisis/clasificacion"
    assert gee_tracker.track(None)["status"] == "reciente"                        # dentro del intervalo no pregunta
    assert gee_tracker.track(None, force=True)["read"] == 0                        # nada cambio: no se lee nada
    monkeypatch.setattr(gee_keywords, "RULES_VERSION", gee_keywords.RULES_VERSION + 1)
    assert gee_tracker.track(None, force=True)["read"] == 1                        # reglas nuevas: se relee una vez
    assert gee_tracker.track(None, force=True)["read"] == 0
    repos[MIOS]["Analisis/vector_ndvi"] = SIN_DESCRIPCION                            # un colega le paso otro script
    del repos[MIOS]["Analisis/clasificacion"]                                        # y borro uno a mano
    assert gee_tracker.track(None, force=True)["read"] == 1
    nuevo = _node("Mios/Analisis/vector_ndvi")
    assert nuevo["meta"]["description"] == "deducida del codigo" and "landsat-8" in nuevo["summary"]
    assert _node("Mios/Analisis/clasificacion") is None                             # lo borrado sale del cerebro


def test_carpeta_y_repositorio_borrados_salen_del_cerebro(repos, monkeypatch):
    repos[MIOS]["Pruebas/temporal"] = SIN_DESCRIPCION
    gee_tracker.track(None, force=True)
    store = brain_mod.get_brain().write_store
    assert store.get_node(gee_brain.folder_id("Mios/Pruebas")) is not None
    del repos[MIOS]["Pruebas/temporal"]                                              # se borro la carpeta en GEE
    gee_tracker.track(None, force=True)
    assert store.get_node(gee_brain.folder_id("Mios/Pruebas")) is None
    monkeypatch.setattr(sr, "_remote_repos", lambda ee, user: [TOOLS])              # y despues todo el repositorio
    assert gee_tracker.track(None, force=True)["removed_repos"] == ["Mios"]
    assert _node("Mios/Analisis/clasificacion") is None and "Mios" not in gee_brain.repo_labels()


def test_sin_repositorios_listados_no_se_borra_nada(repos, monkeypatch):
    gee_tracker.track(None, force=True)
    monkeypatch.setattr(sr, "_remote_repos", lambda ee, user: [])
    assert gee_tracker.track(None, force=True)["removed_repos"] == []
    assert _node("Mios/Analisis/clasificacion") is not None


def test_un_archivo_ilegible_no_frena_al_repositorio(repos, monkeypatch):
    repos[MIOS]["Analisis/roto"] = SIN_DESCRIPCION
    leer = sr._remote_file

    def falla_uno(ee, repo, rel):
        if rel == "Analisis/roto":
            raise ValueError("sin red")
        return leer(ee, repo, rel)

    monkeypatch.setattr(sr, "_remote_file", falla_uno)
    out = gee_tracker.track(None, force=True)
    assert out["read"] == 1 and out["errors"] == ["users/u/Mios:Analisis/roto: sin red"]
    assert _node("Mios/Analisis/clasificacion")["meta"]["read"] is True


def test_rutas_con_espacios_se_codifican_en_la_url(monkeypatch):
    urls = []
    monkeypatch.setattr(sr, "_gitiles", lambda ee, url: urls.append(url) or "")
    sr._remote_file(None, MIOS, "Indices Oriana/NDVI final")
    assert urls == [f"{sr.HOST}{MIOS}/+/HEAD/Indices%20Oriana/NDVI%20final?format=TEXT"]


def test_seguir_un_repositorio_de_un_colega_solo_lectura(repos):
    assert "es tuyo" in sr.follow_repo(None, MIOS)["error"]
    assert "No puedo leer" in sr.follow_repo(None, "users/otro/Privado")["error"]
    link = f"https://code.earthengine.google.com/?accept_repo={COLEGA}"
    assert sr.follow_repo(None, link)["followed"] == COLEGA
    assert [r["name"] for r in sr.list_repos(None) if r["followed"]] == [COLEGA]
    gee_tracker.track(None, force=True)
    tool = _node(f"{COLEGA}:indices/nbr")
    assert tool["meta"]["kind"] == "tool"                                            # exports sin EXPORT: es una tool
    assert tool["meta"]["run_with"] == f"require('{COLEGA}:indices/nbr')"
    assert gee_brain.import_tools("indice de quema nbr con landsat")[0]["tool"] == f"{COLEGA}:indices/nbr"
    assert "solo lectura" in sr.push_script(None, f"{COLEGA}:indices/otro", "var EXPORT = 1;")["error"]
    assert "solo lectura" in sr.delete_script(None, f"{COLEGA}:indices/nbr")["error"]
    assert sr.unfollow_repo(COLEGA)["unfollowed"] == COLEGA
    assert _node(f"{COLEGA}:indices/nbr") is None and sr.followed_repos() == []


def test_repositorio_compartido_con_escritura_admite_guardar(repos):
    from atlasgeo_ai.tools import gee_auth

    gee_auth.update_config(followed_repos=["users/viejo/Formato"])          # formato anterior: solo la ruta
    assert sr.followed() == {"users/viejo/Formato": False}
    assert sr.follow_repo(None, COLEGA, write=True)["write"] is True
    sr.writable(COLEGA)                                                       # escritura: no lanza
    assert [r["write"] for r in sr.list_repos(None) if r["repo"] == COLEGA] == [True]
    sr.follow_repo(None, COLEGA, write=False)                                 # se cambia el modo
    with pytest.raises(sr.RepoError, match="modo lectura"):
        sr.writable(COLEGA)
    with pytest.raises(sr.RepoError, match="no es tuyo ni esta registrado"):
        sr.writable("users/otro/Ajeno")
