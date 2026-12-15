"""Las vistas previas de Earth Engine que pide el LLM quedan en su workspace para que el visor de la WebUI las muestre
solas: solo la direccion de las teselas y su leyenda, las mas recientes y sin las caducadas."""
from __future__ import annotations

import pytest

from atlasgeo_ai.builtin_mcps.gee.engine import op_preview
from atlasgeo_ai.tools import gee_previews

PREVIEW = {"tile_url": "https://earthengine.googleapis.com/v1/x/tiles/{z}/{x}/{y}", "bounds": [[-11, -76], [-10, -75]],
           "vis": {"bands": ["ndvi"], "min": 0.2, "max": 0.9, "palette": ["#d73027", "#1a9850"]},
           "stats": {"mean": 0.7}, "status": "ok", "note": "no se guarda"}


@pytest.fixture()
def ws(tmp_path, monkeypatch):
    from atlasgeo_ai.tools import gee_inputs, gee_previews

    for module in (gee_inputs, gee_previews):
        monkeypatch.setattr(module, "registered_root", lambda name: tmp_path if name == "ws" else None)
    return tmp_path


def test_registro_reciente_y_sin_caducadas(ws, monkeypatch):
    pid = gee_previews.add("ws", {**PREVIEW, "name": "s2 · ndvi"})
    items = gee_previews.list_previews("ws")
    assert [p["id"] for p in items] == [pid] and items[0]["vis"]["palette"] and "note" not in items[0]
    assert items[0]["expires"] == items[0]["created"] + gee_previews.TTL_S              # hasta cuando vale compartirla
    assert gee_previews.add("otro", PREVIEW) is None and gee_previews.list_previews("otro") == []
    for i in range(gee_previews.MAX_PREVIEWS + 3):
        gee_previews.add("ws", {**PREVIEW, "name": f"p{i}"})
    assert len(gee_previews.list_previews("ws")) == gee_previews.MAX_PREVIEWS
    later = gee_previews.time.time() + gee_previews.TTL_S + 1
    monkeypatch.setattr(gee_previews.time, "time", lambda: later)
    assert gee_previews.list_previews("ws") == []                                    # Google ya las caduco


def test_quitar_y_nombre_de_la_capa(ws):
    pid = gee_previews.add("ws", PREVIEW)
    assert gee_previews.remove("ws", pid) is True and gee_previews.remove("ws", pid) is False
    assert op_preview._preview_name("", "KriptomGis/Analisis/S2_indices", "EXPORT.ndwi", ["ndwi"]) == "ndwi · S2_indices"
    assert op_preview._preview_name("COPERNICUS/S2_SR_HARMONIZED", "", "EXPORT", ["red", "green", "blue"]) == \
        "red/green/blue · S2_SR_HARMONIZED"
    out = dict(PREVIEW)
    op_preview._show_in_viewer("ws", out, "s2 · ndvi", "KriptomGis/Analisis/S2_indices")
    assert "visor" in out and gee_previews.list_previews("ws")[0]["source"] == "KriptomGis/Analisis/S2_indices"


def test_ruta_del_visor(ws):
    from fastapi.testclient import TestClient

    from atlasgeo_ai.views.webui import server

    pid = gee_previews.add("ws", {**PREVIEW, "name": "s2 · ndvi"})
    client = TestClient(server.app)
    assert [p["id"] for p in client.get("/api/gee/previews", params={"workspace": "ws"}).json()["previews"]] == [pid]
    assert client.delete("/api/gee/previews", params={"workspace": "ws", "id": pid}).json()["removed"] is True
    assert client.get("/api/gee/previews", params={"workspace": "ws"}).json()["previews"] == []


def test_simbologia_del_script_en_la_forma_de_la_vista_previa():
    assert op_preview._script_vis(None) is None
    assert op_preview._script_vis({"min": -0.2, "max": 0.9, "palette": ["a50026", "#fee08b", "1a9850", "red"],
                                   "bands": "red,green , blue"}) == {
        "min": -0.2, "max": 0.9, "palette": ["#a50026", "#fee08b", "#1a9850", "red"], "bands": ["red", "green", "blue"]}


