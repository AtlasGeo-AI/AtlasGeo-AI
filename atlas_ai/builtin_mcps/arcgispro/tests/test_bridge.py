"""Prueba el protocolo Layer A <-> Layer B end-to-end SIN ArcGIS Pro real:
lanza worker.py como subprocess usando el propio interprete de pytest como
"ARCPY_PYTHON_PATH", con el modulo arcpy FALSO de fixtures/fake_arcpy_env
puesto en PYTHONPATH para que `import arcpy` dentro del worker resuelva a
ese doble.
"""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

import pytest

from arcgis_mcp.bridge import (
    BridgeConfigError,
    WorkerFailure,
    WorkerTimeoutError,
    run_job,
)

_FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures" / "fake_arcpy_env"


@pytest.fixture()
def fake_arcpy_on_path(monkeypatch):
    """Antepone la carpeta con el arcpy falso al PYTHONPATH heredado por el
    subprocess del worker (bridge.py concatena esto con la ruta del paquete
    arcgis_mcp)."""
    existing = os.environ.get("PYTHONPATH", "")
    monkeypatch.setenv(
        "PYTHONPATH", str(_FIXTURES_DIR) + (os.pathsep + existing if existing else "")
    )
    yield


def test_arcpy_python_path_missing_raises_bridge_config_error(monkeypatch):
    monkeypatch.delenv("ARCPY_PYTHON_PATH", raising=False)
    from arcgis_mcp.bridge import arcpy_python_path

    with pytest.raises(BridgeConfigError):
        arcpy_python_path()


def test_arcpy_python_path_nonexistent_file_raises(monkeypatch):
    monkeypatch.setenv("ARCPY_PYTHON_PATH", "C:/does/not/exist/python.exe")
    from arcgis_mcp.bridge import arcpy_python_path

    with pytest.raises(BridgeConfigError):
        arcpy_python_path()


def test_run_job_ping_roundtrip(fake_arcpy_on_path):
    result = asyncio.run(
        run_job("ping", {}, interpreter=sys.executable, timeout=30.0)
    )
    assert result["pong"] is True
    assert result["arcpy_version"] == "3.99-fake"


def test_run_job_generic_tool_roundtrip(fake_arcpy_on_path):
    result = asyncio.run(
        run_job(
            "run_generic_tool",
            {
                "toolbox": "management",
                "tool_name": "GetCount",
                "params": {"in_rows": "roads"},
            },
            interpreter=sys.executable,
            timeout=30.0,
        )
    )
    assert result == {"output_0": 42, "repr": "Result<42>"}


def test_run_job_curated_buffer_roundtrip(fake_arcpy_on_path):
    result = asyncio.run(
        run_job(
            "curated:buffer_features",
            {"in_path": "roads.shp", "out_path": "buf.shp", "distance": "10 Meters"},
            interpreter=sys.executable,
            timeout=30.0,
        )
    )
    assert result["output_0"] == "buf.shp"


def test_run_job_unknown_action_raises_worker_failure(fake_arcpy_on_path):
    with pytest.raises(WorkerFailure) as excinfo:
        asyncio.run(
            run_job("nope", {}, interpreter=sys.executable, timeout=30.0)
        )
    assert excinfo.value.error["type"] == "UnknownAction"


def test_run_job_dangerous_toolbox_name_rejected(fake_arcpy_on_path):
    with pytest.raises(WorkerFailure) as excinfo:
        asyncio.run(
            run_job(
                "run_generic_tool",
                {"toolbox": "__class__", "tool_name": "x", "params": {}},
                interpreter=sys.executable,
                timeout=30.0,
            )
        )
    assert excinfo.value.error["type"] == "ArcpyDispatchError"


def test_run_job_timeout(fake_arcpy_on_path):
    # timeout muy corto -> el worker (que si arranca) no alcanza a responder.
    with pytest.raises(WorkerTimeoutError):
        asyncio.run(
            run_job("ping", {}, interpreter=sys.executable, timeout=0.0001)
        )


def test_run_job_without_fake_arcpy_reports_import_error(monkeypatch):
    # Sin el arcpy falso en PYTHONPATH, el worker real reporta ArcpyImportError
    # como un WorkerFailure controlado (nunca un traceback crudo).
    monkeypatch.delenv("PYTHONPATH", raising=False)
    with pytest.raises(WorkerFailure) as excinfo:
        asyncio.run(
            run_job("ping", {}, interpreter=sys.executable, timeout=30.0)
        )
    assert excinfo.value.error["type"] == "ArcpyImportError"
