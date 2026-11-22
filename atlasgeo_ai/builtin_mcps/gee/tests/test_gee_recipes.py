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

from atlasgeo_ai.builtin_mcps.gee.engine import ee_session, imagery, inputs, op_assets, op_composite, op_preview, op_run_code, op_script, regions, transfer  # noqa: E402
from atlasgeo_ai.tools import gee_runner  # noqa: E402
from atlasgeo_ai.tools import gee_auth, gee_recipes  # noqa: E402

SPEC = {"sensor": "sentinel2", "date_start": "2024-06-01", "date_end": "2024-09-01", "index": "ndvi",
        "bands": [], "reducer": "median", "max_cloud_cover": 20, "mask_clouds": True, "scale": 10}


@pytest.fixture(autouse=True)
def _perfil(tmp_path, monkeypatch):
    monkeypatch.setenv("ATLASGEO_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(gee_auth, "credentials_path", lambda: tmp_path / "cred")
    monkeypatch.setattr(gee_auth, "installed", lambda: True)
    monkeypatch.setattr(gee_recipes, "_refresh_graph", lambda: None)
    monkeypatch.setattr(regions, "_workspace_target", lambda *a, **k: ("tws", tmp_path))
    ee_session._state["ee"] = None
    yield
    ee_session._state["ee"] = None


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
    assert "var REGION = ee.Geometry(" in js and "Map.addLayer(result" in js and "SCL" in js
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

def test_recetas_guardan_solo_codigo_en_generated_scripts():
    geom = gee_recipes.bbox_geometry([-75.55, -10.62, -75.5, -10.57])
    saved = gee_recipes.save_recipe(SPEC, geom, region_name="Chontabamba", project="mi-proyecto-gee", lang="both")
    assert saved["name"] == "gee_sentinel2_ndvi"          # plantilla: sin AOI ni fechas
    assert Path(saved["js"]).is_file() and Path(saved["py"]).is_file()
    assert Path(saved["py"]).parent == gee_recipes.scripts_dir() and Path(saved["py"]).parent.name == "gee"
    assert Path(saved["py"]).parent.parent.name == "generated_scripts"
    assert not list(gee_recipes.scripts_dir().glob("*.json"))                    # nada de resultados ni JSON
    assert "SCRIPT_ID:" in Path(saved["py"]).read_text(encoding="utf-8")[:400]    # contrato (Regla 2.2)
    assert [r["name"] for r in gee_recipes.list_recipes()] == [saved["name"]]
    got = gee_recipes.load_recipe(saved["name"])
    assert "ee.Geometry" in got["js"] and "ee.Initialize" in got["py"]
    assert gee_recipes.delete_script(saved["name"], "js") and gee_recipes.delete_script(saved["name"], "py")
    assert gee_recipes.list_recipes() == []
    with pytest.raises(ValueError):
        gee_recipes.load_recipe("nada")


def test_contexto_area_dibujada_y_asset(tmp_path):
    from atlasgeo_ai.gateway import workspace as gw

    (tmp_path / "ws").mkdir()
    (tmp_path / "otro").mkdir()
    gw.add_workspace("ws", str(tmp_path / "ws"))
    gw.add_workspace("otro", str(tmp_path / "otro"))
    assert gee_recipes.load_context("ws") == {"aoi": None, "asset": "", "workspace": "ws"}
    geom = {"type": "Polygon", "coordinates": [[[-75.55, -10.62], [-75.5, -10.62], [-75.5, -10.57], [-75.55, -10.57], [-75.55, -10.62]]]}
    info = gee_recipes.set_aoi_from_geometry(geom, tmp_path / "ws" / "aoi", "Mi Area", "ws")
    ctx = gee_recipes.load_context("ws")
    assert ctx["aoi"]["kind"] == "drawn" and Path(ctx["aoi"]["path"]).is_file() and info["area_km2"] > 0
    assert Path(ctx["aoi"]["path"]).parent == tmp_path / "ws" / "aoi" and ctx["workspace"] == "ws"
    assert gee_recipes.load_region(ctx["aoi"]["path"])["features"] == 1           # el LLM la usa como `region`
    assert gee_recipes.set_asset("projects/mi-proyecto/assets/mi_imagen", "ws")["asset"].endswith("mi_imagen")
    with pytest.raises(ValueError):
        gee_recipes.set_asset("rm -rf /; x", "ws")
    # aislamiento: otro workspace NO ve el area ni el asset de "ws"
    assert gee_recipes.load_context("otro") == {"aoi": None, "asset": "", "workspace": "otro"}
    gee_recipes.set_asset("projects/otro/assets/x", "otro")
    assert gee_recipes.load_context("ws")["asset"].endswith("mi_imagen")
    gee_recipes.clear_aoi("ws")
    assert gee_recipes.load_context("ws")["aoi"] is None


# ----------------------------- servidor -----------------------------

def _ee_con_escenas(monkeypatch, n=4):
    ee = MagicMock()
    col = MagicMock()
    col.size.return_value.getInfo.return_value = n
    monkeypatch.setattr(ee_session, "_get_ee", lambda: (ee, None))
    monkeypatch.setattr(imagery, "_collection", lambda *a, **k: col)
    return ee, col


def test_preview_devuelve_teselas_stats_codigo_y_guarda_receta(tmp_path, monkeypatch):
    ee, col = _ee_con_escenas(monkeypatch)
    comp = col.map.return_value.map.return_value.map.return_value.median.return_value.select.return_value.clip.return_value
    comp.getMapId.return_value = {"tile_fetcher": MagicMock(url_format="https://earthengine.googleapis.com/v1/x/{z}/{x}/{y}")}
    comp.select.return_value.reduceRegion.return_value.getInfo.return_value = {
        "ndvi_mean": 0.61234, "ndvi_min": -0.02, "ndvi_max": 0.93}
    res = op_preview._preview_impl([], "2024-06-01", "2024-09-01", "sentinel2", "ndvi", None, "median", 20, True, 0,
                           region=str(_distritos(tmp_path)), region_filter="Chontabamba")
    assert res["status"] == "ok" and res["tile_url"].endswith("{z}/{x}/{y}")
    assert res["stats"] == {"mean": 0.6123, "min": -0.02, "max": 0.93} and res["scenes_used"] == 4
    assert res["region"]["features"] == 1 and res["bounds"][0][0] < res["bounds"][1][0]
    assert res["recipe"] == "gee_sentinel2_ndvi" and "js" not in res
    ast.parse(res["python"])
    assert gee_recipes.list_recipes()[0]["name"] == res["recipe"]


def test_composite_con_region_poligonal_usa_su_bbox_y_guarda_receta(tmp_path, monkeypatch):
    ee, col = _ee_con_escenas(monkeypatch)
    comp = col.map.return_value.map.return_value.map.return_value.median.return_value.select.return_value.clip.return_value
    comp.getDownloadURL.return_value = "https://ee.test/x"
    from atlasgeo_ai.gateway import workspace as gw

    gw.add_workspace("tws", str(tmp_path))      # la salida debe estar dentro de un workspace
    monkeypatch.setattr(transfer, "_download", lambda url, path: {"output_path": path, "size_bytes": 10})
    res = op_composite._composite_impl([], "2024-06-01", "2024-09-01", "sentinel2", "ndvi", None, "median", 20, True, 0,
                             str(tmp_path / "o.tif"), False, "", region=str(_distritos(tmp_path)),
                             region_filter="Chontabamba")
    assert res["status"] == "ok" and res["region"]["area_km2"] and res["recipe"]
    geom_arg = ee.Geometry.call_args[0][0]
    assert geom_arg["type"] == "Polygon"                                          # se envio el poligono, no un rectangulo


def test_asset_propio_sin_indices_y_con_bandas(tmp_path, monkeypatch):
    p, err = inputs._preset("asset:projects/mi-proyecto-gee/assets/mi_imagen")
    assert err is None and p["kind"] == "custom"
    assert "no aplican" in imagery._bands_for(p, "ndvi", None)[1]
    assert imagery._bands_for(p, "", ["b1", "b2"]) == (["b1", "b2"], None)
    assert "asset" in inputs._preset("asset:")[1]


def test_script_no_necesita_sesion(monkeypatch):
    res = op_script._script_impl([-75.55, -10.62, -75.5, -10.57], "2024-06-01", "2024-09-01", "sentinel2", "ndvi",
                          None, "median", 20, True, 0)
    assert "python" in res and "js" not in res and res["recipe"] and "error" not in res
    res = op_script._script_impl([-75.55, -10.62, -75.5, -10.57], "2024-06-01", "2024-09-01", "sentinel2", "ndvi",
                          None, "median", 20, True, 0, lang="js")
    assert "js" not in res                                    # la eleccion del usuario (py) manda sobre lang='js'
    monkeypatch.setattr(gee_recipes, "script_lang", lambda: "js")
    res = op_script._script_impl([-75.55, -10.62, -75.5, -10.57], "2024-06-01", "2024-09-01", "sentinel2", "ndvi",
                          None, "median", 20, True, 0)
    assert "var region" in res["js"] and "python" not in res
    assert gee_recipes.load_recipe(res["recipe"])["js"] and gee_recipes.list_recipes()[0]["langs"] == ["py", "js"]         or gee_recipes.list_recipes()[0]["langs"] == ["js", "py"]


def test_el_usuario_elige_el_lenguaje_y_se_indexa_sin_repetir(monkeypatch):
    indexed = []
    monkeypatch.setattr(gee_recipes, "_index_in_brain", lambda p, d="": indexed.append(p.name))
    geom = gee_recipes.bbox_geometry([-75.55, -10.62, -75.5, -10.57])
    assert gee_recipes.script_lang() == "py"                       # por defecto
    one = gee_recipes.save_recipe(SPEC, geom, region_name="x")
    assert "py" in one and "js" not in one and not list(gee_recipes.scripts_dir().glob("*.js"))
    assert gee_recipes.set_script_lang("javascript") == "js" and gee_recipes.script_lang() == "js"
    two = gee_recipes.save_recipe({**SPEC, "index": "ndwi"}, geom, region_name="x")
    assert "js" in two and "py" not in two
    assert indexed == [Path(one["py"]).name, Path(two["js"]).name]  # cada script quedo indexado en el cerebro
    again = gee_recipes.save_recipe({**SPEC, "index": "ndwi"}, geom, region_name="x")   # mismo analisis
    assert again["js"] == two["js"] and len(indexed) == 2            # no se repite ni se re-indexa
    with pytest.raises(ValueError):
        gee_recipes.set_script_lang("ruby")


def test_script_con_fechas_invalidas():
    assert "error" in op_script._script_impl([-75.55, -10.62, -75.5, -10.57], "2024-09-01", "2024-06-01", "sentinel2",
                                      "ndvi", None, "median", 20, True, 0)


# ----------------------------- WebUI -----------------------------

@pytest.fixture()
def client():
    from fastapi.testclient import TestClient

    from atlasgeo_ai.views.webui.server import app

    return TestClient(app)


def test_area_desde_el_workspace(client, tmp_path):
    from atlasgeo_ai.gateway import workspace as ws

    carpeta = tmp_path / "proyecto"
    carpeta.mkdir()
    shutil.copy(_distritos(tmp_path), carpeta / "distritos.geojson")
    (carpeta / "notas.txt").write_text("x", encoding="utf-8")
    ws.add_workspace("demo", str(carpeta))
    inactivo = client.get("/api/gee/workspace-vectors").json()                # registrado pero NO activo
    assert inactivo["files"] == [] and inactivo["workspaces"] == [] and inactivo["registered"] == 1
    ws.set_active_workspaces(["demo"])
    files = client.get("/api/gee/workspace-vectors").json()["files"]
    assert [f["path"] for f in files] == ["distritos.geojson"] and files[0]["workspace"] == "demo"
    r = client.post("/api/gee/aoi/file", json={"path": files[0]["abs_path"]})
    d = r.json()
    assert r.status_code == 200 and d["features"] == 3 and d["geometry"]["type"] in ("Polygon", "MultiPolygon")
    ctx = client.get("/api/gee/context?workspace=demo").json()
    assert ctx["aoi"]["kind"] == "file" and ctx["aoi"]["path"] == str((carpeta / "distritos.geojson").resolve())
    assert ctx["aoi"]["region_filter"] == ""                                      # sin filtro por atributos
    assert client.get("/api/gee/context?workspace=otro").json()["aoi"] is None    # cada workspace, su area
    assert client.get("/api/gee/context").json()["aoi"] is None                   # sin workspace no hay area
    fuera = tmp_path / "otro.geojson"
    shutil.copy(carpeta / "distritos.geojson", fuera)
    assert client.post("/api/gee/aoi/file", json={"path": str(fuera)}).status_code == 400   # fuera de todo workspace
    assert client.post("/api/gee/aoi/file", json={"path": str(carpeta / "notas.txt")}).status_code == 400
    for ruta in ("/api/gee/region/upload", "/api/gee/regions"):
        assert client.post(ruta).status_code in (404, 405)


def test_la_ui_ya_no_calcula_ni_guarda_analisis(client):
    body = {"bbox": [-75.55, -10.62, -75.5, -10.57], "date_start": "2024-06-01", "date_end": "2024-09-01"}
    for ruta in ("/api/gee/preview", "/api/gee/process", "/api/gee/script"):
        assert client.post(ruta, json=body).status_code in (404, 405)
    assert client.get("/api/gee/recipes").status_code == 404


def test_area_dibujada_se_guarda_en_el_workspace(client, tmp_path):
    from atlasgeo_ai.gateway import workspace as ws

    geom = {"type": "Polygon", "coordinates": [[[-75.55, -10.62], [-75.5, -10.62], [-75.5, -10.57], [-75.55, -10.57], [-75.55, -10.62]]]}
    # sin workspace no se guarda en ningun lado: se pide elegir o crear uno
    sin = client.post("/api/gee/aoi", json={"geometry": geom})
    assert sin.status_code == 400 and sin.json()["needs_workspace"] is True
    assert client.post("/api/gee/aoi", json={"geometry": geom, "workspace": "no_existe"}).status_code == 400
    assert client.get("/api/gee/context").json()["aoi"] is None

    carpeta = tmp_path / "proyecto"
    carpeta.mkdir()
    ws.add_workspace("demo", str(carpeta))
    desactivado = client.post("/api/gee/aoi", json={"geometry": geom, "workspace": "demo"})
    assert desactivado.status_code == 400 and desactivado.json()["needs_workspace"] is True   # no esta activo
    ws.set_active_workspaces(["demo"])
    r = client.post("/api/gee/aoi", json={"geometry": geom, "workspace": "demo", "name": "Mi Area"})
    assert r.status_code == 200 and r.json()["features"] == 1 and r.json()["workspace"] == "demo"
    guardado = carpeta / "aoi" / "Mi_Area.geojson"
    assert guardado.is_file()                                                      # dentro del workspace, no en el perfil
    assert not list((tmp_path / "home" / "gee").rglob("*.geojson"))                # nada en ~/.atlasgeo/gee
    files = client.get("/api/gee/workspace-vectors").json()["files"]
    assert [f["path"].replace("\\", "/") for f in files] == ["aoi/Mi_Area.geojson"]   # el catalogo ya lo ve
    assert client.post("/api/gee/aoi", json={}).status_code == 400
    assert client.post("/api/gee/asset", json={"asset": "projects/p/assets/x"}).status_code == 400   # sin workspace
    assert client.post("/api/gee/asset", json={"asset": "projects/p/assets/x", "workspace": "demo"}).status_code == 200
    assert client.post("/api/gee/asset", json={"asset": "a b;c", "workspace": "demo"}).status_code == 400
    ctx = client.get("/api/gee/context?workspace=demo").json()
    assert ctx["aoi"]["kind"] == "drawn" and ctx["asset"] == "projects/p/assets/x" and ctx["workspace"] == "demo"
    assert client.delete("/api/gee/aoi?workspace=demo").status_code == 200
    assert client.get("/api/gee/context?workspace=demo").json()["aoi"] is None


def test_vista_incluye_mapa_codigo_y_recetas(client):
    html = client.get("/api/view/gee").json()["html"]
    for needle in ("gee-map", "gee-code-pre", "gee-scripts", "gee-asset", "gee-asset-unuse", "gee-ws-list", "gee-ws-target", "gee-exports", "gee-asset-drop", "gee-left-assets", "gee-left-scripts"):
        assert needle in html
    assert "Vista previa" not in html and "Instala earthengine" not in html and "gee-cloud" not in html and "gee-recipes" not in html
    assert "gee-filter" not in html and "gee-upload" not in html            # el area sale del workspace
    # la conexion (cuenta, proyecto, cliente JS y repositorio) ya no esta aqui: vive en Sistema > Configuración
    assert "gee-install-js" not in html and 'id="gee-login"' not in html and 'data-goto="config"' in html
    cfg = client.get("/api/view/config").json()["html"]
    assert "gee-install-js" in cfg and 'id="gee-login"' in cfg and 'id="gee-repo-save"' in cfg


def test_scripts_propios_guardar_editar_y_borrar(client):
    r = client.post("/api/gee/scripts", json={"name": "mi ndvi", "lang": "py", "code": "import ee\nprint(1)\n"})
    assert r.status_code == 200 and r.json()["lang"] == "py"
    name = r.json()["name"]
    assert client.post("/api/gee/scripts", json={"name": name, "lang": "js", "code": "var a = 1;"}).status_code == 200
    rows = client.get("/api/gee/scripts").json()["scripts"]
    assert {(x["name"], x["lang"]) for x in rows} == {(name, "py"), (name, "js")}
    code = client.get(f"/api/gee/scripts/py/{name}").json()["code"]
    assert "import ee" in code and "SCRIPT_ID: mi_ndvi" in code            # se le antepone el contrato
    client.post("/api/gee/scripts", json={"name": name, "lang": "py", "code": "x = 2"})          # editar = reemplazar
    assert client.get(f"/api/gee/scripts/py/{name}").json()["code"].rstrip().endswith("x = 2")
    assert client.post("/api/gee/scripts", json={"name": name, "lang": "py", "code": " "}).status_code == 400
    assert client.delete(f"/api/gee/scripts/py/{name}").status_code == 200
    assert client.delete(f"/api/gee/scripts/py/{name}").status_code == 404
    assert client.get("/api/gee/scripts/js/..%2Fsecreto").status_code == 404
    assert gee_recipes.scripts_dir().parent.name == "generated_scripts"


def test_save_run_code_no_duplica_y_sube_arriba():
    a = gee_recipes.save_run_code("var x = 1;\nprint(x);", "js", workspace="Prueba2")
    assert a["lang"] == "js" and a["name"].lower().startswith("gee_run_prueba2_")
    assert "SCRIPT_ID" in Path(a["path"]).read_text(encoding="utf-8")
    b = gee_recipes.save_run_code("var x = 1;\nprint(x);", "js", workspace="Prueba2")
    assert b["name"] == a["name"] and b["reused"] is True                    # mismo codigo: no se duplica
    assert len(gee_recipes.list_scripts()) == 1
    assert gee_recipes.save_run_code("  ", "py") == {}


def test_gee_run_code_guarda_el_script_antes_de_ejecutar(monkeypatch):
    monkeypatch.setattr(gee_recipes, "script_lang", lambda: "both")     # sin preferencia fija: decide el codigo
    visto = {}

    def _falso_run(code, **kw):
        visto["en_disco"] = [s["name"] for s in gee_recipes.list_scripts()]   # ya guardado mientras corre
        return {"ok": True}

    monkeypatch.setattr(ee_session, "_get_ee", lambda: (MagicMock(), None))
    monkeypatch.setattr(ee_session, "_access_token", lambda ee: "tok")
    monkeypatch.setattr(gee_runner, "run_js", _falso_run)
    res = op_run_code._run_code_impl("print(1);", "js", None, "", "", 30.0, "")
    assert len(visto["en_disco"]) == 1
    assert res["saved_script"]["name"] == visto["en_disco"][0] and res["lang"] == "js"


def test_region_kmz_se_lee(tmp_path):
    import zipfile

    kml = ('<?xml version="1.0"?><kml xmlns="http://www.opengis.net/kml/2.2"><Document><Placemark><name>a</name><Polygon>'
           '<outerBoundaryIs><LinearRing><coordinates>-75.5,-10.6,0 -75.4,-10.6,0 -75.4,-10.5,0 -75.5,-10.5,0 -75.5,-10.6,0'
           '</coordinates></LinearRing></outerBoundaryIs></Polygon></Placemark></Document></kml>')
    kmz = tmp_path / "area.kmz"
    with zipfile.ZipFile(kmz, "w") as zf:
        zf.writestr("doc.kml", kml)
    try:
        info = gee_recipes.load_region(str(kmz))
    except Exception as exc:  # noqa: BLE001 - GDAL sin driver KML en este entorno
        pytest.skip(f"sin driver KML: {exc}")
    assert info["features"] == 1 and info["bbox"][0] == -75.5


def test_otro_aoi_y_otras_fechas_reutilizan_la_misma_plantilla(monkeypatch):
    """La pregunta del usuario: ¿reutilizar = solo cambiar el AOI? Si: mismo archivo, sin versiones nuevas."""
    monkeypatch.setattr(gee_recipes, "_index_in_brain", lambda p, d="": None)
    g1 = gee_recipes.bbox_geometry([-75.55, -10.62, -75.5, -10.57])
    g2 = gee_recipes.bbox_geometry([-76.40, -10.97, -76.32, -10.90])
    a = gee_recipes.save_recipe(SPEC, g1, region_name="uno", lang="both")
    b = gee_recipes.save_recipe({**SPEC, "date_start": "2025-01-01", "date_end": "2025-03-01", "scale": 30}, g2,
                                region_name="dos", lang="both")
    assert a["name"] == b["name"] and a["py"] == b["py"] and a["js"] == b["js"]
    files = sorted(p.name for p in gee_recipes.scripts_dir().iterdir() if p.is_file())
    assert files == ["gee_sentinel2_ndvi.js", "gee_sentinel2_ndvi.py"]            # no se crea nada nuevo
    assert not (gee_recipes.scripts_dir() / "_versions").exists()                  # ni versiones
    # El codigo que recibe el usuario para SU zona si lleva sus parametros
    js = gee_recipes.to_js({**SPEC, "date_start": "2025-01-01"}, g2, "x")
    assert "-76.4" in js and '"2025-01-01"' in js and "var START" in js
    # Y otra formula (otro indice) si es otra plantilla
    c = gee_recipes.save_recipe({**SPEC, "index": "nbr"}, g1, lang="py")
    assert c["name"] == "gee_sentinel2_nbr"


def test_script_path_no_corta_versiones_con_punto():
    assert gee_recipes._script_path("ndvi_v1.2", "py").name == "ndvi_v1.2.py"
    assert gee_recipes._script_path("ndvi_v1.2.py", "py").name == "ndvi_v1.2.py"
    assert gee_recipes._script_path("ndvi.js", "js").name == "ndvi.js"
    a = gee_recipes.save_script("ndvi_v1.2", "py", "print(1)")
    b = gee_recipes.save_script("ndvi_v1.3", "py", "print(2)")
    assert a["name"] != b["name"]


def test_lang_invalido_da_400(client):
    r = client.post("/api/gee/scripts", json={"name": "x", "lang": "both", "code": "print(1)"})
    assert r.status_code == 400 and "lang" in r.json()["error"]
    assert client.get("/api/gee/scripts/xx/abc").status_code == 400
    ok = client.post("/api/gee/scripts", json={"name": "bien", "lang": "python", "code": "print(1)"})
    assert ok.status_code == 200 and ok.json()["lang"] == "py"


def test_gee_run_code_reutiliza_script_guardado_sin_reenviar_codigo(monkeypatch):
    monkeypatch.setattr(gee_recipes, "script_lang", lambda: "both")     # sin preferencia fija: decide el codigo
    guardado = gee_recipes.save_run_code("print('hola');", "js", workspace="ws")
    llamado = {}

    def _falso_run(code, **kw):
        llamado["code"] = code
        return {"ok": True}

    monkeypatch.setattr(ee_session, "_get_ee", lambda: (MagicMock(), None))
    monkeypatch.setattr(ee_session, "_access_token", lambda ee: "tok")
    monkeypatch.setattr(gee_runner, "run_js", _falso_run)
    res = op_run_code._run_code_impl("", "", None, "", "", 30.0, "", script_id=guardado["name"])
    assert "hola" in llamado["code"] and res["lang"] == "js"
    assert res["saved_script"]["reused"] is True and len(gee_recipes.list_scripts()) == 1
    assert "error" in op_run_code._run_code_impl("", "", None, "", "", 30.0, "", script_id="no_existe")


def test_gee_run_code_params_cambian_sin_tocar_el_script(monkeypatch):
    monkeypatch.setattr(gee_recipes, "script_lang", lambda: "both")     # sin preferencia fija: decide el codigo
    guardado = gee_recipes.save_run_code("print(PARAMS.cloud_max);", "js", workspace="ws")
    vistos = []
    monkeypatch.setattr(ee_session, "_get_ee", lambda: (MagicMock(), None))
    monkeypatch.setattr(ee_session, "_access_token", lambda ee: "tok")
    monkeypatch.setattr(gee_runner, "run_js", lambda code, **kw: vistos.append((code, kw.get("params"))) or {"ok": True})
    antes = gee_recipes.load_saved_code(guardado["name"])["code"]
    op_run_code._run_code_impl("", "", None, "", "", 30.0, "", script_id=guardado["name"], params={"cloud_max": 20})
    op_run_code._run_code_impl("", "", None, "", "", 30.0, "", script_id=guardado["name"], params={"cloud_max": 5})
    assert [v[1] for v in vistos] == [{"cloud_max": 20}, {"cloud_max": 5}]
    assert gee_recipes.load_saved_code(guardado["name"])["code"] == antes and len(gee_recipes.list_scripts()) == 1
    assert "error" in op_run_code._run_code_impl("", "", None, "", "", 30.0, "", script_id=guardado["name"], params=[1])


def test_gee_run_code_no_sobrescribe_sin_edit(monkeypatch):
    monkeypatch.setattr(gee_recipes, "script_lang", lambda: "both")     # sin preferencia fija: decide el codigo
    guardado = gee_recipes.save_run_code("print('v1');", "js", workspace="ws")
    monkeypatch.setattr(ee_session, "_get_ee", lambda: (MagicMock(), None))
    monkeypatch.setattr(ee_session, "_access_token", lambda ee: "tok")
    monkeypatch.setattr(gee_runner, "run_js", lambda code, **kw: {"ok": True})
    res = op_run_code._run_code_impl("print('v2');", "", None, "", "", 30.0, "", script_id=guardado["name"])
    assert "params" in res["error"] and "v1" in gee_recipes.load_saved_code(guardado["name"])["code"]
    res = op_run_code._run_code_impl("print('v2');", "", None, "", "", 30.0, "", script_id=guardado["name"], edit=True)
    assert res["saved_script"]["updated"] and "v2" in gee_recipes.load_saved_code(guardado["name"])["code"]
    assert len(gee_recipes.list_scripts()) == 1
    assert gee_recipes.update_run_code("otro", "x = 1", "py")["updated"] is False


def test_gee_push_script_por_script_id(monkeypatch):
    from atlasgeo_ai.tools import gee_scripts_repo

    gs_js = gee_recipes.save_script("gee_sentinel1_vv", "js", "var a = 1;")
    visto = {}
    monkeypatch.setattr(ee_session, "_get_ee", lambda: (MagicMock(), None))
    monkeypatch.setattr(gee_scripts_repo, "push_script", lambda ee, p, c, r, o: visto.update(p=p, c=c) or {"status": "ok"})
    assert op_assets._scripts_remote_impl("push", "", "", "", False, script_id=gs_js["name"]) == {"status": "ok"}
    assert visto["p"] == "gee_sentinel1_vv" and "var a = 1;" in visto["c"]
    assert "error" in op_assets._scripts_remote_impl("push", "", "x", "", False, script_id="gee_sentinel1_vv")
    assert "error" in op_assets._scripts_remote_impl("push", "", "", "", False, script_id="no_existe")


def test_gee_run_code_nombre_nuevo_y_exploracion_sin_guardar(monkeypatch):
    monkeypatch.setattr(gee_recipes, "script_lang", lambda: "both")     # sin preferencia fija: decide el codigo
    monkeypatch.setattr(ee_session, "_get_ee", lambda: (MagicMock(), None))
    monkeypatch.setattr(ee_session, "_access_token", lambda ee: "tok")
    monkeypatch.setattr(gee_runner, "run_js", lambda code, **kw: {"ok": True})
    op_run_code._run_code_impl("print(1);", "js", None, "", "", 30.0, "", save=False)
    assert gee_recipes.list_scripts() == []                            # exploracion: nada en disco
    r = op_run_code._run_code_impl("print(2);", "js", None, "", "", 30.0, "", script_id="mi_analisis")
    assert r["saved_script"]["name"] == "mi_analisis" and r["saved_script"]["updated"] is False
    assert "error" in op_run_code._run_code_impl("print(3);", "js", None, "", "", 30.0, "", script_id="mi_analisis")
    assert [x["name"] for x in gee_recipes.list_scripts()] == ["mi_analisis"]


def test_codigo_distinto_queda_como_archivo_visible_sin_versiones():
    a = gee_recipes.save_run_code("x = 1", "py", workspace="Prueba2")
    b = gee_recipes.save_run_code("x = 2", "py", workspace="Prueba2")
    assert a["name"] != b["name"] and len(gee_recipes.list_scripts()) == 2      # todo a la vista
    assert not (gee_recipes.scripts_dir() / "_versions").exists()                # nada oculto


def test_gee_run_code_respeta_el_lenguaje_elegido_por_el_usuario(monkeypatch):
    monkeypatch.setattr(ee_session, "_get_ee", lambda: (MagicMock(), None))
    monkeypatch.setattr(ee_session, "_access_token", lambda ee: "tok")
    monkeypatch.setattr(gee_runner, "run_js", lambda code, **kw: {"ok": True})
    monkeypatch.setattr(gee_recipes, "script_lang", lambda: "js")
    res = op_run_code._run_code_impl("x = 1", "py", None, "", "", 30.0, "")
    assert res["required_lang"] == "js" and "JavaScript" in res["error"] and gee_recipes.list_scripts() == []
    assert op_run_code._run_code_impl("print(1);", "", None, "", "", 30.0, "")["lang"] == "js"      # sin lang: el del usuario
    monkeypatch.setattr(gee_recipes, "script_lang", lambda: "both")
    assert "error" not in op_run_code._run_code_impl("print(2);", "js", None, "", "", 30.0, "")      # 'both': decide el LLM


def test_download_table_gpkg_se_convierte_y_formato_invalido_falla_antes():
    import json as _j

    import geopandas as gpd

    gj = _j.dumps({"type": "FeatureCollection", "features": [{"type": "Feature", "properties": {"a": 1},
        "geometry": {"type": "Point", "coordinates": [-75.0, -10.0]}}]}).encode()
    raw = transfer._geojson_to_gpkg_bytes(gj, "capa")
    import os
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, "o.gpkg")
        open(p, "wb").write(raw)
        assert len(gpd.read_file(p)) == 1
    from atlasgeo_ai.builtin_mcps.gee.engine import exporter
    assert "gpkg" in exporter.TABLE_FORMATS and "xlsx" not in exporter.TABLE_FORMATS


