# ==============================================================================
# SCRIPT_ID: remote_sensing_f4_tests
# DESCRIPTION: Tests de las tools nuevas de sensores remotos (F4) con rasters
#   sinteticos (GeoTIFF en tmp_path, sin red): indices multibanda, recorte por
#   bbox WGS84 con reproyeccion, descarga (copia recortada) y deteccion de
#   cambios. Sin LLM.
# INPUTS: {}
# OUTPUTS: {"asserts": "cobertura de _compute_spectral_index_impl/_clip_raster_impl/..."}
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

from atlasgeo_ai.builtin_mcps.remote_sensing import server as rs  # noqa: E402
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


def test_ndvi_por_compute_spectral_index(tmp_path):
    red = _write(tmp_path / "red.tif", np.full((4, 4), 0.1))
    nir = _write(tmp_path / "nir.tif", np.full((4, 4), 0.5))
    res = raster._compute_spectral_index_impl("ndvi", {"red": red, "nir": nir}, str(tmp_path / "ndvi.tif"))
    assert res["index"] == "ndvi" and res["mean"] == pytest.approx((0.5 - 0.1) / 0.6, abs=1e-3)
    arr, _ = _read(res["output_path"])
    assert arr.shape == (4, 4)


@pytest.mark.parametrize(
    "index,bands,expected",
    [
        ("ndwi", {"green": 0.4, "nir": 0.1}, 0.6),
        ("nbr", {"nir": 0.5, "swir2": 0.1}, 0.6667),
        ("evi", {"nir": 0.5, "red": 0.1, "blue": 0.05}, 2.5 * 0.4 / (0.5 + 0.6 - 0.375 + 1)),
        ("ndre", {"nir": 0.6, "rededge": 0.3}, 0.3333),
    ],
)
def test_otros_indices(tmp_path, index, bands, expected):
    paths = {n: _write(tmp_path / f"{n}.tif", np.full((3, 3), v)) for n, v in bands.items()}
    res = raster._compute_spectral_index_impl(index, paths, str(tmp_path / f"{index}.tif"))
    assert res["mean"] == pytest.approx(expected, abs=1e-3)


def test_indice_valida_bandas_y_tamanos(tmp_path):
    a = _write(tmp_path / "a.tif", np.ones((3, 3)))
    b = _write(tmp_path / "b.tif", np.ones((4, 4)))
    assert "faltan" in raster._compute_spectral_index_impl("ndvi", {"red": a})["error"]
    assert "no soportado" in raster._compute_spectral_index_impl("foo", {})["error"]
    assert "tamaños distintos" in raster._compute_spectral_index_impl("ndvi", {"red": a, "nir": b})["error"]
    assert "No existe" in raster._compute_spectral_index_impl("ndvi", {"red": a, "nir": str(tmp_path / "x.tif")})["error"]


def test_scale_offset_aplican_reflectancia(tmp_path):
    red = _write(tmp_path / "red.tif", np.full((2, 2), 1000.0))
    nir = _write(tmp_path / "nir.tif", np.full((2, 2), 5000.0))
    res = raster._compute_spectral_index_impl("savi", {"red": red, "nir": nir}, str(tmp_path / "s.tif"),
                                          scale=0.0001, offset=0.0)
    assert res["mean"] == pytest.approx(((0.5 - 0.1) / (0.5 + 0.1 + 0.5)) * 1.5, abs=1e-3)


def _write_dn(path: Path, arr, nodata=None) -> str:
    arr = np.asarray(arr, dtype="uint16")
    with rasterio.open(
        path, "w", driver="GTiff", height=arr.shape[0], width=arr.shape[1], count=1, dtype="uint16",
        crs="EPSG:32718", transform=from_origin(500000.0, 8600000.0, 10.0, 10.0), nodata=nodata,
    ) as dst:
        dst.write(arr, 1)
    return str(path)


def test_nodata_declarado_no_recibe_scale_offset(tmp_path):
    # Sentinel-2: DN 0 es NoData; con offset=-0.1 ese 0 contaminaba el indice si se leia como reflectancia.
    red = np.full((2, 3), 1500); red[0, 0] = 0
    nir = np.full((2, 3), 4000); nir[0, 0] = 0
    r = _write_dn(tmp_path / "red.tif", red, nodata=0)
    n = _write_dn(tmp_path / "nir.tif", nir, nodata=0)
    res = raster._compute_spectral_index_impl("ndvi", {"red": r, "nir": n}, str(tmp_path / "ndvi.tif"),
                                          scale=0.0001, offset=-0.1)
    arr, _ = _read(res["output_path"])
    assert np.isnan(arr[0, 0]) and res["nodata_pixel_count"] == 1
    assert res["mean"] == pytest.approx((0.3 - 0.05) / (0.3 + 0.05), abs=1e-3)


def test_nodata_indicado_por_parametro_cuando_el_archivo_no_lo_declara(tmp_path):
    red = np.full((2, 2), 1500); red[1, 1] = 0
    nir = np.full((2, 2), 4000); nir[1, 1] = 0
    r = _write_dn(tmp_path / "red.tif", red)
    n = _write_dn(tmp_path / "nir.tif", nir)
    res = raster._compute_spectral_index_impl("ndvi", {"red": r, "nir": n}, str(tmp_path / "o.tif"),
                                          scale=0.0001, offset=-0.1, nodata=0)
    assert res["nodata_pixel_count"] == 1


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


