# ==============================================================================
# SCRIPT_ID: gateway_arcgis_roots_tests
# DESCRIPTION: El PathGuard de ArcGIS Pro recibe las raices de .env MAS las carpetas de los
#   workspaces registrados; lo no registrado sigue bloqueado. Perfil en tmp_path.
# INPUTS: {}
# OUTPUTS: {"asserts": "cobertura de gateway/config.py::_arcgis_allowed_roots"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from atlasgeo_ai.gateway import config as gw_config  # noqa: E402
from atlasgeo_ai.tools import config_store, resources  # noqa: E402


@pytest.fixture()
def perfil(tmp_path, monkeypatch):
    monkeypatch.setenv("ATLASGEO_HOME", str(tmp_path / "perfil"))
    monkeypatch.setattr(config_store, "CONFIG_PATH", tmp_path / "perfil" / "atlasgeo_config.json")
    return tmp_path


def test_workspaces_registrados_se_suman_a_las_raices_de_env(perfil, monkeypatch):
    env_root = perfil / "proyectos_arcgis"
    env_root.mkdir()
    ws = perfil / "ZEE"
    ws.mkdir()
    resources.add_workspace("ZEE", str(ws))
    monkeypatch.setenv("ARCGIS_MCP_ALLOWED_ROOTS", str(env_root))
    roots = gw_config._arcgis_allowed_roots().split(os.pathsep)
    assert roots == [str(env_root), str(ws)]


def test_sin_env_solo_los_workspaces_y_sin_duplicados(perfil, monkeypatch):
    ws = perfil / "LAS"
    ws.mkdir()
    resources.add_workspace("LAS", str(ws))
    monkeypatch.setenv("ARCGIS_MCP_ALLOWED_ROOTS", str(ws))
    assert gw_config._arcgis_allowed_roots() == str(ws)
    monkeypatch.delenv("ARCGIS_MCP_ALLOWED_ROOTS")
    assert gw_config._arcgis_allowed_roots() == str(ws)


def test_lo_no_registrado_sigue_bloqueado_y_workspace_borrado_no_entra(perfil, monkeypatch):
    from atlasgeo_ai.builtin_mcps.arcgispro.arcgis_mcp.pathguard import PathAccessError, PathGuard

    ws = perfil / "ZEE"
    ws.mkdir()
    resources.add_workspace("ZEE", str(ws))
    fantasma = perfil / "fantasma"
    fantasma.mkdir()
    resources.add_workspace("fantasma", str(fantasma))
    import shutil

    shutil.rmtree(fantasma)
    monkeypatch.delenv("ARCGIS_MCP_ALLOWED_ROOTS", raising=False)
    monkeypatch.setenv("ARC_TEST_ROOTS", gw_config._arcgis_allowed_roots())
    guard = PathGuard.from_env("ARC_TEST_ROOTS")
    (ws / "capa.shp").write_text("x")
    assert guard.resolve(str(ws / "capa.shp"))
    with pytest.raises(PathAccessError):
        guard.resolve(str(perfil / "otro" / "capa.shp"))
    with pytest.raises(PathAccessError):
        guard.resolve(str(fantasma / "capa.shp"))


def test_el_spec_de_arcgis_lleva_las_raices(perfil, monkeypatch):
    ws = perfil / "ZEE"
    ws.mkdir()
    resources.add_workspace("ZEE", str(ws))
    monkeypatch.setenv("ARCPY_PYTHON_PATH", sys.executable)
    monkeypatch.setenv("ARCGIS_MCP_ALLOWED_ROOTS", "")
    spec = next(s for s in gw_config.get_server_registry() if s.name == "arcgispro")
    assert str(ws) in spec.env["ARCGIS_MCP_ALLOWED_ROOTS"].split(os.pathsep)
