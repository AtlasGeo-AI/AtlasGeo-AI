# ==============================================================================
# SCRIPT_ID: remote_sensing_mejoras_tests
# DESCRIPTION: Tests de las mejoras de sensores remotos: remuestreo automatico de
#   bandas de distinta resolucion (SWIR 20 m + NIR 10 m), merge_rasters,
#   asset_info (scale/offset de STAC), compute_index con URL/escala y descarga
#   en paralelo. Rasters sinteticos, sin red.
# INPUTS: {}
# OUTPUTS: {"asserts": "cobertura de _compute_spectral_index_impl/_merge_rasters_impl/_raster_info"}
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

from atlasgeo_ai.builtin_mcps.remote_sensing import server as rs  # noqa: E402
from atlasgeo_ai.builtin_mcps.remote_sensing import catalog, raster  # noqa: E402


def _write(path: Path, arr, res=10.0, origin=(500000.0, 8600000.0), epsg=32718, nodata=None) -> str:
    arr = np.asarray(arr, dtype="float32")
    with rasterio.open(
        path, "w", driver="GTiff", height=arr.shape[0], width=arr.shape[1], count=1, dtype="float32",
        crs=f"EPSG:{epsg}", transform=from_origin(origin[0], origin[1], res, res), nodata=nodata,
    ) as dst:
        dst.write(arr, 1)
    return str(path)


def test_swir_20m_con_nir_10m_se_remuestrea(tmp_path):
    nir = _write(tmp_path / "nir.tif", np.full((8, 8), 0.5), res=10.0)
    swir = _write(tmp_path / "swir.tif", np.full((4, 4), 0.1), res=20.0)   # misma zona, mitad de resolución
    res = raster._compute_spectral_index_impl("ndmi", {"nir": nir, "swir": swir}, str(tmp_path / "ndmi.tif"))
    assert "error" not in res, res
    assert res["shape"] == [8, 8] and res["resampled_bands"] == ["swir"]
    assert res["mean"] == pytest.approx((0.5 - 0.1) / 0.6, abs=1e-3)


def test_misma_resolucion_distinta_forma_sigue_siendo_error(tmp_path):
    a = _write(tmp_path / "a.tif", np.ones((3, 3)))
    b = _write(tmp_path / "b.tif", np.ones((4, 4)))
    err = raster._compute_spectral_index_impl("ndvi", {"red": a, "nir": b})["error"]
    assert "tamaños distintos" in err and "mismo bbox" in err


def test_distinta_resolucion_pero_otra_zona_es_error(tmp_path):
    nir = _write(tmp_path / "nir.tif", np.full((8, 8), 0.5), res=10.0)
    lejos = _write(tmp_path / "swir.tif", np.full((4, 4), 0.1), res=20.0, origin=(600000.0, 8600000.0))
    err = raster._compute_spectral_index_impl("ndmi", {"nir": nir, "swir": lejos})["error"]
    assert "extensiones distintas" in err


def test_compute_index_acepta_scale_y_offset(tmp_path):
    red = _write(tmp_path / "red.tif", np.full((2, 2), 1000.0))
    nir = _write(tmp_path / "nir.tif", np.full((2, 2), 5000.0))
    plain = raster._compute_spectral_index_impl("savi", {"red": red, "nir": nir}, str(tmp_path / "p.tif"))
    scaled = raster._compute_spectral_index_impl(
        "savi", {"red": red, "nir": nir}, str(tmp_path / "s.tif"), 0.0001, -0.1)
    assert plain["mean"] != pytest.approx(scaled["mean"], abs=1e-3)


def test_compute_index_tool_pasa_escala(tmp_path):
    import asyncio

    red = _write(tmp_path / "red.tif", np.full((2, 2), 1000.0))
    nir = _write(tmp_path / "nir.tif", np.full((2, 2), 5000.0))
    res = asyncio.run(rs.compute_index(red, nir, "savi", str(tmp_path / "o.tif"), scale=0.0001, offset=-0.1))
    assert res["mean"] == pytest.approx(((0.4 - 0.0) / (0.4 + 0.0 + 0.5)) * 1.5, abs=1e-3)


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


def test_bandas_10m_y_20m_recortadas_con_el_mismo_bbox_no_dejan_borde_nodata(tmp_path):
    nir_full = _write(tmp_path / "nir_full.tif", np.full((40, 40), 0.5), res=10.0)
    swir_full = _write(tmp_path / "swir_full.tif", np.full((20, 20), 0.1), res=20.0)
    bbox = [500013.0, 8599727.0, 500251.0, 8599969.0]   # desalineado con ambas grillas
    nir = raster._clip_raster_impl(nir_full, str(tmp_path / "nir.tif"), bbox, "EPSG:32718")["output_path"]
    swir = raster._clip_raster_impl(swir_full, str(tmp_path / "swir.tif"), bbox, "EPSG:32718")["output_path"]
    res = raster._compute_spectral_index_impl("ndmi", {"nir": nir, "swir": swir}, str(tmp_path / "ndmi.tif"))
    assert "error" not in res, res
    assert res["resampled_bands"] == ["swir"] and res["nodata_pixel_count"] == 0


