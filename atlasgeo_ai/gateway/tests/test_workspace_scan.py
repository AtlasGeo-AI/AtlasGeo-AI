# ==============================================================================
# SCRIPT_ID: gateway_workspace_scan_tests
# DESCRIPTION: scan_folder con topes por env (archivos/profundidad) y lectura
#   tolerante de workspace.json cortado.
# INPUTS: {}
# OUTPUTS: {"asserts": "gateway/workspace.py"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

from pathlib import Path

import pytest

from atlasgeo_ai.gateway import workspace


def _tree(root: Path) -> None:
    for i in range(6):
        (root / f"f{i}.py").write_text("x", encoding="utf-8")
    deep = root / "a" / "b" / "c"
    deep.mkdir(parents=True)
    (deep / "hondo.py").write_text("x", encoding="utf-8")


def _paths(cat: dict) -> set[str]:
    return {f["path"] for files in cat.values() for f in files}


def test_scan_sin_topes_ve_todo(tmp_path: Path) -> None:
    _tree(tmp_path)
    cat, truncated = workspace.scan_folder_ex(tmp_path)
    assert truncated is False and len(_paths(cat)) == 7


def test_scan_respeta_tope_de_archivos_y_profundidad(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _tree(tmp_path)
    monkeypatch.setenv(workspace.ENV_SCAN_MAX_FILES, "3")
    cat, truncated = workspace.scan_folder_ex(tmp_path)
    assert truncated is True and len(_paths(cat)) == 3

    monkeypatch.setenv(workspace.ENV_SCAN_MAX_FILES, "no-numero")   # env mal escrito => default
    monkeypatch.setenv(workspace.ENV_SCAN_MAX_DEPTH, "2")
    cat, truncated = workspace.scan_folder_ex(tmp_path)
    assert truncated is True
    assert not any(p.endswith("hondo.py") for p in _paths(cat))


def test_workspace_json_cortado_no_rompe(tmp_path: Path) -> None:
    (tmp_path / ".atlasgeo").mkdir()
    (tmp_path / ".atlasgeo" / "workspace.json").write_text('{"name": "x', encoding="utf-8")
    assert workspace.read_workspace_meta(tmp_path) == {}
    meta = workspace.write_workspace_meta(tmp_path, utm_zone="18S")   # escritura atomica sobre el roto
    assert meta == {"utm_zone": "18S"}
    assert workspace.read_workspace_meta(tmp_path)["utm_zone"] == "18S"
