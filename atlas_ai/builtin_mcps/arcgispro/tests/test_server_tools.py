"""Prueba las tools de Layer A (server.py) end-to-end a nivel de funcion
Python (sin levantar el transporte stdio de FastMCP), sustituyendo
arcgis_mcp.bridge.run_job por un doble en memoria. @mcp.tool() en la
libreria mcp.server.fastmcp devuelve la funcion original sin envolverla,
asi que las tools se pueden invocar directamente como corutinas.
"""

from __future__ import annotations

import asyncio

import pytest

from arcgis_mcp import server
from arcgis_mcp.bridge import WorkerFailure


@pytest.fixture(autouse=True)
def _reset_path_guard():
    server._path_guard_singleton = None
    yield
    server._path_guard_singleton = None


@pytest.fixture()
def allowed_root(tmp_path, monkeypatch):
    monkeypatch.setenv("ARCGIS_MCP_ALLOWED_ROOTS", str(tmp_path))
    return tmp_path


def _install_fake_run_job(monkeypatch, calls, *, result=None, raises=None):
    async def _fake_run_job(action, params=None, *, timeout=300.0, **kwargs):
        calls.append((action, params, timeout))
        if raises is not None:
            raise raises
        return result

    monkeypatch.setattr(server, "run_job", _fake_run_job)


def test_health_check_reports_missing_arcpy_python_path(monkeypatch, allowed_root):
    monkeypatch.delenv("ARCPY_PYTHON_PATH", raising=False)
    outcome = asyncio.run(server.health_check())
    assert outcome["status"] == "ok"
    assert outcome["arcpy_python_path_configured"] is False
    assert outcome["allowed_roots"] == [str(allowed_root.resolve())]


def test_run_arcpy_tool_requires_confirm_for_destructive_name(monkeypatch, allowed_root):
    calls: list = []
    _install_fake_run_job(monkeypatch, calls, result={"whatever": True})
    # run_arcpy_tool no valida el regex el mismo (eso lo hace worker.py), pero
    # confirmamos que sin confirm=true una tool "destructiva" no llega al worker.
    outcome = asyncio.run(
        server.run_arcpy_tool(toolbox="management", tool_name="DeleteRows", params={})
    )
    assert outcome["status"] == "confirmation_required"
    assert calls == []


def test_run_arcpy_tool_confirmed_destructive_reaches_worker(monkeypatch, allowed_root):
    calls: list = []
    _install_fake_run_job(monkeypatch, calls, result="deleted")
    outcome = asyncio.run(
        server.run_arcpy_tool(
            toolbox="management", tool_name="DeleteRows", params={}, confirm=True
        )
    )
    assert outcome == {"status": "ok", "result": "deleted"}
    assert calls == [("run_generic_tool", {"toolbox": "management", "tool_name": "DeleteRows", "params": {}}, 300.0)]


def test_run_arcpy_tool_resolves_declared_path_params(monkeypatch, allowed_root):
    calls: list = []
    _install_fake_run_job(monkeypatch, calls, result="ok")
    out_file = allowed_root / "out.shp"
    outcome = asyncio.run(
        server.run_arcpy_tool(
            toolbox="analysis",
            tool_name="Buffer",
            params={"in_features": "roads", "out_feature_class": str(out_file)},
            path_params=["out_feature_class"],
        )
    )
    assert outcome["status"] == "ok"
    action, params, _timeout = calls[0]
    assert params["params"]["out_feature_class"] == str(out_file.resolve())


def test_run_arcpy_tool_rejects_path_outside_allowed_roots(monkeypatch, allowed_root, tmp_path_factory):
    calls: list = []
    _install_fake_run_job(monkeypatch, calls, result="ok")
    outside = tmp_path_factory.mktemp("outside") / "evil.shp"
    outcome = asyncio.run(
        server.run_arcpy_tool(
            toolbox="analysis",
            tool_name="Buffer",
            params={"out_feature_class": str(outside)},
            path_params=["out_feature_class"],
        )
    )
    assert outcome["status"] == "error"
    assert outcome["error_type"] == "PathAccessError"
    assert calls == []


def test_delete_dataset_requires_confirm(monkeypatch, allowed_root):
    calls: list = []
    _install_fake_run_job(monkeypatch, calls, result="deleted")
    outcome = asyncio.run(server.delete_dataset(path=str(allowed_root / "x.gdb")))
    assert outcome["status"] == "confirmation_required"
    assert calls == []


def test_delete_dataset_confirmed_calls_worker_with_resolved_path(monkeypatch, allowed_root):
    calls: list = []
    _install_fake_run_job(monkeypatch, calls, result="deleted")
    target = allowed_root / "x.gdb"
    outcome = asyncio.run(server.delete_dataset(path=str(target), confirm=True))
    assert outcome == {"status": "ok", "result": "deleted"}
    action, params, _timeout = calls[0]
    assert action == "curated:delete_dataset"
    assert params["path"] == str(target.resolve())


