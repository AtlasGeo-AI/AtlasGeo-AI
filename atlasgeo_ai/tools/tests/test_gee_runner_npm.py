"""SEC-14: el cliente JS de Earth Engine se instala en una version fija y sin ejecutar scripts de npm."""

from __future__ import annotations

import shutil
from types import SimpleNamespace

from atlasgeo_ai.tools import gee_runner


def test_npm_install_version_fija_y_sin_scripts(tmp_path, monkeypatch):
    llamadas = []
    estados = iter([{"installed": False, "node": True}, {"installed": True, "node": True}])
    monkeypatch.setattr(gee_runner, "js_status", lambda: next(estados))
    monkeypatch.setattr(shutil, "which", lambda name: "npm")
    monkeypatch.setattr(gee_runner, "node_dir", lambda: tmp_path)
    monkeypatch.setattr(gee_runner.subprocess, "run",
                        lambda argv, **kw: llamadas.append(argv) or SimpleNamespace(returncode=0, stdout="", stderr=""))
    assert gee_runner.install_js_client()["ok"]
    argv = llamadas[0]
    assert "--ignore-scripts" in argv
    assert f"{gee_runner.EE_JS_PACKAGE}@{gee_runner.EE_JS_VERSION}" in argv
    assert gee_runner.EE_JS_VERSION and gee_runner.EE_JS_VERSION[0].isdigit()
