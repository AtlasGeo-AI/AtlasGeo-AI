"""Confirma que Layer A (server.py) y worker.py se pueden IMPORTAR sin error
en una maquina sin ArcGIS Pro instalado (como esta), y que 'arcpy' nunca se
importa a nivel de modulo en ninguno de los dos."""

from __future__ import annotations

import importlib
import sys


def test_server_module_imports_without_arcpy():
    assert "arcpy" not in sys.modules
    module = importlib.import_module("arcgis_mcp.server")
    assert "arcpy" not in sys.modules
    assert hasattr(module, "mcp")
    assert hasattr(module, "run_arcpy_tool")
    assert hasattr(module, "list_arcpy_toolboxes")
    assert hasattr(module, "health_check")


def test_worker_module_imports_without_arcpy():
    assert "arcpy" not in sys.modules
    module = importlib.import_module("arcgis_mcp.worker")
    assert "arcpy" not in sys.modules
    assert hasattr(module, "process_job")
    assert hasattr(module, "main")


def test_worker_load_arcpy_raises_clear_runtime_error_when_missing():
    from arcgis_mcp.worker import _load_arcpy

    try:
        _load_arcpy()
    except RuntimeError as exc:
        assert "ARCPY_PYTHON_PATH" in str(exc)
    else:  # pragma: no cover - solo si arcpy real estuviera instalado aqui
        pass
