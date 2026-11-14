# ==============================================================================
# SCRIPT_ID: lidar_guardado_directo_tests
# DESCRIPTION: Los productos LiDAR (MDT, DSM, CHM...) se guardan directamente en el
#   workspace con un nombre que no pisa nada, también cuando la nube de entrada
#   está en la vista previa (van junto a su original). Ruta /api/lidar/stage-path
#   con save=true. Sin red ni LLM.
# INPUTS: {}
# OUTPUTS: {"asserts": "cobertura de lidar_stage.workspace_path y de la ruta stage-path"}
# DEPENDENCIES: [pytest, fastapi]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

from pathlib import Path

import pytest

from atlasgeo_ai.tools import lidar_stage


def test_ruta_directa_junto_a_la_nube_y_sin_pisar(tmp_path):
    src = tmp_path / "nube.las"
    src.write_bytes(b"x")
    first = Path(lidar_stage.workspace_path(str(src), "_dtm", ".tif"))
    assert first == tmp_path / "nube_dtm.tif" and not lidar_stage.is_staged(first)
    first.write_bytes(b"mdt")
    second = Path(lidar_stage.workspace_path(str(src), "_dtm", ".tif"))
    assert second == tmp_path / "nube_dtm_2.tif"                       # el anterior no se pisa
    assert Path(lidar_stage.workspace_path(str(src), "_veg")).suffix == ".las"


def test_desde_la_vista_previa_va_a_la_carpeta_del_original(tmp_path):
    src = tmp_path / "nube.las"
    src.write_bytes(b"x")
    staged = lidar_stage.stage_path(str(src), "_suelo_zonas")
    try:
        out = Path(lidar_stage.workspace_path(staged, "_dtm", ".tif"))
        assert out.parent == tmp_path and out.name == "nube_suelo_zonas_dtm.tif"
    finally:
        Path(staged + ".json").unlink(missing_ok=True)


def test_sin_original_conocido_no_adivina(tmp_path):
    staged = Path(lidar_stage.staging_dir()) / "huerfana_test.las"
    staged.write_bytes(b"x")
    try:
        with pytest.raises(FileNotFoundError):
            lidar_stage.workspace_path(str(staged), "_dtm", ".tif")
    finally:
        staged.unlink(missing_ok=True)


def test_ruta_stage_path_con_save_devuelve_ruta_del_workspace(tmp_path):
    from fastapi.testclient import TestClient

    from atlasgeo_ai.tools.config_store import AtlasConfig
    from atlasgeo_ai.views.webui import server

    ws = tmp_path / "ws"
    ws.mkdir()
    src = ws / "nube.las"
    src.write_bytes(b"x")
    (ws / "nube_dsm.tif").write_bytes(b"previo")
    AtlasConfig().register_workspace("ws_guardado", path=str(ws), slug="ws_guardado", counts={})
    with TestClient(server.app) as client:
        r = client.post("/api/lidar/stage-path", json={"path": str(src), "suffix": "_dsm", "ext": ".tif", "save": True}).json()
        assert r["saved"] is True and Path(r["path"]) == ws / "nube_dsm_2.tif"
        prev = client.post("/api/lidar/stage-path", json={"path": str(src), "suffix": "_dsm", "ext": ".tif"}).json()
        assert lidar_stage.is_staged(prev["path"]) and "saved" not in prev     # sin save: sigue la vista previa
        Path(prev["path"] + ".json").unlink(missing_ok=True)
        fuera = client.post("/api/lidar/stage-path", json={"path": str(tmp_path / "otra.las"), "suffix": "_dtm", "save": True})
        assert fuera.status_code == 403
    assert (ws / "nube_dsm.tif").read_bytes() == b"previo"


# --- Clasificaciones directas al workspace y espacio en disco ---------------------------------------------------------

def test_clasificaciones_van_al_workspace_no_a_la_vista_previa():
    from atlasgeo_ai.views.webui.views import lidar as view

    assert all(params.get("save") == "1" and "stage" not in params for _, _, params, _, _ in view._CLASSIFY)


def test_sin_espacio_se_rechaza_antes_de_procesar(tmp_path, monkeypatch):
    import shutil
    from collections import namedtuple

    usage = namedtuple("usage", "total used free")
    monkeypatch.setattr(shutil, "disk_usage", lambda _p: usage(100, 90, 10 * 2**20))      # 10 MB libres
    lidar_stage.ensure_space(tmp_path, 5 * 2**20)                                             # 5 MB: cabe
    with pytest.raises(OSError, match="Sin espacio"):
        lidar_stage.ensure_space(tmp_path, 9.5 * 2**20)                                       # con el margen ya no

    from atlasgeo_ai.tools import console

    src = tmp_path / "nube.las"
    src.write_bytes(b"x" * (20 * 2**20))                                                      # 20 MB > 10 MB libres
    with pytest.raises(SystemExit, match="Sin espacio"):
        console._lidar_out({"output_path": str(tmp_path / "o.las")}, str(src), "_ml")
    assert console._lidar_out({"output_path": str(tmp_path / "o.las")}, str(src), "_ml", need_bytes=0)


def test_estimacion_por_zonas(tmp_path):
    laspy = pytest.importorskip("laspy")
    import numpy as np

    hdr = laspy.LasHeader(point_format=3, version="1.2")
    hdr.scales, hdr.offsets = [0.01, 0.01, 0.01], [0, 0, 0]
    las = laspy.LasData(hdr)
    rng = np.random.default_rng(0)
    las.x, las.y, las.z = rng.uniform(0, 100, 10000), rng.uniform(0, 100, 10000), rng.uniform(0, 5, 10000)
    src = tmp_path / "n.las"
    las.write(str(src))
    rec = hdr.point_format.size
    quarter = [{"name": "a", "bbox": [0, 0, 50, 50]}]
    assert lidar_stage.zone_bytes_estimate(str(src), quarter) == pytest.approx(2500 * rec, rel=0.01)
    thin = lidar_stage.zone_bytes_estimate(str(src), quarter, thin_cell=5.0)                  # 100 celdas de 5 m
    assert thin == pytest.approx(100 * rec, rel=0.01)
    assert lidar_stage.zone_bytes_estimate(str(src), [{"name": "x", "bbox": [500, 500, 600, 600]}]) == 0
