"""gee_runner: ejecucion de codigo Python con `ee` simulado (sin red)."""

from __future__ import annotations

from types import SimpleNamespace

from atlasgeo_ai.tools import gee_runner


def _fake_ee():
    class Task:
        def __init__(self):
            self.id = "TASK1"

        def start(self):
            return None

    return SimpleNamespace(batch=SimpleNamespace(Task=Task), Number=lambda x: x)


def test_runs_code_and_returns_result_and_stdout():
    res = gee_runner.run_python(_fake_ee(), "print('hola')\nresult = {'a': 1}", timeout=10)
    assert res["stdout"] == "hola"
    assert res["result"] == {"a": 1}


def test_namespace_helpers_visible():
    res = gee_runner.run_python(_fake_ee(), "result = AOI", timeout=10, namespace={"AOI": "geom"})
    assert res["result"] == "geom"


def test_collects_task_ids():
    code = "t = ee.batch.Task()\nt.start()"
    res = gee_runner.run_python(_fake_ee(), code, timeout=10)
    assert res["task_ids"] == ["TASK1"]


def test_blocks_dangerous_ast():
    res = gee_runner.run_python(_fake_ee(), "import os\nos.system('echo x')", timeout=10)
    assert "error" in res and "AST" in res["error"]


def test_blocks_disallowed_import_at_runtime():
    res = gee_runner.run_python(_fake_ee(), "import socket", timeout=10)
    assert "error" in res


def test_no_open_builtin():
    res = gee_runner.run_python(_fake_ee(), "open('x.txt','w')", timeout=10)
    assert "error" in res


def test_user_exception_reported():
    res = gee_runner.run_python(_fake_ee(), "raise ValueError('mal')", timeout=10)
    assert "ValueError: mal" in res["error"]


def test_timeout():
    res = gee_runner.run_python(_fake_ee(), "import time\ntime.sleep(3)", timeout=0.2)
    assert res.get("timeout") is True


def test_clamp_timeout():
    assert gee_runner.clamp_timeout("x") == gee_runner.DEFAULT_TIMEOUT_S
    assert gee_runner.clamp_timeout(1) == 5.0
    assert gee_runner.clamp_timeout(10**6) == gee_runner.MAX_TIMEOUT_S


def test_install_js_client_sin_node(monkeypatch):
    import shutil

    from atlasgeo_ai.tools import gee_runner

    monkeypatch.setattr(gee_runner, "node_ready", lambda: (False, "falta"))
    monkeypatch.setattr(shutil, "which", lambda _n: None)
    res = gee_runner.install_js_client()
    assert "Node" in res["error"]


def test_install_js_client_ya_instalado(monkeypatch):
    from atlasgeo_ai.tools import gee_runner

    monkeypatch.setattr(gee_runner, "node_ready", lambda: (True, ""))
    assert gee_runner.install_js_client()["ok"] is True
