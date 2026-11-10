# ==============================================================================
# SCRIPT_ID: remote_sensing_f4_tests
# DESCRIPTION: Tests de las tools nuevas de sensores remotos (F4) con rasters
#   sinteticos (GeoTIFF en tmp_path, sin red): recorte por bbox WGS84 con
#   reproyeccion, descarga (copia recortada) y mascara de nubes. Sin LLM.
# INPUTS: {}
# OUTPUTS: {"asserts": "cobertura de _clip_raster_impl/_download_assets_impl/_apply_cloud_mask_impl"}
# DEPENDENCIES: [pytest, numpy, rasterio]
# EPSG_TARGET: 32718 (sintetico)
# ==============================================================================

from __future__ import annotations

import sys
from pathlib import Path

import pytest

np = pytest.importorskip("numpy")
rasterio = pytest.importorskip("rasterio")

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))

from rasterio.transform import from_origin  # noqa: E402

from atlasgeo_ai.builtin_mcps.remote_sensing import raster  # noqa: E402


def _write(path: Path, arr, epsg: int | None = 32718, origin=(500000.0, 8600000.0), res=10.0) -> str:
    arr = np.asarray(arr, dtype="float32")
    with rasterio.open(
        path, "w", driver="GTiff", height=arr.shape[0], width=arr.shape[1], count=1, dtype="float32",
        crs=f"EPSG:{epsg}" if epsg else None, transform=from_origin(origin[0], origin[1], res, res),
    ) as dst:
        dst.write(arr, 1)
    return str(path)


def _read(path: str):
    with rasterio.open(path) as src:
        return src.read(1), src


def _write_dn(path: Path, arr, nodata=None) -> str:
    arr = np.asarray(arr, dtype="uint16")
    with rasterio.open(
        path, "w", driver="GTiff", height=arr.shape[0], width=arr.shape[1], count=1, dtype="uint16",
        crs="EPSG:32718", transform=from_origin(500000.0, 8600000.0, 10.0, 10.0), nodata=nodata,
    ) as dst:
        dst.write(arr, 1)
    return str(path)


def test_clip_raster_con_bbox_wgs84(tmp_path):
    grid = np.arange(100, dtype="float32").reshape(10, 10)
    src = _write(tmp_path / "full.tif", grid)
    with rasterio.open(src) as s:
        from rasterio.warp import transform_bounds

        left, bottom, right, top = s.bounds
        # bbox WGS84 que cubre solo la esquina superior izquierda (~5x5 px)
        w = transform_bounds(s.crs, "EPSG:4326", left, top - 50, left + 50, top)
    res = raster._clip_raster_impl(src, str(tmp_path / "clip.tif"), list(w))
    assert "error" not in res, res
    arr, cs = _read(res["output_path"])
    assert 4 <= arr.shape[0] <= 7 and 4 <= arr.shape[1] <= 7
    assert cs.crs.to_epsg() == 32718


def test_clip_raster_errores(tmp_path):
    src = _write(tmp_path / "full.tif", np.ones((4, 4)))
    assert "min < max" in raster._clip_raster_impl(src, str(tmp_path / "o.tif"), [1, 1, 0, 0])["error"]
    assert "No existe" in raster._clip_raster_impl(str(tmp_path / "no.tif"), str(tmp_path / "o.tif"), [0, 0, 1, 1])["error"]
    assert "sobrescriben" in raster._clip_raster_impl(src, src, [-80, -10, -70, 0])["error"]
    # bbox lejos del raster
    assert "error" in raster._clip_raster_impl(src, str(tmp_path / "o.tif"), [10, 10, 11, 11])


def test_download_assets_recorta_y_no_sobrescribe(tmp_path):
    a = _write(tmp_path / "red_full.tif", np.ones((10, 10)))
    out = tmp_path / "descarga"
    res = raster._download_assets_impl({"red": a}, str(out))
    assert res["downloaded"] == 1 and (out / "red.tif").is_file()
    again = raster._download_assets_impl({"red": a}, str(out))
    assert again["assets"]["red"]["status"] == "omitido"
    bad = raster._download_assets_impl({"nir": str(tmp_path / "nope.tif")}, str(out))
    assert bad["assets"]["nir"]["status"] == "error"
    assert "assets" in raster._download_assets_impl({}, str(out))["error"]


# ------------------------------------------------------------------ F8: máscara de nubes SCL


def test_apply_cloud_mask_remuestrea_scl_y_enmascara(tmp_path):
    band = _write(tmp_path / "b04.tif", np.full((4, 4), 0.3), res=10.0)
    scl_arr = np.array([[4, 8], [4, 9]], dtype="float32")     # SCL 2x2 a 20 m sobre la banda 4x4 a 10 m
    scl = _write(tmp_path / "scl.tif", scl_arr, res=20.0)
    res = raster._apply_cloud_mask_impl(band, scl, str(tmp_path / "b04_masked.tif"))
    assert res["masked_pixels"] == 8 and res["masked_pct"] == 50.0      # 2 celdas SCL x 4 px
    arr, _ = _read(res["output_path"])
    assert np.isnan(arr[0:2, 2:4]).all() and np.isnan(arr[2:4, 2:4]).all()
    assert np.allclose(arr[:, 0:2], 0.3)


def test_apply_cloud_mask_clases_personalizadas_y_errores(tmp_path):
    band = _write(tmp_path / "b.tif", np.ones((2, 2)))
    scl = _write(tmp_path / "s.tif", np.array([[3, 4], [4, 4]], dtype="float32"), res=10.0)
    res = raster._apply_cloud_mask_impl(band, scl, str(tmp_path / "o.tif"), mask_classes=[4])
    assert res["masked_pixels"] == 3 and res["masked_classes"] == [4]
    assert "sobrescriben" in raster._apply_cloud_mask_impl(band, scl, band)["error"]
    assert "No existe" in raster._apply_cloud_mask_impl(str(tmp_path / "no.tif"), scl, str(tmp_path / "x.tif"))["error"]


# ------------------------------------------------------------------ tanda A


def test_download_assets_no_deja_part_ni_tif_a_medias(tmp_path, monkeypatch):
    src = _write(tmp_path / "src.tif", np.ones((4, 4)))
    out = tmp_path / "out"
    res = raster._download_assets_impl({"red": src}, str(out))
    assert res["downloaded"] == 1 and not list(out.glob("*.part"))

    def boom(*a, **k):
        raise RuntimeError("corte")

    monkeypatch.setattr(raster.rasterio, "open", boom)
    bad = raster._download_assets_impl({"nir": src}, str(out))
    assert bad["assets"]["nir"]["status"] == "error" and not (out / "nir.tif").exists()


def test_mascara_scl_por_defecto_es_la_misma_que_gee():
    from atlasgeo_ai.tools.gee_recipes import SCL_MASK_CLASSES, to_py
    assert tuple(raster._SCL_MASK_DEFAULT) == SCL_MASK_CLASSES == (3, 8, 9, 10)
    code = to_py({"sensor": "sentinel2", "date_start": "2024-01-01", "date_end": "2024-02-01", "index": "ndvi"},
                 {"type": "Point", "coordinates": [0, 0]})
    assert "scl.neq(3).And(scl.neq(8)).And(scl.neq(9)).And(scl.neq(10))" in code
