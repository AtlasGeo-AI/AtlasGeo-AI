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

from atlasgeo_ai.builtin_mcps.lidar.classify.ground import _classify_ground_impl  # noqa: E402
from atlasgeo_ai.builtin_mcps.lidar.classify.noise_veg import _classify_noise_impl, _classify_vegetation_impl  # noqa: E402
from atlasgeo_ai.builtin_mcps.lidar.core.deps import _PDAL_EXE  # noqa: E402
from atlasgeo_ai.builtin_mcps.lidar.core.spatial import _fill_nodata_nearest  # noqa: E402
from atlasgeo_ai.builtin_mcps.lidar.points.edit import _clip_points_impl  # noqa: E402
from atlasgeo_ai.builtin_mcps.lidar.points.info import _las_info_impl, _las_preview_impl  # noqa: E402
from atlasgeo_ai.builtin_mcps.lidar.raster.chm import _canopy_height_impl  # noqa: E402
from atlasgeo_ai.builtin_mcps.lidar.tests.support import patch_lidar  # noqa: E402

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
    res = _canopy_height_impl(src, str(out), resolution=1.0, vegetation_threshold=2.0)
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
    res = _canopy_height_impl(src, str(tmp_path / "chm.tif"))
    assert "classify_ground" in res["error"]


def test_chm_errores_de_entrada(tmp_path):
    assert "No existe" in _canopy_height_impl(str(tmp_path / "no.las"), str(tmp_path / "o.tif"))["error"]
    src = _make_las(tmp_path / "n.las")
    assert "resolution" in _canopy_height_impl(src, str(tmp_path / "o.tif"), resolution=0)["error"]


def test_fill_nodata_nearest_rellena_huecos():
    arr = np.full((5, 5), 10.0)
    arr[2, 2] = -9999.0
    out = _fill_nodata_nearest(arr, -9999.0)
    assert out[2, 2] == pytest.approx(10.0)
    # lo que no alcanza queda sin dato
    solo = np.full((3, 3), -9999.0)
    assert (_fill_nodata_nearest(solo, -9999.0) == -9999.0).all()


def test_clip_points(tmp_path):
    src = _make_las(tmp_path / "nube.las")
    out = tmp_path / "clip.las"
    res = _clip_points_impl(src, str(out), [0, 0, 10, 10])
    assert "error" not in res, res
    assert 0 < res["kept_points"] < res["total_points"]
    clipped = laspy.read(str(out))
    assert float(clipped.x.max()) <= 10.0 and float(clipped.y.max()) <= 10.0


def test_clip_points_errores_y_no_sobrescribe(tmp_path):
    src = _make_las(tmp_path / "nube.las")
    assert "sobrescriben" in _clip_points_impl(src, src, [0, 0, 5, 5])["error"]
    assert "min < max" in _clip_points_impl(src, str(tmp_path / "o.las"), [5, 5, 0, 0])["error"]
    res = _clip_points_impl(src, str(tmp_path / "o.las"), [500, 500, 600, 600])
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
    rep = _classify_ground_impl(str(laz_path), str(out), engine="auto")
    assert "error" not in rep, rep
    assert rep["method"] != "pdal" and out.is_file() and rep["ground_points"] > 0
    assert "error" not in _las_info_impl(str(laz_path))


def test_laz_sin_backend_da_error_claro_que_no_menciona_pdal_como_causa(tmp_path, monkeypatch):
    las_path = _make_las(tmp_path / "n.las")
    laz_path = tmp_path / "x.laz"
    laz_path.write_bytes(b"LASF")
    monkeypatch.setattr(laspy.LazBackend, "detect_available", staticmethod(lambda: ()))
    rep = _las_info_impl(str(laz_path))
    assert "lazrs" in rep["error"] and "pdal no es necesario" in rep["error"].lower()
    assert "error" not in _las_info_impl(las_path)          # .las no se ve afectado


