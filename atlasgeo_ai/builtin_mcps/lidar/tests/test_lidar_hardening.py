# ==============================================================================
# SCRIPT_ID: lidar_hardening_tests
# DESCRIPTION: Auditoria de robustez de LiDAR: entradas malformadas (NaN, 0, negativos), LAS vacio o corrupto,
#   salida == entrada (no se sobrescribe el original), topes de grilla/kNN, escritura atomica y CRS ausente.
# INPUTS: {}
# OUTPUTS: {"asserts": "ninguna entrada rara revienta, cuelga ni pisa un original"}
# DEPENDENCIES: [pytest, laspy, numpy, rasterio]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import math
import os
import sys
from pathlib import Path

import pytest

np = pytest.importorskip("numpy")
laspy = pytest.importorskip("laspy")
rasterio = pytest.importorskip("rasterio")

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))

from atlasgeo_ai.builtin_mcps.lidar.classify.ground import _classify_ground_impl  # noqa: E402
from atlasgeo_ai.builtin_mcps.lidar.classify.noise_veg import _classify_noise_impl, _classify_vegetation_impl  # noqa: E402
from atlasgeo_ai.builtin_mcps.lidar.core.deps import NODATA  # noqa: E402
from atlasgeo_ai.builtin_mcps.lidar.points.edit import _clip_points_impl, _filter_points_impl  # noqa: E402
from atlasgeo_ai.builtin_mcps.lidar.points.info import MAX_PREVIEW_POINTS, _las_info_impl, _las_preview_impl, _point_density_impl  # noqa: E402
from atlasgeo_ai.builtin_mcps.lidar.raster.chm import _canopy_height_impl  # noqa: E402
from atlasgeo_ai.builtin_mcps.lidar.raster.clean import clean_object_traces  # noqa: E402
from atlasgeo_ai.builtin_mcps.lidar.raster.dem import _generate_dem_impl  # noqa: E402
from atlasgeo_ai.builtin_mcps.lidar.raster.tiles import _generate_dem_tiled_impl  # noqa: E402
from atlasgeo_ai.builtin_mcps.lidar.tests.support import patch_lidar  # noqa: E402

def _las(path: Path, n_side: int = 10, empty: bool = False) -> str:
    header = laspy.LasHeader(point_format=3, version="1.2")
    header.scales = np.array([0.001, 0.001, 0.001])
    header.offsets = np.array([0.0, 0.0, 0.0])
    las = laspy.LasData(header)
    if not empty:
        xs, ys = np.meshgrid(np.arange(0.5, n_side, 1.0), np.arange(0.5, n_side, 1.0))
        las.x, las.y = xs.ravel(), ys.ravel()
        las.z = np.full(las.x.shape, 100.0)
        las.classification = np.full(las.x.shape, 2, dtype=np.uint8)
    las.write(str(path))
    return str(path)


@pytest.fixture()
def nube(tmp_path):
    return _las(tmp_path / "nube.las")


# ---- parametros extremos ------------------------------------------------------------------------------------------

@pytest.mark.parametrize("bad", [0.0, -1.0, float("nan"), float("inf")])
def test_cell_size_invalido_da_error_no_basura(nube, tmp_path, bad):
    assert "error" in _point_density_impl(nube, bad)
    assert "error" in _classify_ground_impl(nube, str(tmp_path / "o.las"), cell_size=bad, engine="laspy")
    assert "error" in _generate_dem_impl(nube, str(tmp_path / "d.tif"), resolution=bad, method="mean")
    assert "error" in _canopy_height_impl(nube, str(tmp_path / "c.tif"), resolution=bad)
    assert "error" in _classify_vegetation_impl(nube, str(tmp_path / "v.las"), cell_size=bad)
    assert "error" in _generate_dem_tiled_impl(nube, str(tmp_path / "t.tif"), resolution=bad)
    assert not (tmp_path / "d.tif").exists() and not (tmp_path / "c.tif").exists()


