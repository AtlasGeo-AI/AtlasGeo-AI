# ==============================================================================
# SCRIPT_ID: remote_sensing_mejoras_tests
# DESCRIPTION: Tests de las mejoras de sensores remotos: recorte que cubre el bbox
#   (bandas de 10 m y 20 m alineadas), merge_rasters, asset_info (scale/offset
#   de STAC), cobertura por tile y descarga en paralelo. Rasters sinteticos, sin red.
# INPUTS: {}
# OUTPUTS: {"asserts": "cobertura de _clip_raster_impl/_merge_rasters_impl/_raster_info"}
# DEPENDENCIES: [pytest, numpy, rasterio]
# EPSG_TARGET: 32718 (sintetico)
# ==============================================================================

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

np = pytest.importorskip("numpy")
rasterio = pytest.importorskip("rasterio")

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))

from rasterio.transform import from_origin  # noqa: E402

from atlasgeo_ai.builtin_mcps.remote_sensing import catalog, raster  # noqa: E402


def _write(path: Path, arr, res=10.0, origin=(500000.0, 8600000.0), epsg=32718, nodata=None) -> str:
    arr = np.asarray(arr, dtype="float32")
    with rasterio.open(
        path, "w", driver="GTiff", height=arr.shape[0], width=arr.shape[1], count=1, dtype="float32",
        crs=f"EPSG:{epsg}", transform=from_origin(origin[0], origin[1], res, res), nodata=nodata,
    ) as dst:
        dst.write(arr, 1)
    return str(path)


def test_merge_une_dos_tiles(tmp_path):
    a = _write(tmp_path / "a.tif", np.full((4, 4), 1.0), origin=(500000.0, 8600000.0))
    b = _write(tmp_path / "b.tif", np.full((4, 4), 3.0), origin=(500040.0, 8600000.0))   # a la derecha
    res = raster._merge_rasters_impl([a, b], str(tmp_path / "m.tif"))
    assert "error" not in res, res
    assert res["shape"] == [4, 8] and res["inputs"] == 2
    with rasterio.open(res["output_path"]) as src:
        data = src.read(1)
    assert data[0, 0] == 1.0 and data[0, -1] == 3.0


def test_merge_valida_entradas(tmp_path):
    a = _write(tmp_path / "a.tif", np.ones((2, 2)))
    assert "al menos 2" in raster._merge_rasters_impl([a], str(tmp_path / "m.tif"))["error"]
    assert "No existe" in raster._merge_rasters_impl([a, str(tmp_path / "x.tif")], str(tmp_path / "m.tif"))["error"]
    assert "nunca se sobrescriben" in raster._merge_rasters_impl([a, a], a)["error"]


def test_raster_info_lee_raster_bands():
    asset = SimpleNamespace(extra_fields={"raster:bands": [{"scale": 0.0001, "offset": -0.1, "nodata": 0, "x": 1}]})
    assert catalog._raster_info(asset) == {"scale": 0.0001, "offset": -0.1, "nodata": 0}
    assert catalog._raster_info(SimpleNamespace(extra_fields={})) == {}
    assert catalog._raster_info(SimpleNamespace(extra_fields={"raster:bands": "raro"})) == {}


def test_raster_info_no_repite_offset_ya_aplicado():
    # Earth Search: DN con el offset ya restado pero raster:bands sigue diciendo -0.1 (visto en vivo, 18LUP 2024).
    asset = SimpleNamespace(extra_fields={"raster:bands": [{"scale": 0.0001, "offset": -0.1, "nodata": 0}]})
    info = catalog._raster_info(asset, {"earthsearch:boa_offset_applied": True})
    assert info["offset"] == 0.0 and info["scale"] == 0.0001 and "offset_note" in info
    assert catalog._raster_info(asset, {"earthsearch:boa_offset_applied": False})["offset"] == -0.1
    assert catalog._raster_info(asset, {})["offset"] == -0.1


def test_descarga_en_paralelo_mantiene_resultados_por_banda(tmp_path):
    src_a = _write(tmp_path / "src_a.tif", np.ones((4, 4)))
    src_b = _write(tmp_path / "src_b.tif", np.full((4, 4), 2.0))
    out = tmp_path / "out"
    res = raster._download_assets_impl({"red": src_a, "nir": src_b, "mala": str(tmp_path / "no.tif")}, str(out))
    assert res["downloaded"] == 2
    assert res["assets"]["red"]["status"] == "ok" and res["assets"]["nir"]["status"] == "ok"
    assert res["assets"]["mala"]["status"] == "error"
    again = raster._download_assets_impl({"red": src_a}, str(out))
    assert again["assets"]["red"]["status"] == "omitido"


def test_recorte_cubre_el_bbox_hacia_afuera(tmp_path):
    # 10x10 px de 10 m con origen (500000, 8600000). Un bbox que toca medio pixel por cada lado debe
    # incluir esos pixeles completos (antes se redondeaba y se podia perder el borde).
    src = _write(tmp_path / "src.tif", np.arange(100).reshape(10, 10))
    res = raster._clip_raster_impl(src, str(tmp_path / "c.tif"), [500014.0, 8599956.0, 500036.0, 8599984.0], "EPSG:32718")
    assert res["shape"] == [4, 3], res          # filas 1..4 y columnas 1..3
    # Un bbox alineado exacto a la grilla no crece.
    res = raster._clip_raster_impl(src, str(tmp_path / "d.tif"), [500010.0, 8599960.0, 500030.0, 8599980.0], "EPSG:32718")
    assert res["shape"] == [2, 2], res


def test_bandas_10m_y_20m_recortadas_con_el_mismo_bbox_quedan_alineadas(tmp_path):
    nir_full = _write(tmp_path / "nir_full.tif", np.full((40, 40), 0.5), res=10.0)
    swir_full = _write(tmp_path / "swir_full.tif", np.full((20, 20), 0.1), res=20.0)
    bbox = [500013.0, 8599727.0, 500251.0, 8599969.0]   # desalineado con ambas grillas
    nir = raster._clip_raster_impl(nir_full, str(tmp_path / "nir.tif"), bbox, "EPSG:32718")["output_path"]
    swir = raster._clip_raster_impl(swir_full, str(tmp_path / "swir.tif"), bbox, "EPSG:32718")["output_path"]
    # La banda de 20 m debe CONTENER a la de 10 m: si no, al remuestrearla queda un borde sin dato.
    with rasterio.open(nir) as fina, rasterio.open(swir) as gruesa:
        f, g = fina.bounds, gruesa.bounds
    assert g.left <= f.left and g.bottom <= f.bottom and g.right >= f.right and g.top >= f.top


def test_coverage_info_tile_y_cobertura():
    dentro = catalog._coverage_info({"grid:code": "MGRS-18LUP"}, [-76.8, -10.9, -75.8, -9.9], [-76.3, -10.72, -76.22, -10.66])
    assert dentro == {"tile": "MGRS-18LUP", "covers_bbox": True}
    fuera = catalog._coverage_info({"s2:mgrs_tile": "17LRK"}, [-78.27, -10.03, -77.26, -9.03], [-77.3, -9.6, -77.22, -9.56])
    assert fuera == {"tile": "17LRK", "covers_bbox": False}
    landsat = catalog._coverage_info({"landsat:wrs_path": "007", "landsat:wrs_row": "068"}, None, [0.0, 0.0, 1.0, 1.0])
    assert landsat == {"tile": "WRS2-007068"}