def test_engine_pdal_forzado_sin_pdal_explica_que_auto_funciona(tmp_path, monkeypatch):
    patch_lidar(monkeypatch, "_PDAL_AVAILABLE", False)
    rep = _classify_ground_impl(_make_las(tmp_path / "n.las"), str(tmp_path / "o.las"), engine="pdal")
    assert "PDAL no está disponible" in rep["error"]


# ------------------------------------------------------------------ PDAL por CLI y clasificaciones rápidas


def test_pdal_por_linea_de_comandos_sin_paquete_pip(tmp_path, monkeypatch):
    exe = _PDAL_EXE
    if not exe:
        pytest.skip("sin ejecutable pdal (QGIS/OSGeo4W/conda)")
    patch_lidar(monkeypatch, "pdal", None)          # simula que el paquete pip 'pdal' no está
    rep = _classify_ground_impl(_make_las(tmp_path / "n.las"), str(tmp_path / "g.las"), engine="pdal")
    assert "error" not in rep, rep
    assert rep["engine"] == "pdal" and rep["ground_points"] > 300 and rep["pdal_backend"].startswith("pdal")


@pytest.mark.parametrize("use_pdal", [True, False])
def test_classify_noise_marca_outliers_aislados(tmp_path, monkeypatch, use_pdal):
    if use_pdal and not _PDAL_EXE:
        pytest.skip("sin ejecutable pdal")
    if not use_pdal:
        patch_lidar(monkeypatch, "_PDAL_EXE", None)
    src = _make_las(tmp_path / "n.las")
    las = laspy.read(src)
    x, y, z = (np.array(v, dtype=float) for v in (las.x, las.y, las.z))
    x[:3], y[:3], z[:3] = [5.0, 15.0, 2.0], [5.0, 15.0, 18.0], [400.0, 500.0, 600.0]   # tres puntos volando
    las.x, las.y, las.z = x, y, z
    las.write(src)
    rep = _classify_noise_impl(src, str(tmp_path / "ruido.las"))
    assert "error" not in rep, rep
    assert rep["noise_points"] >= 3
    assert 7 in set(np.asarray(laspy.read(str(tmp_path / "ruido.las")).classification).tolist())


def test_classify_vegetation_por_altura(tmp_path):
    src = _make_las(tmp_path / "n.las", with_ground=True)     # suelo=2 a z=100 y "arbol" clase 5 a 112 m
    las = laspy.read(src)
    las.classification = np.where(np.asarray(las.classification) == 5, 1, las.classification)   # arbol sin clasificar
    las.write(src)
    rep = _classify_vegetation_impl(src, str(tmp_path / "veg.las"))
    assert "error" not in rep, rep
    assert rep["high_vegetation"] == 4                       # 12 m sobre el suelo -> clase 5
    assert "classify_ground" in _classify_vegetation_impl(
        _make_las(tmp_path / "s.las", with_ground=False), str(tmp_path / "x.las"))["error"]


def test_preview_incluye_z_normalizada(tmp_path):
    rep = _las_preview_impl(_make_las(tmp_path / "n.las"), max_points=1000)
    assert len(rep["points"][0]) == 4 and 0.0 <= min(p[3] for p in rep["points"]) and max(p[3] for p in rep["points"]) == 1.0
    assert rep["extent"]["z"] == pytest.approx(12.0, abs=0.01)


def test_vista_lidar_y_workflow_sirven_sus_estaticos():
    from fastapi.testclient import TestClient

    from atlasgeo_ai.views.webui import server

    client = TestClient(server.app)
    html = client.get("/api/view/lidar").json()["html"]
    assert 'id="lidar-canvas"' in html and "lidar-classify-vegetation" in html and "lidar-classify-noise" in html
    assert 'id="workflow-diagram"' in client.get("/api/view/workflow").json()["html"]
    for js in ("lidar3d.js", "flow.js"):
        assert client.get(f"/static/js/{js}").status_code == 200