def test_celda_diminuta_no_desborda_int64(nube):
    rep = _point_density_impl(nube, 1e-12)
    assert "error" in rep and "cell_size" in rep["error"]


def test_noise_params_invalidos(nube, tmp_path):
    out = str(tmp_path / "n.las")
    assert "error" in _classify_noise_impl(nube, out, mean_k=0)
    assert "error" in _classify_noise_impl(nube, out, mean_k=-3)
    assert "error" in _classify_noise_impl(nube, out, multiplier=float("nan"))
    assert "error" in _classify_vegetation_impl(nube, out, low=float("nan"), high=2.0)


def test_clip_bbox_nan_o_texto(nube, tmp_path):
    out = str(tmp_path / "c.las")
    assert "error" in _clip_points_impl(nube, out, [0, 0, float("nan"), 5])
    assert "error" in _clip_points_impl(nube, out, [0, 0, float("inf"), 5])
    assert "error" in _clip_points_impl(nube, out, ["a", 0, 5, 5])
    assert not os.path.exists(out)


def test_preview_max_points_se_acota(nube):
    rep = _las_preview_impl(nube, max_points=10**12)
    assert "error" not in rep
    assert rep["sample_size"] <= MAX_PREVIEW_POINTS


# ---- archivos vacios / corruptos ----------------------------------------------------------------------------------

def test_las_vacio_no_revienta(tmp_path):
    vacio = _las(tmp_path / "vacio.las", empty=True)
    o = lambda n: str(tmp_path / n)  # noqa: E731
    for rep in (
        _las_info_impl(vacio),
        _point_density_impl(vacio),
        _generate_dem_impl(vacio, o("d.tif"), method="mean"),
        _canopy_height_impl(vacio, o("c.tif")),
        _filter_points_impl(vacio, o("f.las")),
        _clip_points_impl(vacio, o("k.las"), [0, 0, 1, 1]),
        _las_preview_impl(vacio),
        _classify_vegetation_impl(vacio, o("v.las")),
        _generate_dem_tiled_impl(vacio, o("t.tif")),
    ):
        assert isinstance(rep, dict)
    assert not os.path.exists(o("d.tif")) and not os.path.exists(o("f.las"))


def test_archivo_corrupto_da_error_limpio(tmp_path):
    malo = tmp_path / "malo.las"
    malo.write_bytes(b"LASF" + bytes(range(256)) * 2)       # firma LAS + basura determinista (nunca aleatoria)
    zero = tmp_path / "cero.laz"
    zero.write_bytes(b"")
    for src in (str(malo), str(zero)):
        for rep in (
            _las_info_impl(src),
            _point_density_impl(src),
            _generate_dem_impl(src, str(tmp_path / "d.tif"), method="mean"),
            _canopy_height_impl(src, str(tmp_path / "c.tif")),
            _filter_points_impl(src, str(tmp_path / "f.las")),
            _clip_points_impl(src, str(tmp_path / "k.las"), [0, 0, 1, 1]),
            _las_preview_impl(src),
            _generate_dem_tiled_impl(src, str(tmp_path / "t.tif")),
        ):
            assert "error" in rep, rep
    assert not (tmp_path / "d.tif").exists()


def test_cabecera_con_vlr_imposibles_no_cuelga(nube, tmp_path):
    """Regresion: laspy se colgaba (bucle sin fin) con un numero absurdo de VLR en la cabecera."""
    import struct
    import time

    raw = bytearray(Path(nube).read_bytes())
    struct.pack_into("<I", raw, 100, 0xFFFFFFFF)
    malo = tmp_path / "vlr.las"
    malo.write_bytes(bytes(raw))
    t0 = time.time()
    rep = _las_info_impl(str(malo))
    assert "error" in rep and "VLR" in rep["error"]
    assert time.time() - t0 < 5
    assert "error" in _las_preview_impl(str(malo))
    assert "error" in _generate_dem_impl(str(malo), str(tmp_path / "d.tif"), method="mean")


