"""Asegura que el paquete arcgis_mcp (hermano de esta carpeta tests/) sea
importable durante la suite, igual que lo hace el gateway en produccion
(PYTHONPATH = .../arcgispro) al lanzar `-m arcgis_mcp.server`."""

from __future__ import annotations

import sys
from pathlib import Path

_ARCGISPRO_DIR = Path(__file__).resolve().parent.parent
if str(_ARCGISPRO_DIR) not in sys.path:
    sys.path.insert(0, str(_ARCGISPRO_DIR))

import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _arcpy_index_cache_en_tmp(tmp_path, monkeypatch):
    """El indice de search_tools se cachea en disco: que los tests no toquen ~/.atlasgeo."""
    monkeypatch.setenv("ATLASGEO_ARCPY_INDEX_CACHE_DIR", str(tmp_path / "arcpy_index"))