def test_region_acepta_asset_de_gee_y_sigue_aceptando_archivo_local(monkeypatch, tmp_path):
    poly = {"type": "Polygon", "coordinates": [[[-75.5, -10.6], [-75.4, -10.6], [-75.4, -10.5], [-75.5, -10.5], [-75.5, -10.6]]]}
    ee = MagicMock()
    ee.FeatureCollection.return_value.limit.return_value.getInfo.return_value = {"features": [
        {"type": "Feature", "properties": {"nombre": "Shollet"}, "geometry": poly},
        {"type": "Feature", "properties": {"nombre": "Otro"}, "geometry": poly}]}
    monkeypatch.setattr(ee_session, "_get_ee", lambda: (ee, None))
    asset = "projects/proyecto1-340315/assets/AOI"
    assert regions._is_ee_asset_id(asset) and regions._is_ee_asset_id("users/yo/aoi")
    assert not regions._is_ee_asset_id("C:/datos/aoi.geojson") and not regions._is_ee_asset_id("{}") and not regions._is_ee_asset_id("")
    r, err = regions._resolve_region(None, asset, "")
    assert err is None and r["bbox"][0] == -75.5 and r["name"] == "AOI" and r["features"] >= 1
    r, err = regions._resolve_region(None, asset, "shollet")
    assert err is None and r["source"] == asset
    r, err = regions._resolve_region(None, asset, "noexiste")
    assert r is None and "noexiste" in err
    f = tmp_path / "a.geojson"                              # un archivo local sigue funcionando igual
    f.write_text(json.dumps({"type": "FeatureCollection", "features": [{"type": "Feature", "properties": {}, "geometry": poly}]}))
    r, err = regions._resolve_region(None, str(f), "")
    assert err is None and r["bbox"][0] == -75.5


