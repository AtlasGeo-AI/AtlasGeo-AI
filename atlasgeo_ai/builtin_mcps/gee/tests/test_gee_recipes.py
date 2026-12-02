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

import json
import shutil
import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))

gpd = pytest.importorskip("geopandas")
shp = pytest.importorskip("shapely.geometry")

from atlasgeo_ai.builtin_mcps.gee.engine import ee_session, op_run_code, regions, transfer  # noqa: E402
from atlasgeo_ai.tools import gee_runner  # noqa: E402
from atlasgeo_ai.tools import gee_auth, gee_recipes  # noqa: E402


@pytest.fixture(autouse=True)
def _perfil(tmp_path, monkeypatch):
    monkeypatch.setenv("ATLASGEO_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(gee_auth, "credentials_path", lambda: tmp_path / "cred")
    monkeypatch.setattr(gee_auth, "installed", lambda: True)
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


# ----------------------------- recetas -----------------------------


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


def test_vista_incluye_mapa_codigo_y_scripts(client):
    html = client.get("/api/view/gee").json()["html"]
    for needle in ("gee-map", "gee-code-pre", "gee-repo-list", "gee-asset", "gee-asset-unuse", "gee-ws-list", "gee-ws-target", "gee-exports", "gee-asset-drop", "gee-left-assets", "gee-left-scripts"):
        assert needle in html
    assert "Vista previa" not in html and "Instala earthengine" not in html and "gee-cloud" not in html and "gee-recipes" not in html and "gee-scripts\"" not in html   # sin recetas de fabrica
    assert "gee-filter" not in html and "gee-upload" not in html            # el area sale del workspace
    # la conexion (cuenta, proyecto, cliente JS y repositorio) ya no esta aqui: vive en Sistema > Configuración
    assert "gee-install-js" not in html and 'id="gee-login"' not in html and 'data-goto="config"' in html
    cfg = client.get("/api/view/config").json()["html"]
    assert "gee-install-js" in cfg and 'id="gee-login"' in cfg and 'id="gee-repo-save"' in cfg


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


def test_gee_run_code_respeta_el_lenguaje_elegido_por_el_usuario(monkeypatch):
    monkeypatch.setattr(ee_session, "_get_ee", lambda: (MagicMock(), None))
    monkeypatch.setattr(ee_session, "_access_token", lambda ee: "tok")
    monkeypatch.setattr(gee_runner, "run_js", lambda code, **kw: {"ok": True})
    monkeypatch.setattr(gee_recipes, "script_lang", lambda: "js")
    res = op_run_code._run_code_impl("x = 1", "py", None, "", "", 30.0, "")
    assert res["required_lang"] == "js" and "JavaScript" in res["error"]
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