def test_conteo_de_puntos_inventado_se_rechaza(nube, tmp_path):
    import struct

    raw = bytearray(Path(nube).read_bytes())
    struct.pack_into("<I", raw, 107, 4_000_000_000)           # declara 4000 M de puntos en un archivo diminuto
    malo = tmp_path / "conteo.las"
    malo.write_bytes(bytes(raw))
    rep = _las_info_impl(str(malo))
    assert "error" in rep and "truncado" in rep["error"]


def test_ruta_inexistente_y_con_puntos_punto(tmp_path):
    falsa = str(tmp_path / ".." / ".." / "no_existe.las")
    assert "error" in _las_info_impl(falsa)
    assert "error" in _classify_ground_impl(falsa, str(tmp_path / "o.las"))


# ---- no se sobrescribe el original --------------------------------------------------------------------------------

def test_salida_igual_a_entrada_se_rechaza(nube, tmp_path):
    antes = Path(nube).read_bytes()
    alias = str(Path(nube).parent / "." / Path(nube).name)       # misma ruta con `.`
    for out in (nube, alias):
        for rep in (
            _filter_points_impl(nube, out, min_z=0.0),
            _clip_points_impl(nube, out, [0, 0, 5, 5]),
            _classify_noise_impl(nube, out),
            _classify_vegetation_impl(nube, out),
            _generate_dem_impl(nube, out, method="mean"),
            _canopy_height_impl(nube, out),
            _generate_dem_tiled_impl(nube, out),
        ):
            assert "error" in rep and "mismo archivo" in rep["error"] or "coincidir" in rep["error"], rep
    assert Path(nube).read_bytes() == antes


@pytest.mark.skipif(os.name != "nt", reason="insensible a mayusculas solo en Windows")
def test_salida_igual_a_entrada_distinta_capitalizacion(nube):
    rep = _filter_points_impl(nube, nube.upper().replace(".LAS", ".las"))
    assert "error" in rep


# ---- topes de memoria ---------------------------------------------------------------------------------------------

def test_topes_de_grilla_chm_y_vegetacion(nube, tmp_path, monkeypatch):
    patch_lidar(monkeypatch, "MAX_GRID_CELLS", 50)          # la nube de 10x10 a 0.5 m son 400 celdas
    rep = _canopy_height_impl(nube, str(tmp_path / "c.tif"), resolution=0.5)
    assert "error" in rep and "celdas" in rep["error"]
    rep = _classify_vegetation_impl(nube, str(tmp_path / "v.las"), cell_size=0.5)
    assert "error" in rep and "celdas" in rep["error"]
    assert not (tmp_path / "c.tif").exists()


def test_dem_grande_se_deriva_a_teselas(nube, tmp_path, monkeypatch):
    patch_lidar(monkeypatch, "MAX_GRID_CELLS", 50)
    patch_lidar(monkeypatch, "_PDAL_EXE", None)
    out = tmp_path / "d.tif"
    rep = _generate_dem_impl(nube, str(out), resolution=0.5, method="mean")
    assert "error" not in rep, rep
    assert "teselas" in rep["engine_note"] and rep["method"] == "mean-tiles"
    with rasterio.open(out) as ds:
        assert ds.width >= 1 and ds.read(1).max() == pytest.approx(100.0)


def test_teselas_acotadas_por_celdas(nube, tmp_path, monkeypatch):
    """Una tesela es grilla densa: tile_m enorme con resolucion pequena no puede pedir mas de MAX_GRID_CELLS."""
    patch_lidar(monkeypatch, "MAX_GRID_CELLS", 2500)       # tesela <= 50x50 celdas
    patch_lidar(monkeypatch, "_PDAL_EXE", None)
    rep = _generate_dem_tiled_impl(nube, str(tmp_path / "t.tif"), resolution=0.05, tile_m=1e9)
    assert "error" not in rep, rep
    assert rep["tiles"] >= 16


