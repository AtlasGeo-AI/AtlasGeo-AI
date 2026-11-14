# ==============================================================================
# SCRIPT_ID: lidar_dem_ram_tests
# DESCRIPTION: Generar un MDT/DSM/CHM con la nube entera se rechaza ANTES de empezar si no cabe en la RAM libre (avisa
#   de usar teselas o una resolución más gruesa); por teselas sigue funcionando. Sin red.
# INPUTS: {}
# OUTPUTS: {"asserts": "cobertura de _ram_error"}
# DEPENDENCIES: [pytest, numpy, laspy, rasterio]
# EPSG_TARGET: 32718 (sintetico)
# ==============================================================================

from __future__ import annotations

import numpy as np
import pytest

laspy = pytest.importorskip("laspy")
pytest.importorskip("rasterio")

from atlasgeo_ai.builtin_mcps.lidar.core.io import _ram_error  # noqa: E402
from atlasgeo_ai.builtin_mcps.lidar.raster.chm import _canopy_height_impl  # noqa: E402
from atlasgeo_ai.builtin_mcps.lidar.raster.dem import _generate_dem_impl  # noqa: E402
from atlasgeo_ai.builtin_mcps.lidar.raster.tiles import _generate_dem_tiled_impl  # noqa: E402
from atlasgeo_ai.builtin_mcps.lidar.tests.support import patch_lidar  # noqa: E402

def _cloud(path, n=20000):
    rng = np.random.default_rng(1)
    hdr = laspy.LasHeader(point_format=3, version="1.2")
    hdr.scales, hdr.offsets = [0.01, 0.01, 0.01], [500000, 8800000, 0]
    las = laspy.LasData(hdr)
    las.x, las.y = 500000 + rng.uniform(0, 100, n), 8800000 + rng.uniform(0, 100, n)
    las.z = 100 + rng.uniform(0, 1, n)
    las.classification = np.full(n, 2, np.uint8)
    las.write(str(path))


def test_sin_ram_se_rechaza_y_sugiere_teselas(tmp_path, monkeypatch):
    src = tmp_path / "n.las"
    _cloud(src)
    patch_lidar(monkeypatch, "_ram_available", lambda: 1_000_000)            # 1 MB libre
    for surface in ("dtm", "dsm"):
        rep = _generate_dem_impl(str(src), str(tmp_path / f"{surface}.tif"), 1.0, surface)
        assert rep.get("suggest_tiled") and "teselas" in rep["error"] and not (tmp_path / f"{surface}.tif").exists()
    chm = _canopy_height_impl(str(src), str(tmp_path / "chm.tif"), 1.0)
    assert chm.get("suggest_tiled") and "teselas" in chm["error"]
    tiled = _generate_dem_tiled_impl(str(src), str(tmp_path / "t.tif"), 1.0, "dsm", None, 50.0)
    assert "error" not in tiled, tiled                                           # por teselas sí se puede


def test_con_ram_suficiente_no_molesta(tmp_path, monkeypatch):
    src = tmp_path / "n.las"
    _cloud(src)
    patch_lidar(monkeypatch, "_ram_available", lambda: 64 * 2**30)
    assert _ram_error(str(src), 1.0) is None
    patch_lidar(monkeypatch, "_ram_available", lambda: None)                 # sin psutil: no bloquea
    assert _ram_error(str(src), 1.0) is None
