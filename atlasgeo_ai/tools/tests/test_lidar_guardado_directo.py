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
