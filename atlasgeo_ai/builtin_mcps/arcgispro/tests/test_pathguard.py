from __future__ import annotations

import os

import pytest

from arcgis_mcp.pathguard import PathAccessError, PathGuard


def test_no_roots_rejects_everything(tmp_path):
    guard = PathGuard([])
    with pytest.raises(PathAccessError):
        guard.resolve(str(tmp_path / "data.gdb"))


def test_empty_path_rejected():
    guard = PathGuard([r"C:\allowed"])
    with pytest.raises(PathAccessError):
        guard.resolve("")


def test_path_inside_root_is_allowed(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    guard = PathGuard([root])
    target = root / "outputs" / "roads.gdb"
    resolved = guard.resolve(str(target))
    assert resolved == target.resolve()


def test_root_itself_is_allowed(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    guard = PathGuard([root])
    assert guard.resolve(str(root)) == root.resolve()


def test_path_outside_roots_rejected(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    outside = tmp_path / "elsewhere" / "secret.gdb"
    guard = PathGuard([root])
    with pytest.raises(PathAccessError):
        guard.resolve(str(outside))


def test_sibling_directory_with_shared_prefix_is_rejected(tmp_path):
    # workspace_extra no debe colarse como si fuera subcarpeta de workspace.
    root = tmp_path / "workspace"
    root.mkdir()
    sneaky = tmp_path / "workspace_extra" / "data.gdb"
    guard = PathGuard([root])
    with pytest.raises(PathAccessError):
        guard.resolve(str(sneaky))


def test_from_env_parses_pathsep_separated_roots(tmp_path, monkeypatch):
    root_a = tmp_path / "a"
    root_b = tmp_path / "b"
    root_a.mkdir()
    root_b.mkdir()
    monkeypatch.setenv(
        "ARCGIS_MCP_ALLOWED_ROOTS", str(root_a) + os.pathsep + str(root_b)
    )
    guard = PathGuard.from_env()
    assert guard.is_configured()
    assert guard.resolve(str(root_a / "x.shp")) == (root_a / "x.shp").resolve()
    assert guard.resolve(str(root_b / "y.shp")) == (root_b / "y.shp").resolve()


def test_from_env_missing_var_is_unconfigured(monkeypatch):
    monkeypatch.delenv("ARCGIS_MCP_ALLOWED_ROOTS", raising=False)
    guard = PathGuard.from_env()
    assert not guard.is_configured()
    with pytest.raises(PathAccessError):
        guard.resolve("C:/anything.gdb")
