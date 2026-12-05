"""gee_runner: topes de tiempo e instalacion del cliente JavaScript (sin red)."""

from __future__ import annotations

from atlasgeo_ai.tools import gee_runner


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
