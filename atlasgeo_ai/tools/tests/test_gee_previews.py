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
    from atlasgeo_ai.tools import gee_recipes

    monkeypatch.setattr(gee_recipes, "_workspace_root", lambda name: tmp_path if name == "ws" else None)
    return tmp_path


def test_registro_reciente_y_sin_caducadas(ws, monkeypatch):
    pid = gee_previews.add("ws", {**PREVIEW, "name": "s2 · ndvi"})
    items = gee_previews.list_previews("ws")
    assert [p["id"] for p in items] == [pid] and items[0]["vis"]["palette"] and "note" not in items[0]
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