def test_buffer_features_translates_worker_failure_to_error_envelope(monkeypatch, allowed_root):
    calls: list = []
    _install_fake_run_job(
        monkeypatch, calls, raises=WorkerFailure({"type": "ArcpyExecutionError", "message": "boom"})
    )
    outcome = asyncio.run(
        server.buffer_features(
            in_path=str(allowed_root / "roads.shp"),
            out_path=str(allowed_root / "buf.shp"),
            distance="10 Meters",
        )
    )
    assert outcome["status"] == "error"
    assert outcome["error_type"] == "ArcpyExecutionError"


def test_buffer_features_without_allowed_roots_fails_closed(monkeypatch):
    monkeypatch.delenv("ARCGIS_MCP_ALLOWED_ROOTS", raising=False)
    server._path_guard_singleton = None
    calls: list = []
    _install_fake_run_job(monkeypatch, calls, result="ok")
    outcome = asyncio.run(
        server.buffer_features(in_path="roads.shp", out_path="buf.shp", distance="10 Meters")
    )
    assert outcome["status"] == "error"
    assert outcome["error_type"] == "PathAccessError"
    assert calls == []


def test_list_arcpy_toolboxes_delegates_to_worker(monkeypatch, allowed_root):
    calls: list = []
    _install_fake_run_job(monkeypatch, calls, result={"toolboxes": ["management", "analysis"]})
    outcome = asyncio.run(server.list_arcpy_toolboxes())
    assert outcome == {"status": "ok", "result": {"toolboxes": ["management", "analysis"]}}
    assert calls[0][0] == "list_toolbox_members"


# ---------------------------------------------------------------- cargar capas en ArcGIS Pro


def test_load_layers_in_arcgis_crea_proyecto_y_lo_abre(monkeypatch, allowed_root):
    calls: list = []
    _install_fake_run_job(monkeypatch, calls, result={"added": [{"data": "x", "layer": "x"}], "errors": []})
    opened: list = []
    monkeypatch.setattr(server.os, "startfile", lambda p: opened.append(p), raising=False)
    shp = allowed_root / "zona.shp"
    out = asyncio.run(server.load_layers_in_arcgis([str(shp)]))
    assert out["status"] == "ok" and out["opened_in_pro"] == {"opened": True}
    action, params, _ = calls[0]
    assert action == "curated:add_layers_to_project"
    assert params["project_path"].endswith("AtlasAI.aprx") and params["data_paths"] == [str(shp.resolve())]
    assert opened == [params["project_path"]]


def test_load_layers_in_arcgis_no_abre_si_no_anadio_nada_y_respeta_pathguard(monkeypatch, allowed_root, tmp_path_factory):
    calls: list = []
    _install_fake_run_job(monkeypatch, calls, result={"added": [], "errors": [{"data": "x", "error": "no existe"}]})
    opened: list = []
    monkeypatch.setattr(server.os, "startfile", lambda p: opened.append(p), raising=False)
    out = asyncio.run(server.load_layers_in_arcgis([str(allowed_root / "a.shp")]))
    assert out["status"] == "ok" and "opened_in_pro" not in out and opened == []
    fuera = tmp_path_factory.mktemp("fuera") / "b.shp"
    bad = asyncio.run(server.load_layers_in_arcgis([str(fuera)]))
    assert bad["error_type"] == "PathAccessError" and len(calls) == 1


def test_queue_layers_for_pro_session_escribe_cola_y_toolbox(monkeypatch, allowed_root, tmp_path, tmp_path_factory):
    import json

    monkeypatch.setenv("ATLAS_AI_HOME", str(tmp_path / "perfil"))
    out = asyncio.run(server.queue_layers_for_pro_session([str(allowed_root / "a.shp")], map_name="ZEE"))
    assert out["status"] == "ok"
    queue = json.loads((tmp_path / "perfil" / "arcgis" / "queue.json").read_text(encoding="utf-8"))
    assert queue["items"][0]["map"] == "ZEE" and queue["items"][0]["paths"] == [str((allowed_root / "a.shp").resolve())]
    pyt = (tmp_path / "perfil" / "arcgis" / "AtlasBridge.pyt").read_text(encoding="utf-8")
    assert "__QUEUE_PATH__" not in pyt and "queue.json" in pyt
    bad = asyncio.run(server.queue_layers_for_pro_session([str(tmp_path_factory.mktemp("fuera") / "x.shp")]))
    assert bad["error_type"] == "PathAccessError"
