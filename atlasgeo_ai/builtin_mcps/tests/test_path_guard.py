"""PathGuard comun de QGIS y ArcGIS Pro: fail-closed, raices de entorno y workspaces registrados releidos en cada uso."""

from __future__ import annotations

import os
import shutil

import pytest

from atlasgeo_ai.builtin_mcps.path_guard import PathAccessError, PathGuard
from atlasgeo_ai.tools import resources

ENV = "TEST_MCP_ALLOWED_ROOTS"


def test_no_roots_rejects_everything(tmp_path):
    guard = PathGuard([])
    with pytest.raises(PathAccessError):
        guard.resolve(str(tmp_path / "data.gdb"))


def test_empty_path_rejected(tmp_path):
    guard = PathGuard([tmp_path])
    with pytest.raises(PathAccessError):
        guard.resolve("")


def test_path_inside_root_is_allowed(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    target = root / "outputs" / "roads.gdb"
    assert PathGuard([root]).resolve(str(target)) == target.resolve()


def test_root_itself_is_allowed(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    assert PathGuard([root]).resolve(str(root)) == root.resolve()


def test_path_outside_roots_rejected(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    with pytest.raises(PathAccessError):
        PathGuard([root]).resolve(str(tmp_path / "elsewhere" / "secret.gdb"))


def test_sibling_directory_with_shared_prefix_is_rejected(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    with pytest.raises(PathAccessError):
        PathGuard([root]).resolve(str(tmp_path / "workspace_extra" / "data.gdb"))


def test_from_env_parses_pathsep_separated_roots(tmp_path, monkeypatch):
    root_a, root_b = tmp_path / "a", tmp_path / "b"
    root_a.mkdir()
    root_b.mkdir()
    monkeypatch.setenv(ENV, str(root_a) + os.pathsep + str(root_b))
    guard = PathGuard.from_env(ENV)
    assert guard.resolve(str(root_a / "x.shp")) == (root_a / "x.shp").resolve()
    assert guard.resolve(str(root_b / "y.shp")) == (root_b / "y.shp").resolve()


def test_from_env_without_var_nor_workspaces_is_unconfigured(monkeypatch):
    monkeypatch.delenv(ENV, raising=False)
    guard = PathGuard.from_env(ENV)
    assert not guard.is_configured()
    with pytest.raises(PathAccessError, match=ENV):
        guard.resolve("C:/anything.gdb")


def test_workspace_registrado_en_la_sesion_vale_sin_reiniciar(tmp_path, monkeypatch):
    monkeypatch.delenv(ENV, raising=False)
    guard = PathGuard.from_env(ENV)
    ws = tmp_path / "ZEE"
    ws.mkdir()
    with pytest.raises(PathAccessError):
        guard.resolve(str(ws / "capa.shp"))
    resources.add_workspace("ZEE", str(ws))
    assert guard.resolve(str(ws / "capa.shp")) == (ws / "capa.shp").resolve()


def test_workspace_cuya_carpeta_ya_no_existe_no_autoriza(tmp_path, monkeypatch):
    monkeypatch.delenv(ENV, raising=False)
    fantasma = tmp_path / "fantasma"
    fantasma.mkdir()
    resources.add_workspace("fantasma", str(fantasma))
    shutil.rmtree(fantasma)
    with pytest.raises(PathAccessError):
        PathGuard.from_env(ENV).resolve(str(fantasma / "capa.shp"))


def test_sin_workspaces_si_se_pide_solo_entorno(tmp_path, monkeypatch):
    ws = tmp_path / "LAS"
    ws.mkdir()
    resources.add_workspace("LAS", str(ws))
    monkeypatch.delenv(ENV, raising=False)
    assert not PathGuard.from_env(ENV, include_workspaces=False).is_configured()