def test_formula_de_indices_es_unica_entre_servidor_y_generador():
    """El codigo generado (index_expr) y el calculo del servidor (_index_image) dan el mismo numero."""
    import numpy as np

    class Img:
        def __init__(self, bands, cur=None):
            self.bands, self.cur = bands, cur

        def _v(self):
            return self.cur

        def select(self, n):
            return Img(self.bands, self.bands[n])

        def _o(self, o):
            return o.cur if isinstance(o, Img) else o

        def subtract(self, o): return Img(self.bands, self.cur - self._o(o))
        def add(self, o): return Img(self.bands, self.cur + self._o(o))
        def multiply(self, o): return Img(self.bands, self.cur * self._o(o))
        def divide(self, o): return Img(self.bands, self.cur / self._o(o))
        def rename(self, n): return self

        def normalizedDifference(self, pair):
            a, b = self.bands[pair[0]], self.bands[pair[1]]
            return Img(self.bands, (a - b) / (a + b))

    bands = {k: np.array([0.31, 0.12, 0.45]) + i / 20 for i, k in enumerate(("nir", "red", "green", "blue", "swir", "swir2"))}
    for name in gee_recipes.INDICES:
        img = Img(bands)
        generado = eval(gee_recipes.index_expr(name), {"img": img})          # noqa: S307 - expresion propia del modulo
        servidor = imagery._index_image(None, img, name)
        assert np.allclose(generado.cur, servidor.cur), name
    with pytest.raises(ValueError):
        gee_recipes.index_expr("nada")