def test_indice_con_bbox_solo_calcula_esa_ventana(tmp_path):
    red = _write(tmp_path / "red.tif", np.full((20, 20), 0.1))
    nir = _write(tmp_path / "nir.tif", np.full((20, 20), 0.5))
    swir = _write(tmp_path / "swir.tif", np.full((10, 10), 0.1), res=20.0)
    bbox = [500020.0, 8599900.0, 500080.0, 8599960.0]
    res = raster._compute_spectral_index_impl(
        "ndvi", {"red": red, "nir": nir}, str(tmp_path / "o.tif"), bbox=bbox, bbox_crs="EPSG:32718")
    assert res["shape"] == [6, 6] and res["mean"] == pytest.approx(0.4 / 0.6, abs=1e-3)
    with rasterio.open(res["output_path"]) as out:
        assert (out.bounds.left, out.bounds.top) == (500020.0, 8599960.0)
    mixto = raster._compute_spectral_index_impl(
        "ndmi", {"nir": nir, "swir": swir}, str(tmp_path / "m.tif"), bbox=bbox, bbox_crs="EPSG:32718")
    assert mixto["shape"] == [6, 6] and mixto["nodata_pixel_count"] == 0
    fuera = raster._compute_spectral_index_impl(
        "ndvi", {"red": red, "nir": nir}, str(tmp_path / "f.tif"), bbox=[0.0, 0.0, 1.0, 1.0], bbox_crs="EPSG:32718")
    assert "no se solapa" in fuera["error"]
    assert "bbox debe ser" in raster._compute_spectral_index_impl("ndvi", {"red": red, "nir": nir}, bbox=[1, 2, 3])["error"]


def test_url_remota_sin_bbox_se_rechaza_si_es_enorme(tmp_path, monkeypatch):
    red = _write(tmp_path / "red.tif", np.full((8, 8), 0.1))
    nir = _write(tmp_path / "nir.tif", np.full((8, 8), 0.5))
    monkeypatch.setattr(raster, "_MAX_REMOTE_PIXELS", 10)
    monkeypatch.setattr(raster, "_REMOTE_PREFIXES", (str(tmp_path),))      # trata estos archivos como "remotos"
    err = raster._compute_spectral_index_impl("ndvi", {"red": red, "nir": nir}, str(tmp_path / "o.tif"))["error"]
    assert "bbox" in err and "download_assets" in err
    ok = raster._compute_spectral_index_impl(
        "ndvi", {"red": red, "nir": nir}, str(tmp_path / "o.tif"),
        bbox=[500000.0, 8599980.0, 500020.0, 8600000.0], bbox_crs="EPSG:32718")
    assert ok["shape"] == [2, 2]


def test_aviso_si_evi_o_savi_reciben_dn_sin_escalar(tmp_path):
    red = _write(tmp_path / "red.tif", np.full((2, 2), 1000.0))
    nir = _write(tmp_path / "nir.tif", np.full((2, 2), 5000.0))
    crudo = raster._compute_spectral_index_impl("savi", {"red": red, "nir": nir}, str(tmp_path / "a.tif"))
    assert "DN sin escalar" in crudo["warning"]
    escalado = raster._compute_spectral_index_impl("savi", {"red": red, "nir": nir}, str(tmp_path / "b.tif"), 0.0001)
    assert "warning" not in escalado
    # NDVI no depende de la escala: sin aviso aunque sean DN.
    assert "warning" not in raster._compute_spectral_index_impl("ndvi", {"red": red, "nir": nir}, str(tmp_path / "c.tif"))


def test_coverage_info_tile_y_cobertura():
    dentro = catalog._coverage_info({"grid:code": "MGRS-18LUP"}, [-76.8, -10.9, -75.8, -9.9], [-76.3, -10.72, -76.22, -10.66])
    assert dentro == {"tile": "MGRS-18LUP", "covers_bbox": True}
    fuera = catalog._coverage_info({"s2:mgrs_tile": "17LRK"}, [-78.27, -10.03, -77.26, -9.03], [-77.3, -9.6, -77.22, -9.56])
    assert fuera == {"tile": "17LRK", "covers_bbox": False}
    landsat = catalog._coverage_info({"landsat:wrs_path": "007", "landsat:wrs_row": "068"}, None, [0.0, 0.0, 1.0, 1.0])
    assert landsat == {"tile": "WRS2-007068"}