def test_params_de_la_cabecera_del_code_editor():
    from atlasgeo_ai.tools import gee_running

    code = gee_running.portable("var EXPORT = ee.Image(1);", {"date_start": "2026-05-01", "scale": 10})
    assert gee_running.portable_params(code) == {"date_start": "2026-05-01", "scale": 10}
    assert gee_running.portable_params("var EXPORT = ee.Image(1);") is None
    with pytest.raises(ValueError, match="JSON"):
        gee_running.portable_params(code.replace('"date_start"', "date_start"))


def test_run_del_editor_una_vista_previa_por_imagen(ws, monkeypatch):
    """Una sola corrida; cada imagen de EXPORT va al visor con su Map.addLayer, un vector se salta."""
    import ee

    image = object.__new__(ee.Image)
    run = {"stdout": "12", "captured": {"EXPORT": {"ndvi": image, "zonas": object()}},
           "export_vis": {"ndvi": {"min": -0.2, "max": 0.9, "palette": ["a50026", "1a9850"]}}}
    calls = []
    monkeypatch.setattr(op_preview, "_resolve_region", lambda *a: ({"name": "aoi"}, None))
    monkeypatch.setattr(op_preview.ee_session, "_get_ee", lambda: (ee, None))
    monkeypatch.setattr(op_preview, "_run_code_impl", lambda *a, **k: calls.append(a) or run)
    monkeypatch.setattr(op_preview, "_render", lambda ee_, img, r, bands, vis, scale: ({**PREVIEW, "vis": vis}, img, None))
    monkeypatch.setattr(op_preview, "_graph", lambda img: '{"grafo": 1}')
    out = op_preview._preview_code_impl("var EXPORT = {};", "js", {"scale": 10}, "aoi.geojson", "", "ws",
                                        "KriptomGis/Analisis/indices")
    assert len(calls) == 1 and out["stdout"] == "12"
    assert [layer["name"] for layer in out["layers"]] == ["ndvi · indices", "zonas · indices"]
    assert out["layers"][0]["vis"]["palette"] == ["#a50026", "#1a9850"] and "skipped" in out["layers"][1]
    assert [p["name"] for p in gee_previews.list_previews("ws")] == ["ndvi · indices"]


def test_ruta_run_exige_workspace_area_y_params_validos(ws, monkeypatch):
    from fastapi.testclient import TestClient

    from atlasgeo_ai.tools import gee_inputs, gee_running
    from atlasgeo_ai.views.webui import server
    from atlasgeo_ai.views.webui.routes import gee as gee_routes

    client = TestClient(server.app)
    code = gee_running.portable("var EXPORT = ee.Image(1);", {"scale": 10})
    monkeypatch.setattr(gee_routes, "workspace_roots", lambda **k: {"ws": ws})
    body = {"workspace": "ws", "code": code, "mode": "preview"}
    assert client.post("/api/gee/run", json={**body, "workspace": "otro"}).status_code == 400
    monkeypatch.setattr(gee_inputs, "load_context", lambda w: {"aoi": None})
    assert "area activa" in client.post("/api/gee/run", json=body).json()["error"]
    monkeypatch.setattr(gee_inputs, "load_context", lambda w: {"aoi": {"path": "aoi.geojson", "region_filter": ""}})
    got = {}
    monkeypatch.setattr(op_preview, "_preview_code_impl", lambda *a: got.setdefault("args", a) and {"status": "ok"})
    assert client.post("/api/gee/run", json=body).json() == {"status": "ok"}
    assert got["args"][2] == {"scale": 10} and got["args"][3] == "aoi.geojson"          # PARAMS de la cabecera
    bad = client.post("/api/gee/run", json={**body, "code": code.replace('"scale"', "scale")})
    assert bad.status_code == 400 and "JSON" in bad.json()["error"]


def test_la_misma_capa_corrida_otra_vez_reemplaza_a_la_anterior(ws):
    first = gee_previews.add("ws", {**PREVIEW, "name": "ndvi · indices"})
    other = gee_previews.add("ws", {**PREVIEW, "name": "ndwi · indices"})
    again = gee_previews.add("ws", {**PREVIEW, "name": "ndvi · indices"})
    assert [p["id"] for p in gee_previews.list_previews("ws")] == [again, other] and first != again