def test_extension_absurda_da_error_de_teselas(tmp_path, monkeypatch):
    header = laspy.LasHeader(point_format=3, version="1.2")
    header.scales = np.array([0.001, 0.001, 0.001])
    header.offsets = np.array([0.0, 0.0, 0.0])
    las = laspy.LasData(header)
    las.x, las.y, las.z = np.array([0.0, 1e6]), np.array([0.0, 1e6]), np.array([0.0, 1.0])
    p = tmp_path / "atipica.las"
    las.write(str(p))
    patch_lidar(monkeypatch, "_PDAL_EXE", None)
    rep = _generate_dem_tiled_impl(str(p), str(tmp_path / "t.tif"), resolution=0.01, tile_m=500.0)
    assert "error" in rep and "teselas" in rep["error"]


def test_knn_sin_pdal_respeta_topes(nube, tmp_path, monkeypatch):
    patch_lidar(monkeypatch, "_PDAL_EXE", None)
    patch_lidar(monkeypatch, "MAX_KNN_POINTS", 10)
    rep = _classify_noise_impl(nube, str(tmp_path / "n.las"))
    assert "error" in rep and "puntos" in rep["error"]
    assert not (tmp_path / "n.las").exists()


def test_sor_tiene_tope_de_ram(nube, tmp_path, monkeypatch):
    patch_lidar(monkeypatch, "MAX_KNN_POINTS", 20)
    rep = _filter_points_impl(nube, str(tmp_path / "f.las"), statistical_outlier_removal=True)
    assert "error" in rep and "SOR" in rep["error"]
    assert not (tmp_path / "f.las").exists()


# ---- escritura atomica --------------------------------------------------------------------------------------------

def test_fallo_al_escribir_no_pisa_la_salida_previa(nube, tmp_path, monkeypatch):
    out = tmp_path / "f.las"
    out.write_bytes(b"ORIGINAL-DEL-USUARIO")

    def _boom(self, dest, *a, **k):
        Path(dest).write_bytes(b"truncado")
        raise OSError("disco lleno")

    monkeypatch.setattr(laspy.LasData, "write", _boom)
    rep = _filter_points_impl(nube, str(out), min_z=0.0)
    assert "error" in rep
    assert out.read_bytes() == b"ORIGINAL-DEL-USUARIO"
    assert not [p for p in tmp_path.iterdir() if "atlasgeo_part" in p.name]      # sin temporales huerfanos


def test_escritura_ok_deja_laz_o_las_legible(nube, tmp_path):
    out = tmp_path / "ok.las"
    rep = _filter_points_impl(nube, str(out), min_z=0.0)
    assert "error" not in rep, rep
    assert laspy.read(str(out)).header.point_count == rep["kept_points"]
    assert not [p for p in tmp_path.iterdir() if "atlasgeo_part" in p.name]


# ---- CRS ausente / geografico -------------------------------------------------------------------------------------

def test_sin_crs_no_bloquea_y_avisa(nube, tmp_path):
    rep = _generate_dem_impl(nube, str(tmp_path / "d.tif"), method="mean")
    assert "error" not in rep and rep["epsg"] is None and rep["crs_warning"]


# ---- dem_clean ----------------------------------------------------------------------------------------------------

def test_dem_clean_resolucion_cero_y_nan():
    dem = np.full((20, 20), 100.0, dtype=np.float32)
    cnt = np.ones((20, 20), dtype=np.int32)
    out, st = clean_object_traces(dem, cnt, 0.0)
    assert out.shape == dem.shape and st["objects"] == 0
    dem_nan = dem.copy()
    dem_nan[5:9, 5:9] = np.nan
    out, st = clean_object_traces(dem_nan, cnt, 1.0, nodata=float("nan"))
    assert not math.isnan(float(np.nanmean(out)))


def test_dem_clean_todo_nodata():
    dem = np.full((8, 8), NODATA, dtype=np.float32)
    out, st = clean_object_traces(dem, np.zeros((8, 8), dtype=np.int32), 1.0)
    assert (out == NODATA).all() and st["objects"] == 0
