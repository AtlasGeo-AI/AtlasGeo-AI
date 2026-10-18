# ==============================================================================
# SCRIPT_ID: core_running_stuck_tests
# DESCRIPTION: Llamadas "pegadas" en la vista Workflow: se cierran solas si el backend
#   se reinicia/cae, se pueden descartar y se puede matar el programa asociado.
# INPUTS: {}
# OUTPUTS: {"asserts": "estado running, cancelacion, lista cerrada de procesos"}
# DEPENDENCIES: [pytest, fastapi]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace

from atlasgeo_ai.tools.gateway_activity import _from_events as _raw_from_events

NOW = datetime(2026, 10, 10, 12, 0, 30)


def _from_events(events):
    return _raw_from_events(events, now=NOW)


def _ev(name, **payload):
    return {"name": name, "payload": payload, "ts": "2026-10-10T12:00:00"}


def test_una_llamada_pendiente_se_cierra_cuando_el_backend_se_reinicia_o_cae():
    ev = [_ev("tool_started", call_id="a", server="envi", tool="run_envi_task"),
          _ev("tool_started", call_id="b", server="qgis", tool="run_processing"),
          _ev("backend_up", server="envi", tools=9)]
    running = _from_events(ev)["running"]
    assert [r["tool"] for r in running] == ["run_processing"]          # la de envi ya no puede terminar
    ev.append(_ev("backend_down", server="qgis", reason="rc=1"))
    assert _from_events(ev)["running"] == []


def test_tool_cancelled_descarta_una_todas_las_de_un_servidor_o_todo():
    base = [_ev("tool_started", call_id="a", server="envi", tool="t1"),
            _ev("tool_started", call_id="b", server="envi", tool="t2"),
            _ev("tool_started", call_id="c", server="qgis", tool="t3")]
    assert {r["call_id"] for r in _from_events(base + [_ev("tool_cancelled", call_id="a")])["running"]} == {"b", "c"}
    assert {r["call_id"] for r in _from_events(base + [_ev("tool_cancelled", server="envi")])["running"]} == {"c"}
    assert _from_events(base + [_ev("tool_cancelled")])["running"] == []


def test_kill_software_solo_acepta_la_lista_cerrada():
    from atlasgeo_ai.tools import process_control as pc

    calls = []

    def fake_run(cmd, **kw):
        calls.append(cmd)
        return SimpleNamespace(returncode=0 if "envi.exe" in cmd or "pkill" in cmd[0] and "envi" == cmd[-1] else 128)

    res = pc.kill_software("envi", run=fake_run)
    assert res["software"] == "envi" and len(res["killed"]) + len(res["not_running"]) == len(pc.KILLABLE["envi"])
    assert "error" in pc.kill_software("cmd.exe && del *", run=fake_run)
    assert all(c[0] in ("taskkill", "pkill") for c in calls)


def test_endpoints_de_descartar_y_matar(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from atlasgeo_ai.tools import process_control as pc
    from atlasgeo_ai.views.webui.server import app

    monkeypatch.setenv("ATLASGEO_HOME", str(tmp_path / "h"))
    monkeypatch.setattr(pc, "kill_software", lambda name, **k: {"software": name, "killed": ["envi.exe"], "not_running": []})
    c = TestClient(app)
    assert c.post("/api/running/cancel", json={"server": "envi"}).json()["status"] == "ok"
    assert c.post("/api/processes/kill", json={"software": "envi"}).status_code == 400          # sin confirm
    assert c.post("/api/processes/kill", json={"software": "envi", "confirm": True}).json()["killed"] == ["envi.exe"]