def test_change_detection_clasifica_y_reporta_hectareas(tmp_path):
    before = _write(tmp_path / "b.tif", np.full((10, 10), 0.6))
    after_arr = np.full((10, 10), 0.6)
    after_arr[:2, :] = 0.2      # 20 px pérdida
    after_arr[8:, :5] = 0.9     # 10 px ganancia
    after = _write(tmp_path / "a.tif", after_arr)
    res = raster._change_detection_impl(before, after, str(tmp_path / "cambio.tif"), threshold=0.1)
    assert res["loss_pct"] == 20.0 and res["gain_pct"] == 10.0 and res["no_change_pct"] == 70.0
    assert res["loss_ha"] == pytest.approx(20 * 100 / 10000)  # px 10x10 m
    with rasterio.open(res["output_path"]) as d:
        assert d.count == 2
        assert set(np.unique(d.read(2))) == {-1.0, 0.0, 1.0}


def test_change_detection_tamanos_distintos(tmp_path):
    a = _write(tmp_path / "a.tif", np.ones((3, 3)))
    b = _write(tmp_path / "b.tif", np.ones((4, 4)))
    assert "tamaños distintos" in raster._change_detection_impl(a, b)["error"]
    assert "threshold" in raster._change_detection_impl(a, a, threshold=0)["error"]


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


def test_nbr_usa_swir2_y_no_es_ndmi(tmp_path):
    nir = _write(tmp_path / "nir.tif", np.full((2, 2), 0.5))
    swir = _write(tmp_path / "swir.tif", np.full((2, 2), 0.3))
    swir2 = _write(tmp_path / "swir2.tif", np.full((2, 2), 0.1))
    nbr = raster._compute_spectral_index_impl("nbr", {"nir": nir, "swir2": swir2, "swir": swir}, str(tmp_path / "nbr.tif"))
    ndmi = raster._compute_spectral_index_impl("ndmi", {"nir": nir, "swir": swir}, str(tmp_path / "ndmi.tif"))
    assert nbr["mean"] != ndmi["mean"] and nbr["bands_used"].keys() == {"nir", "swir2"}
    assert "swir2" in raster._compute_spectral_index_impl("nbr", {"nir": nir, "swir": swir})["error"]


def test_compute_index_legado_delega_y_respeta_nodata(tmp_path):
    import asyncio
    red_arr = np.full((3, 3), 0.1)
    red_arr[0, 0] = 0.0
    nir_arr = np.full((3, 3), 0.5)
    nir_arr[0, 0] = 0.0                                   # nir+red = 0 -> NoData, no 0 ni inf
    red = _write(tmp_path / "red.tif", red_arr)
    nir = _write(tmp_path / "nir.tif", nir_arr)
    res = asyncio.run(rs.compute_index(red, nir, "ndvi", str(tmp_path / "o.tif")))
    assert res["nodata_pixel_count"] == 1 and res["mean"] == pytest.approx(0.6667, abs=1e-3)
    sin_salida = asyncio.run(rs.compute_index(red, nir, "savi"))
    assert sin_salida["output_path"].endswith("red_savi.tif")


def test_salida_por_defecto_de_urls_va_al_perfil(tmp_path, monkeypatch):
    monkeypatch.setenv("ATLASGEO_HOME", str(tmp_path / "home"))
    out = raster._default_index_output("https://x.test/cogs/B04.tif?sig=abc", "ndvi")
    assert Path(out).parent == tmp_path / "home" / "remote_sensing" and Path(out).name == "B04_ndvi.tif"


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


def test_change_detection_rechaza_otra_grilla_y_respeta_nodata(tmp_path):
    a = _write(tmp_path / "a.tif", np.ones((4, 4)))
    b = _write(tmp_path / "b.tif", np.ones((4, 4)), origin=(600000.0, 8600000.0))      # mismo tamaño, otro extent
    assert "grilla" in raster._change_detection_impl(a, b)["error"]
    c = _write(tmp_path / "c.tif", np.ones((4, 4)), epsg=32719)
    assert "grilla" in raster._change_detection_impl(a, c)["error"]
    # NoData declarado no es pérdida
    before = np.full((4, 4), 0.6, dtype="float32")
    after = np.full((4, 4), 0.6, dtype="float32")
    after[0, :] = -9999.0
    pb = tmp_path / "nb.tif"
    pa = tmp_path / "na.tif"
    for path, arr in ((pb, before), (pa, after)):
        with rasterio.open(path, "w", driver="GTiff", height=4, width=4, count=1, dtype="float32",
                           crs="EPSG:32718", transform=from_origin(500000.0, 8600000.0, 10.0, 10.0),
                           nodata=-9999.0) as dst:
            dst.write(arr, 1)
    res = raster._change_detection_impl(str(pb), str(pa), str(tmp_path / "ch.tif"), threshold=0.1)
    assert res["valid_pixels"] == 12 and res["loss_pct"] == 0.0


def test_mascara_scl_por_defecto_es_la_misma_que_gee():
    from atlasgeo_ai.tools.gee_recipes import SCL_MASK_CLASSES, to_py
    assert tuple(raster._SCL_MASK_DEFAULT) == SCL_MASK_CLASSES == (3, 8, 9, 10)
    code = to_py({"sensor": "sentinel2", "date_start": "2024-01-01", "date_end": "2024-02-01", "index": "ndvi"},
                 {"type": "Point", "coordinates": [0, 0]})
    assert "scl.neq(3).And(scl.neq(8)).And(scl.neq(9)).And(scl.neq(10))" in code
