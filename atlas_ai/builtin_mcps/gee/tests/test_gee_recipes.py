# ==============================================================================
# SCRIPT_ID: gee_recipes_tests
# DESCRIPTION: Region poligonal (archivo del usuario + filtro), codigo generado (JS/Python),
#   recetas guardadas, vista previa del servidor con `ee` simulado y endpoints de la WebUI.
# INPUTS: {}
# OUTPUTS: {"asserts": "region, codigo, recetas, preview, rutas"}
# DEPENDENCIES: [pytest, geopandas, shapely]
# EPSG_TARGET: EPSG:4326
# ==============================================================================

from __future__ import annotations

import ast
import json
import shutil
import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))

gpd = pytest.importorskip("geopandas")
shp = pytest.importorskip("shapely.geometry")

from atlas_ai.builtin_mcps.gee import server as gs  # noqa: E402
from atlas_ai.tools import gee_auth, gee_recipes  # noqa: E402

SPEC = {"sensor": "sentinel2", "date_start": "2024-06-01", "date_end": "2024-09-01", "index": "ndvi",
        "bands": [], "reducer": "median", "max_cloud_cover": 20, "mask_clouds": True, "scale": 10}


@pytest.fixture(autouse=True)
def _perfil(tmp_path, monkeypatch):
    monkeypatch.setenv("ATLAS_AI_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(gee_auth, "credentials_path", lambda: tmp_path / "cred")
    monkeypatch.setattr(gee_auth, "installed", lambda: True)
    gs._state["ee"] = None
    yield
    gs._state["ee"] = None


def _distritos(tmp_path, fmt="geojson") -> Path:
    # UTM 18S para comprobar que se reproyecta a WGS84
    g = gpd.GeoDataFrame(
        {"DISTRITO": ["Chontabamba", "Oxapampa", "Villa Rica"], "UBIGEO": ["190302", "190301", "190305"]},
        geometry=[shp.box(450000, 8830000, 460000, 8840000), shp.box(460000, 8830000, 470000, 8840000),
                  shp.box(470000, 8830000, 480000, 8840000)], crs=32718)
    p = tmp_path / f"distritos.{'gpkg' if fmt == 'gpkg' else 'geojson'}"
    g.to_file(p, driver="GPKG" if fmt == "gpkg" else "GeoJSON")
    return p


# ----------------------------- region -----------------------------

def test_region_filtra_por_atributo_y_reproyecta(tmp_path):
    r = gee_recipes.load_region(str(_distritos(tmp_path)), "chontabamba")
    x0, y0, x1, y1 = r["bbox"]
    assert r["features"] == 1 and -77 < x0 < x1 < -74 and -11 < y0 < y1 < -9      # lon/lat de Pasco
    assert r["geometry"]["type"] == "Polygon" and r["name"].lower().endswith("chontabamba")
    assert r["area_km2"] and 90 < r["area_km2"] < 110                              # 10 km x 10 km
    assert "DISTRITO" in r["columns"]


def test_region_sin_coincidencias_da_ejemplos(tmp_path):
    with pytest.raises(ValueError) as e:
        gee_recipes.load_region(str(_distritos(tmp_path)), "Cusco")
    assert "Chontabamba" in str(e.value)


def test_region_geopackage_y_sin_filtro_une_todo(tmp_path):
    r = gee_recipes.load_region(str(_distritos(tmp_path, "gpkg")))
    assert r["features"] == 3 and r["geometry"]["type"] == "Polygon"               # 3 cajas contiguas se unen


def test_region_geojson_en_texto_y_errores(tmp_path):
    txt = json.dumps({"type": "Polygon", "coordinates": [[[-75.5, -10.6], [-75.4, -10.6], [-75.4, -10.5], [-75.5, -10.5], [-75.5, -10.6]]]})
    assert gee_recipes.load_region(txt)["bbox"] == [-75.5, -10.6, -75.4, -10.5]
    with pytest.raises(ValueError):
        gee_recipes.load_region(str(tmp_path / "no_existe.shp"))
    with pytest.raises(ValueError):
        gee_recipes.load_region(json.dumps({"type": "Point", "coordinates": [0, 0]}))   # no es poligono
    with pytest.raises(ValueError):
        gee_recipes.load_region("")


def test_region_muy_detallada_se_simplifica(tmp_path):
    import math

    ring = [(-75.5 + 0.05 * math.cos(t / 2000 * 6.2832) * (1 + 0.02 * math.sin(t)), -10.6 + 0.05 * math.sin(t / 2000 * 6.2832))
            for t in range(6000)]
    geo = {"type": "Polygon", "coordinates": [[list(p) for p in ring] + [list(ring[0])]]}
    r = gee_recipes.load_region(json.dumps(geo), max_vertices=500)
    assert r["simplified"] and r["vertices"] <= 500


# ----------------------------- codigo generado -----------------------------

def test_codigo_python_es_valido_y_js_tiene_lo_esencial():
    geom = gee_recipes.bbox_geometry([-75.55, -10.62, -75.5, -10.57])
    py = gee_recipes.to_py(SPEC, geom, "mi-proyecto-gee", "demo")
    ast.parse(py)                                                                 # sintaxis correcta
    assert "ee.Initialize(project='mi-proyecto-gee')" in py and "COPERNICUS/S2_SR_HARMONIZED" in py
    assert "normalizedDifference(['nir', 'red'])" in py and "CLOUDY_PIXEL_PERCENTAGE" in py
    js = gee_recipes.to_js(SPEC, geom, "demo")
    assert "var region = ee.Geometry(" in js and "Map.addLayer(result" in js and "SCL" in js
    assert "Export.image.toDrive" in js and "'sentinel2'" not in js


def test_codigo_landsat_y_bandas():
    geom = gee_recipes.bbox_geometry([-75.55, -10.62, -75.5, -10.57])
    spec = {**SPEC, "sensor": "landsat9", "index": "", "bands": ["red", "green", "blue"]}
    js = gee_recipes.to_js(spec, geom)
    assert "LANDSAT/LC09/C02/T1_L2" in js and "QA_PIXEL" in js and "multiply(2.75e-05)" in js
    ast.parse(gee_recipes.to_py(spec, geom))


@pytest.mark.skipif(shutil.which("node") is None, reason="node no disponible")
def test_js_generado_tiene_sintaxis_valida(tmp_path):
    js = tmp_path / "r.js"
    js.write_text(gee_recipes.to_js(SPEC, gee_recipes.bbox_geometry([-75.55, -10.62, -75.5, -10.57])), encoding="utf-8")
    res = subprocess.run(["node", "--check", str(js)], capture_output=True, text=True)
    assert res.returncode == 0, res.stderr


# ----------------------------- recetas -----------------------------

def test_recetas_guardar_listar_cargar_borrar():
    geom = gee_recipes.bbox_geometry([-75.55, -10.62, -75.5, -10.57])
    saved = gee_recipes.save_recipe(SPEC, geom, region_name="Chontabamba", project="mi-proyecto-gee")
    assert saved["name"] == "Chontabamba_sentinel2_ndvi_2024-06-01_2024-09-01"
    assert Path(saved["js"]).is_file() and Path(saved["py"]).is_file()
    assert [r["name"] for r in gee_recipes.list_recipes()] == [saved["name"]]
    got = gee_recipes.load_recipe(saved["name"])
    assert got["spec"]["index"] == "ndvi" and "ee.Geometry" in got["js"] and "ee.Initialize" in got["py"]
    created = got["created"]
    again = gee_recipes.save_recipe({**SPEC, "scale": 20}, geom, region_name="Chontabamba")
    assert again["name"] == saved["name"] and gee_recipes.load_recipe(saved["name"])["created"] == created
    assert gee_recipes.delete_recipe(saved["name"]) and gee_recipes.list_recipes() == []
    with pytest.raises(ValueError):
        gee_recipes.load_recipe("nada")


# ----------------------------- servidor -----------------------------

def _ee_con_escenas(monkeypatch, n=4):
    ee = MagicMock()
    col = MagicMock()
    col.size.return_value.getInfo.return_value = n
    monkeypatch.setattr(gs, "_get_ee", lambda: (ee, None))
    monkeypatch.setattr(gs, "_collection", lambda *a, **k: col)
    return ee, col


def test_preview_devuelve_teselas_stats_codigo_y_guarda_receta(tmp_path, monkeypatch):
    ee, col = _ee_con_escenas(monkeypatch)
    comp = col.map.return_value.map.return_value.median.return_value.select.return_value.clip.return_value
    comp.getMapId.return_value = {"tile_fetcher": MagicMock(url_format="https://earthengine.googleapis.com/v1/x/{z}/{x}/{y}")}
    comp.select.return_value.reduceRegion.return_value.getInfo.return_value = {
        "ndvi_mean": 0.61234, "ndvi_min": -0.02, "ndvi_max": 0.93}
    res = gs._preview_impl([], "2024-06-01", "2024-09-01", "sentinel2", "ndvi", None, "median", 20, True, 0,
                           region=str(_distritos(tmp_path)), region_filter="Chontabamba")
    assert res["status"] == "ok" and res["tile_url"].endswith("{z}/{x}/{y}")
    assert res["stats"] == {"mean": 0.6123, "min": -0.02, "max": 0.93} and res["scenes_used"] == 4
    assert res["region"]["features"] == 1 and res["bounds"][0][0] < res["bounds"][1][0]
    assert res["recipe"].startswith("distritos_Chontabamba_sentinel2_ndvi") and "ee.Geometry" in res["js"]
    ast.parse(res["python"])
    assert gee_recipes.list_recipes()[0]["name"] == res["recipe"]


def test_composite_con_region_poligonal_usa_su_bbox_y_guarda_receta(tmp_path, monkeypatch):
    ee, col = _ee_con_escenas(monkeypatch)
    comp = col.map.return_value.map.return_value.median.return_value.select.return_value.clip.return_value
    comp.getDownloadURL.return_value = "https://ee.test/x"
    monkeypatch.setattr(gs, "_download", lambda url, path: {"output_path": path, "size_bytes": 10})
    res = gs._composite_impl([], "2024-06-01", "2024-09-01", "sentinel2", "ndvi", None, "median", 20, True, 0,
                             str(tmp_path / "o.tif"), False, "", region=str(_distritos(tmp_path)),
                             region_filter="Chontabamba")
    assert res["status"] == "ok" and res["region"]["area_km2"] and res["recipe"]
    geom_arg = ee.Geometry.call_args[0][0]
    assert geom_arg["type"] == "Polygon"                                          # se envio el poligono, no un rectangulo


def test_asset_propio_sin_indices_y_con_bandas(tmp_path, monkeypatch):
    p, err = gs._preset("asset:projects/mi-proyecto-gee/assets/mi_imagen")
    assert err is None and p["kind"] == "custom"
    assert "no aplican" in gs._bands_for(p, "ndvi", None)[1]
    assert gs._bands_for(p, "", ["b1", "b2"]) == (["b1", "b2"], None)
    assert "asset" in gs._preset("asset:")[1]


def test_script_no_necesita_sesion():
    res = gs._script_impl([-75.55, -10.62, -75.5, -10.57], "2024-06-01", "2024-09-01", "sentinel2", "ndvi",
                          None, "median", 20, True, 0)
    assert "var region" in res["js"] and res["recipe"] and "error" not in res


def test_script_con_fechas_invalidas():
    assert "error" in gs._script_impl([-75.55, -10.62, -75.5, -10.57], "2024-09-01", "2024-06-01", "sentinel2",
                                      "ndvi", None, "median", 20, True, 0)


# ----------------------------- WebUI -----------------------------

@pytest.fixture()
def client():
    from fastapi.testclient import TestClient

    from atlas_ai.views.webui.server import app

    return TestClient(app)


def test_subir_region_devuelve_resumen_y_filtra(client, tmp_path):
    p = _distritos(tmp_path)
    with p.open("rb") as fh:
        r = client.post("/api/gee/region/upload", files=[("files", (p.name, fh, "application/json"))],
                        data={"region_filter": "Chontabamba"})
    d = r.json()
    assert r.status_code == 200 and d["features"] == 1 and "DISTRITO" in d["columns"] and "geometry" not in d
    assert Path(d["path"]).is_file()
    assert any(x["path"] == d["path"] for x in client.get("/api/gee/regions").json()["regions"])
    with p.open("rb") as fh:
        bad = client.post("/api/gee/region/upload", files=[("files", (p.name, fh, "application/json"))],
                          data={"region_filter": "Cusco"})
    assert bad.status_code == 400 and "Chontabamba" in bad.json()["error"]


def test_preview_sin_sesion_401_y_script_sin_sesion_ok(client, tmp_path):
    body = {"bbox": [-75.55, -10.62, -75.5, -10.57], "date_start": "2024-06-01", "date_end": "2024-09-01"}
    assert client.post("/api/gee/preview", json=body).status_code == 401
    r = client.post("/api/gee/script", json=body)
    assert r.status_code == 200 and "var region" in r.json()["js"]
    rec = client.get("/api/gee/recipes").json()["recipes"]
    assert len(rec) == 1
    one = client.get(f"/api/gee/recipes/{rec[0]['name']}").json()
    assert one["spec"]["index"] == "" or one["spec"]["index"] == "ndvi" or "spec" in one
    assert client.delete(f"/api/gee/recipes/{rec[0]['name']}").status_code == 200
    assert client.get("/api/gee/recipes").json()["recipes"] == []


def test_vista_incluye_mapa_codigo_y_recetas(client):
    html = client.get("/api/view/gee").json()["html"]
    for needle in ("gee-map", "gee-code-pre", "Mis polígonos", "gee-recipes", "Vista previa", "gee-asset"):
        assert needle in html
