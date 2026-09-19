# ==============================================================================
# SCRIPT_ID: lidar_f4_tests
# DESCRIPTION: Tests de las tools nuevas de LiDAR (F4) con una nube LAS sintetica
#   (suelo plano + un "arbol"): canopy_height_model (CHM = DSM - DTM sobre grilla
#   comun) y clip_points. Sin LLM ni archivos reales.
# INPUTS: {}
# OUTPUTS: {"asserts": "cobertura de _canopy_height_impl/_clip_points_impl"}
# DEPENDENCIES: [pytest, laspy, numpy, rasterio]
# EPSG_TARGET: n/a (sin CRS en el header sintetico)
# ==============================================================================

from __future__ import annotations

import sys
from pathlib import Path

import pytest

np = pytest.importorskip("numpy")
laspy = pytest.importorskip("laspy")
rasterio = pytest.importorskip("rasterio")

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))

from atlas_ai.builtin_mcps.lidar import server as lidar  # noqa: E402


def _make_las(path: Path, with_ground: bool = True) -> str:
    """Suelo plano a z=100 en 20x20 m (1 punto por m2) + un árbol de 12 m en el centro."""
    xs, ys = np.meshgrid(np.arange(0.5, 20.0, 1.0), np.arange(0.5, 20.0, 1.0))
    x, y = xs.ravel(), ys.ravel()
    z = np.full_like(x, 100.0)
    cls = np.full(x.shape, 2 if with_ground else 1, dtype=np.uint8)

    tree_x = np.array([9.5, 10.5, 9.5, 10.5])
    tree_y = np.array([9.5, 9.5, 10.5, 10.5])
    tree_z = np.full(4, 112.0)
    x = np.concatenate([x, tree_x])
    y = np.concatenate([y, tree_y])
    z = np.concatenate([z, tree_z])
    cls = np.concatenate([cls, np.full(4, 5, dtype=np.uint8)])

    header = laspy.LasHeader(point_format=3, version="1.2")
    header.scales = np.array([0.001, 0.001, 0.001])
    header.offsets = np.array([0.0, 0.0, 0.0])
    las = laspy.LasData(header)
    las.x, las.y, las.z = x, y, z
    las.classification = cls
    las.write(str(path))
    return str(path)


def test_canopy_height_model(tmp_path):
    src = _make_las(tmp_path / "nube.las")
    out = tmp_path / "chm.tif"
    res = lidar._canopy_height_impl(src, str(out), resolution=1.0, vegetation_threshold=2.0)
    assert "error" not in res, res
    assert res["height_max"] == pytest.approx(12.0, abs=0.01)
    assert res["shape"] == [20, 20] or res["shape"][0] >= 19
    # 4 celdas de árbol de ~400 => ~1 % de cobertura vegetal
    assert res["vegetation_cover_pct"] == pytest.approx(100 * 4 / 400, abs=0.6)
    with rasterio.open(out) as d:
        arr = d.read(1)
        assert arr.max() == pytest.approx(12.0, abs=0.01)
        assert (arr[arr != d.nodata] >= 0).all()


def test_chm_exige_suelo_clasificado(tmp_path):
    src = _make_las(tmp_path / "sin_suelo.las", with_ground=False)
    res = lidar._canopy_height_impl(src, str(tmp_path / "chm.tif"))
    assert "classify_ground" in res["error"]


def test_chm_errores_de_entrada(tmp_path):
    assert "No existe" in lidar._canopy_height_impl(str(tmp_path / "no.las"), str(tmp_path / "o.tif"))["error"]
    src = _make_las(tmp_path / "n.las")
    assert "resolution" in lidar._canopy_height_impl(src, str(tmp_path / "o.tif"), resolution=0)["error"]


def test_fill_nodata_nearest_rellena_huecos():
    arr = np.full((5, 5), 10.0)
    arr[2, 2] = -9999.0
    out = lidar._fill_nodata_nearest(arr, -9999.0)
    assert out[2, 2] == pytest.approx(10.0)
    # lo que no alcanza queda sin dato
    solo = np.full((3, 3), -9999.0)
    assert (lidar._fill_nodata_nearest(solo, -9999.0) == -9999.0).all()


def test_clip_points(tmp_path):
    src = _make_las(tmp_path / "nube.las")
    out = tmp_path / "clip.las"
    res = lidar._clip_points_impl(src, str(out), [0, 0, 10, 10])
    assert "error" not in res, res
    assert 0 < res["kept_points"] < res["total_points"]
    clipped = laspy.read(str(out))
    assert float(clipped.x.max()) <= 10.0 and float(clipped.y.max()) <= 10.0


def test_clip_points_errores_y_no_sobrescribe(tmp_path):
    src = _make_las(tmp_path / "nube.las")
    assert "sobrescriben" in lidar._clip_points_impl(src, src, [0, 0, 5, 5])["error"]
    assert "min < max" in lidar._clip_points_impl(src, str(tmp_path / "o.las"), [5, 5, 0, 0])["error"]
    res = lidar._clip_points_impl(src, str(tmp_path / "o.las"), [500, 500, 600, 600])
    assert "ningún punto" in res["error"] and "cloud_bounds" in res


# ------------------------------------------------------------------ LAZ y CRS (sin PDAL)


def test_classify_ground_funciona_sin_pdal_con_laz(tmp_path):
    """El bloqueo real no era PDAL: sin backend de compresion laspy no lee .laz."""
    if not laspy.LazBackend.detect_available():
        pytest.skip("sin backend LAZ (instala laspy[lazrs])")
    las_path = _make_las(tmp_path / "n.las")
    laz_path = tmp_path / "n.laz"
    laspy.read(las_path).write(str(laz_path))
    out = tmp_path / "ground.laz"
    rep = lidar._classify_ground_impl(str(laz_path), str(out), engine="auto")
    assert "error" not in rep, rep
    assert rep["method"] != "pdal" and out.is_file() and rep["ground_points"] > 0
    assert "error" not in lidar._las_info_impl(str(laz_path))


def test_laz_sin_backend_da_error_claro_que_no_menciona_pdal_como_causa(tmp_path, monkeypatch):
    las_path = _make_las(tmp_path / "n.las")
    laz_path = tmp_path / "x.laz"
    laz_path.write_bytes(b"LASF")
    monkeypatch.setattr(lidar.laspy.LazBackend, "detect_available", staticmethod(lambda: ()))
    rep = lidar._las_info_impl(str(laz_path))
    assert "lazrs" in rep["error"] and "PDAL NO es necesario" in rep["error"]
    assert "error" not in lidar._las_info_impl(las_path)          # .las no se ve afectado


def test_engine_pdal_forzado_sin_pdal_explica_que_auto_funciona(tmp_path, monkeypatch):
    monkeypatch.setattr(lidar, "_PDAL_AVAILABLE", False)
    rep = lidar._classify_ground_impl(_make_las(tmp_path / "n.las"), str(tmp_path / "o.las"), engine="pdal")
    assert "PDAL no está disponible" in rep["error"]