def test_ruta_run_exportar_descarga_el_export_al_workspace(ws, monkeypatch):
    """Exportar del editor: una corrida con la seccion Exportar en 'auto' (outputs/gee o Drive si no cabe), con el
    nombre del script y los PARAMS de su cabecera; solo vuelve lo que el editor muestra."""
    from fastapi.testclient import TestClient

    from atlasgeo_ai.builtin_mcps.gee.engine import op_run_code
    from atlasgeo_ai.tools import gee_inputs, gee_running
    from atlasgeo_ai.views.webui import server
    from atlasgeo_ai.views.webui.routes import gee as gee_routes

    monkeypatch.setattr(gee_routes, "workspace_roots", lambda **k: {"ws": ws})
    monkeypatch.setattr(gee_inputs, "load_context", lambda w: {"aoi": {"path": "aoi.geojson", "region_filter": ""}})
    got = {}

    def fake_run(*args, **kwargs):
        got.update(args=args, kwargs=kwargs)
        return {"stdout": "ok", "export": {"files": {"ndvi": {"path": "outputs/gee/indices_ndvi.tif"}}}, "lang": "js"}

    monkeypatch.setattr(op_run_code, "_run_code_impl", fake_run)
    code = gee_running.portable("var EXPORT = {ndvi: ee.Image(1)};", {"scale": 10})
    res = TestClient(server.app).post("/api/gee/run", json={"workspace": "ws", "code": code, "mode": "export",
                                                            "name": "KriptomGis/Analisis/indices"}).json()
    assert res == {"stdout": "ok", "export": {"files": {"ndvi": {"path": "outputs/gee/indices_ndvi.tif"}}}}
    assert got["kwargs"]["export"] == {"destination": "auto", "name": "indices"} and got["args"][8] == {"scale": 10}
    TestClient(server.app).post("/api/gee/run", json={"workspace": "ws", "code": code, "mode": "drive",
                                                      "name": "KriptomGis/Analisis/indices"})
    assert got["kwargs"]["export"] == {"destination": "drive", "name": "indices"}         # ☁ Exportar: a Drive


def test_el_grafo_queda_para_el_inspector_y_se_va_con_su_vista_previa(ws):
    pid = gee_previews.add("ws", {**PREVIEW, "name": "ndvi"}, graph='{"grafo": 1}')
    entry, graph = gee_previews.find("ws", pid)
    assert entry["inspectable"] is True and graph == '{"grafo": 1}'
    assert gee_previews.find("ws", "otro") == (None, None)
    gee_previews.add("ws", {**PREVIEW, "name": "ndvi"})                    # reemplaza: su grafo se borra
    assert not list((ws / ".atlasgeo" / gee_previews.GRAPHS_DIR).glob("*.json"))


def test_el_editor_ve_la_ultima_corrida_aunque_ya_termino(tmp_path, monkeypatch):
    """Una corrida de segundos terminaba antes de que el editor (cada 3 s) la leyera: ahora queda la ultima."""
    from atlasgeo_ai.tools import gee_running

    monkeypatch.setenv("ATLASGEO_HOME", str(tmp_path / "home"))
    gee_running.finish(gee_running.start("print(1);", "js", "uno"))
    assert gee_running.current() == [{"name": "uno", "lang": "js", "running": False, "code": "print(1);"}]
    gee_running.start("print(2);", "js", "dos")                      # empieza otra: la terminada se va
    assert [(r["name"], r["running"]) for r in gee_running.current()] == [("dos", True)]


def test_una_corrida_huerfana_no_queda_en_ejecucion_para_siempre(tmp_path, monkeypatch):
    """Si el gateway murio a medias, su script quedaba "en ejecucion" en el editor; la siguiente corrida lo quita."""
    import os
    import time

    from atlasgeo_ai.tools import gee_running

    monkeypatch.setattr(gee_running, "running_dir", lambda: tmp_path)
    huerfana = tmp_path / "viejo.js"
    huerfana.write_text("print(1)")
    os.utime(huerfana, (time.time() - 2 * 3600,) * 2)
    nueva = gee_running.start("print(2)", "js", "nuevo")
    assert not huerfana.exists() and nueva.exists()
