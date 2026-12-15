"""Capas del visor del mapa: los vectores y rasters de un workspace se listan y se entregan listos para dibujar (GeoJSON
WGS84 o PNG con simbologia) sin escribir nada, y nunca se lee fuera del workspace."""
from __future__ import annotations

import base64
import io

import geopandas as gpd
import numpy as np
import pytest
from fastapi.testclient import TestClient
from shapely.geometry import box

from atlasgeo_ai.builtin_mcps.geo_env import use_bundled_geo_data
from atlasgeo_ai.tools import raster_preview


def _tif(path, bands, nodata=None):
    use_bundled_geo_data()
    import rasterio
    from rasterio.transform import from_origin

    data = np.stack(bands).astype("float32")
    with rasterio.open(path, "w", driver="GTiff", width=data.shape[2], height=data.shape[1], count=data.shape[0],
                       dtype="float32", crs="EPSG:32718", transform=from_origin(450000, 8850000, 30, 30),
                       nodata=nodata) as dst:
        dst.write(data)


@pytest.fixture()
def ws(tmp_path, monkeypatch):
    from atlasgeo_ai.views.webui.routes import map_layers
    from atlasgeo_ai.workspaces import workspace

    root = tmp_path / "ws"
    (root / "outputs").mkdir(parents=True)
    ramp = np.tile(np.linspace(-1, 1, 100), (30, 1))       # cada valor = 1 % de los pixeles
    ramp[0, :5] = -9999                                                   # sin dato: transparente
    _tif(root / "outputs" / "ndvi.tif", [ramp], nodata=-9999)
    _tif(root / "outputs" / "rgb.tif", [ramp, ramp * 0.5, -ramp])
    gpd.GeoDataFrame({"nombre": ["a", "b"]}, geometry=[box(-75.5, -10.6, -75.4, -10.5), box(-75.4, -10.6, -75.3, -10.5)],
                     crs="EPSG:4326").to_file(root / "outputs" / "zonas.gpkg", layer="zonas")
    catalog = {"vectores": [{"path": "outputs\\zonas.gpkg"}], "bases_datos_espaciales": [],
               "rasters": [{"path": "outputs\\ndvi.tif"}, {"path": "outputs\\rgb.tif"}, {"path": "outputs\\nota.txt"}]}
    monkeypatch.setattr(map_layers, "workspace_roots", lambda **k: {"ws": root.resolve()})
    monkeypatch.setattr(workspace, "get_catalog", lambda name: {"catalog": catalog})
    from atlasgeo_ai.views.webui import server

    return root, TestClient(server.app)


def _png(data_url):
    from PIL import Image

    return np.asarray(Image.open(io.BytesIO(base64.b64decode(data_url.split(",", 1)[1]))))


def test_una_banda_con_paleta_y_sin_dato_transparente(ws):
    root, _ = ws
    out = raster_preview.render(root / "outputs" / "ndvi.tif", palette="vegetacion")
    img = _png(out["image"])
    assert out["bands"] == [1] and out["band_count"] == 1 and img.shape[2] == 4
    assert -1 < out["vmin"] < out["vmax"] < 1                                         # percentiles 2-98 automaticos
    assert (img[..., 3] == 0).any() and (img[..., 3] == 255).any()                     # nodata y borde transparentes
    s, w = out["bounds"][0]
    assert -11 < s < -10 and -76 < w < -75                                             # UTM 18S -> WGS84
    fijo = raster_preview.render(root / "outputs" / "ndvi.tif", vmin=0, vmax=0.5)
    assert (fijo["vmin"], fijo["vmax"]) == (0, 0.5)
    with pytest.raises(raster_preview.PreviewError, match="1 banda"):
        raster_preview.render(root / "outputs" / "ndvi.tif", bands=[2])


def test_rgb_y_tamano_acotado(ws):
    root, _ = ws
    out = raster_preview.render(root / "outputs" / "rgb.tif", bands=[1, 2, 3], max_side=64)
    assert out["palette"] == "" and max(out["size"]) <= 64


def test_rutas_del_visor_solo_dentro_del_workspace(ws):
    root, client = ws
    listed = client.get("/api/map/workspace-layers", params={"workspace": "ws"}).json()
    assert [v["layer"] for v in listed["vectors"]] == ["zonas"]
    assert [r["path"] for r in listed["rasters"]] == ["outputs\\ndvi.tif", "outputs\\rgb.tif"]   # solo rasters
    vec = client.post("/api/map/vector", json={"workspace": "ws", **listed["vectors"][0]}).json()
    assert vec["features"] == 2 and vec["geojson"]["type"] == "FeatureCollection"
    ras = client.post("/api/map/raster", json={"workspace": "ws", "path": "outputs/ndvi.tif", "palette": "agua"}).json()
    assert ras["palette"] == "agua" and ras["image"].startswith("data:image/png;base64,")
    fuera = client.post("/api/map/raster", json={"workspace": "ws", "path": "../fuera.tif"})
    assert fuera.status_code == 400 and "dentro del workspace" in fuera.json()["error"]
    otro = client.post("/api/map/vector", json={"workspace": "otro", "path": "outputs/zonas.gpkg"})
    assert otro.status_code == 400
    antes = sorted(p.name for p in (root / "outputs").iterdir())
    client.post("/api/map/raster", json={"workspace": "ws", "path": "outputs/rgb.tif"})
    assert sorted(p.name for p in (root / "outputs").iterdir()) == antes                  # no escribe nada


def test_inspector_lee_el_pixel_del_archivo(ws):
    """El valor sale del archivo a su resolucion original; fuera del raster o sin dato no inventa nada."""
    root, client = ws
    ramp = raster_preview.sample(root / "outputs" / "ndvi.tif", -75.44, -10.405)      # dentro de la rampa sintetica
    assert ramp["inside"] is True and -1 <= ramp["values"]["b1"] <= 1
    assert raster_preview.sample(root / "outputs" / "ndvi.tif", -60, -10) == {"inside": False, "values": {}}
    rgb = client.post("/api/map/inspect", json={"workspace": "ws", "path": "outputs/rgb.tif", "lat": -10.405,
                                                "lon": -75.44}).json()
    assert list(rgb["values"]) == ["b1", "b2", "b3"]
    assert client.post("/api/map/inspect", json={"workspace": "ws", "path": "../x.tif", "lat": 0, "lon": 0}).status_code == 400
