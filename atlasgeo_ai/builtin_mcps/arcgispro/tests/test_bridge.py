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


# ---------------------------------------------------------------- Tanda B: UTF-8 y procesos huerfanos
def test_worker_env_fuerza_utf8():
    from arcgis_mcp.bridge import _worker_env

    env = _worker_env()
    assert env["PYTHONUTF8"] == "1" and env["PYTHONIOENCODING"] == "utf-8"


def test_cancelacion_mata_al_worker_y_su_arbol(monkeypatch):
    """CancelledError durante communicate(): el subprocess se mata (no queda arcpy huerfano)."""
    from arcgis_mcp import bridge

    killed: list = []

    class FakeProc:
        pid = 4321
        returncode = None

        async def communicate(self, payload):
            await asyncio.sleep(30)

        def kill(self):
            killed.append("kill")
            self.returncode = -9

        async def wait(self):
            return self.returncode

    async def fake_exec(*a, **k):
        return FakeProc()

    from atlasgeo_ai.core import procs

    trees: list = []
    monkeypatch.setattr(bridge.asyncio, "create_subprocess_exec", fake_exec)
    monkeypatch.setattr(procs, "kill_tree", lambda pid, timeout=None: trees.append(pid) or True)

    async def scenario():
        task = asyncio.ensure_future(bridge.run_job("ping", {}, interpreter="python.exe", timeout=60))
        await asyncio.sleep(0.05)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(scenario())
    assert killed == ["kill"]
    assert trees == [4321]          # el arbol del worker (arcpy lanza hijos), no solo el proceso


def test_worker_env_aisla_interprete_arcgis_pro(monkeypatch, tmp_path):
    """Un interprete de ArcGIS Pro distinto al venv de AtlasGeo no hereda site-packages ni VIRTUAL_ENV."""
    from arcgis_mcp import bridge

    pro_bin = tmp_path / "ArcGIS" / "Pro" / "bin"
    pro_env = pro_bin / "Python" / "envs" / "arcgispro-py3"
    lib_bin = pro_env / "Library" / "bin"
    scripts_dir = pro_env / "Scripts"
    for d in (pro_bin, lib_bin, scripts_dir):
        d.mkdir(parents=True)
    pro_py = pro_env / "python.exe"
    pro_py.write_text("", encoding="utf-8")

    uv_site = tmp_path / "uv" / "Lib" / "site-packages"
    uv_site.mkdir(parents=True)
    monkeypatch.setenv("PYTHONPATH", f"{uv_site}{os.pathsep}{tmp_path / 'otro'}")
    monkeypatch.setenv("VIRTUAL_ENV", str(tmp_path / "uv"))
    monkeypatch.setenv("PYTHONHOME", str(tmp_path / "uv"))
    monkeypatch.delenv("ATLASGEO_ARCPY_INDEX_CACHE_DIR", raising=False)
    monkeypatch.setattr(bridge.sys, "platform", "win32")

    env = bridge._worker_env(str(pro_py))
    assert env["PYTHONPATH"] == str(bridge._ARCGISPRO_DIR)
    assert "VIRTUAL_ENV" not in env
    assert "PYTHONHOME" not in env
    assert env.get("ATLASGEO_ARCPY_INDEX_CACHE_DIR")
    path_parts = env["PATH"].split(os.pathsep)
    for expected in (str(pro_env), str(lib_bin), str(scripts_dir), str(pro_bin)):
        assert expected in path_parts


def test_load_arcpy_error_incluye_interprete_y_causa():
    from arcgis_mcp.worker import _load_arcpy

    try:
        _load_arcpy()
    except RuntimeError as exc:
        msg = str(exc)
        assert sys.executable in msg
        assert "ImportError" in msg or "ModuleNotFoundError" in msg
        assert "ARCPY_PYTHON_PATH" in msg
    else:  # pragma: no cover
        pass
