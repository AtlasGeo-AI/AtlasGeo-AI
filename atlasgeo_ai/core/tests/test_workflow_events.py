"""Tests del workflow en tiempo real (F1): ActivityStore (JSONL + rotacion), Router (tool_started/tool_called con
call_id), JobOrchestrator (track/step/estado) y gateway_activity (running, jobs, backends). Sin LLM."""

from __future__ import annotations

import asyncio
import logging
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from mcp.types import Tool

from atlasgeo_ai.core.activity_store import ActivityStore, read_events
from atlasgeo_ai.core.event_bus import EventBus
from atlasgeo_ai.core.job_orchestrator import JobOrchestrator
from atlasgeo_ai.gateway.router import Router
from atlasgeo_ai.tools.gateway_activity import _from_events

LOG = logging.getLogger("test_workflow_events")


def _bus(tmp_path: Path) -> tuple[EventBus, Path]:
    path = tmp_path / "ev.jsonl"
    return EventBus(store=ActivityStore(path)), path


def test_store_escribe_y_lee_y_rota(tmp_path):
    path = tmp_path / "ev.jsonl"
    store = ActivityStore(path, max_bytes=400)
    for i in range(40):
        store.append({"name": "x", "payload": {"i": i}, "ts": "2026-01-01T00:00:00"})
    events = read_events(path)
    assert events and events[-1]["payload"]["i"] == 39
    assert path.stat().st_size <= 400 + 100  # rotó (conserva la segunda mitad)
    assert len(events) < 40


def test_read_events_ignora_lineas_corruptas(tmp_path):
    path = tmp_path / "ev.jsonl"
    path.write_text('{"name":"a","payload":{}}\nNO_JSON\n{"sin":"name"}\n', encoding="utf-8")
    assert [e["name"] for e in read_events(path)] == ["a"]


def test_router_publica_started_y_called_con_mismo_call_id(tmp_path):
    bus, path = _bus(tmp_path)
    router = Router(LOG, event_bus=bus)

    async def handler(args):
        return {"isError": False, "content": []}

    router.register_local(Tool(name="mi_tool", inputSchema={"type": "object"}), handler)
    asyncio.run(router.call_tool("mi_tool", {"a": 1, "b": 2}))

    ev = read_events(path)
    names = [e["name"] for e in ev]
    assert names == ["tool_started", "tool_called"]
    assert ev[0]["payload"]["call_id"] == ev[1]["payload"]["call_id"]
    assert ev[0]["payload"]["arg_keys"] == ["a", "b"]
    assert ev[1]["payload"]["success"] is True


def test_router_marca_error_si_el_handler_devuelve_iserror(tmp_path):
    bus, path = _bus(tmp_path)
    router = Router(LOG, event_bus=bus)

    async def handler(args):
        return {"isError": True, "content": [{"type": "text", "text": "mal"}]}

    router.register_local(Tool(name="falla", inputSchema={"type": "object"}), handler)
    asyncio.run(router.call_tool("falla", {}))
    assert read_events(path)[-1]["payload"]["success"] is False


def test_orchestrator_track_pasos_y_estado(tmp_path):
    bus, path = _bus(tmp_path)
    orch = JobOrchestrator(bus)

    async def fn(job):
        async with orch.step(job, "uno"):
            pass
        async with orch.step(job, "dos"):
            pass
        return {"ok": True, "output_files": ["a.pdf"]}

    result = asyncio.run(orch.track("demo", fn))
    assert result["ok"] is True
    job = orch.list_jobs()[0]
    assert job.status == "success" and [s.status for s in job.steps] == ["success", "success"]
    assert job.output_files == ["a.pdf"]
    names = [e["name"] for e in read_events(path)]
    assert names[0] == "job_started" and names[-1] == "job_done"


def test_orchestrator_paso_en_error_marca_job_en_error(tmp_path):
    bus, _ = _bus(tmp_path)
    orch = JobOrchestrator(bus)

    async def fn(job):
        st = orch.add_step(job, "sandbox")
        await orch.start_step(job, st)
        await orch.finish_step(job, st, "error", "boom")
        return {"isError": False}

    asyncio.run(orch.track("demo", fn))
    job = orch.list_jobs()[0]
    assert job.status == "error" and job.error == "boom"


def test_orchestrator_iserror_en_resultado(tmp_path):
    bus, _ = _bus(tmp_path)
    orch = JobOrchestrator(bus)

    async def fn(job):
        return {"isError": True, "content": [{"type": "text", "text": "fallo x"}]}

    asyncio.run(orch.track("demo", fn))
    assert orch.list_jobs()[0].status == "error"


def test_orchestrator_track_relanza_si_la_funcion_lanza(tmp_path):
    bus, _ = _bus(tmp_path)
    orch = JobOrchestrator(bus)

    async def fn(job):
        raise ValueError("kaput")

    with pytest.raises(RuntimeError, match="kaput"):
        asyncio.run(orch.track("demo", fn))
    assert orch.list_jobs()[0].status == "error"


def _evt(name, payload, ts):
    return {"name": name, "payload": payload, "ts": ts}


def test_from_events_running_jobs_y_backends():
    now = datetime(2026, 9, 18, 12, 0, 30)
    t = lambda s: (datetime(2026, 9, 18, 12, 0, 0) + timedelta(seconds=s)).isoformat(timespec="seconds")
    events = [
        _evt("backend_up", {"server": "qgis", "tools": 10}, t(0)),
        _evt("tool_started", {"call_id": "a1", "server": "qgis", "tool": "run_processing", "arg_keys": ["alg"]}, t(5)),
        _evt("tool_called", {"call_id": "a1", "server": "qgis", "tool": "run_processing", "success": True, "duration_ms": 900}, t(6)),
        _evt("tool_started", {"call_id": "b2", "server": "lidar", "tool": "generate_dem", "arg_keys": []}, t(20)),
        _evt("job_started", {"id": "j1", "name": "reporte:x"}, t(21)),
        _evt("job_step", {"id": "j1", "step": "Armar", "status": "running"}, t(21)),
        _evt("job_step", {"id": "j1", "step": "Armar", "status": "success", "detail": "2 bloques"}, t(22)),
    ]
    d = _from_events(events, now=now)
    assert d["backends"]["qgis"]["status"] == "up"
    assert d["backends"]["qgis"]["calls"]["total"] == 1
    assert [r["tool"] for r in d["running"]] == ["generate_dem"]
    assert d["running"][0]["elapsed_s"] == 10.0
    assert d["activity"][0]["state"] == "ok"
    job = d["jobs"][0]
    assert job["name"] == "reporte:x" and job["status"] == "running"
    assert job["steps"] == [{"name": "Armar", "status": "success", "detail": "2 bloques"}]


def test_from_events_descarta_running_obsoleto():
    now = datetime(2026, 9, 18, 13, 0, 0)
    events = [_evt("tool_started", {"call_id": "z", "server": "s", "tool": "t"}, "2026-09-18T12:00:00")]
    assert _from_events(events, now=now)["running"] == []


def test_workflow_muestra_backends_del_catalogo_sin_arrancar_el_gateway(monkeypatch):
    """Antes el workflow solo mostraba backends con eventos: supabase/local/postgis/metashape no aparecian."""
    from atlasgeo_ai.tools import gateway_activity as ga

    monkeypatch.setattr(ga, "_catalog_cache", None)
    monkeypatch.setattr(ga, "read_events", lambda *a, **k: [])
    monkeypatch.setattr(ga, "_from_log", lambda *a, **k: {"backends": {}, "activity": []})
    d = ga.gateway_activity()
    for name in ("__local__", "postgis", "metashape", "supabase", "arcgispro", "envi", "rustgis"):
        assert name in d["backends"], name
    assert d["backends"]["supabase"]["status"] in ("unconfigured", "idle")


def test_el_catalogo_no_pisa_el_estado_real(monkeypatch):
    from atlasgeo_ai.tools import gateway_activity as ga

    monkeypatch.setattr(ga, "_catalog_cache", None)
    data = ga._with_catalog({"backends": {"qgis": {"status": "down", "tools": 3, "last_seen": "x"}}})
    assert data["backends"]["qgis"]["status"] == "down" and data["backends"]["qgis"]["tools"] == 3


def _ev_cli(name: str, **payload) -> dict:
    return {"name": name, "payload": payload, "ts": "2026-01-01T10:00:00"}


def test_clientes_llm_agrupados_por_nombre_y_sesiones_cerradas():
    events = [
        _ev_cli("client_seen", session="a", client="claude-code"),
        _ev_cli("client_seen", session="b", client="claude-code"),
        _ev_cli("client_seen", session="c", client="codex"),
        _ev_cli("tool_started", call_id="1", server="qgis", tool="t", client="codex", session="c"),
        _ev_cli("client_left", session="b"),
    ]
    out = _from_events(events, now=datetime(2026, 1, 1, 10, 0, 5))
    by_name = {c["name"]: c for c in out["clients"]}
    assert by_name["Claude Code"]["sessions"] == 1
    assert by_name["Codex (ChatGPT)"] == {"name": "Codex (ChatGPT)", "sessions": 1, "running": 1}


def test_daemon_started_descarta_sesiones_de_un_daemon_anterior():
    events = [_ev_cli("client_seen", session="a", client="claude-code"), _ev_cli("daemon_started")]
    assert _from_events(events)["clients"] == []


def test_nombre_legible_del_cliente_llm():
    from atlasgeo_ai.tools.gateway_activity import client_label

    assert client_label("local-agent-mode-atlasgeo-gateway") == "Claude"
    assert client_label("codex-mcp-client") == "Codex (ChatGPT)"
    assert client_label("gemini-cli-mcp-client") == "Gemini"
    assert client_label("algo-raro") == "algo-raro"
    assert client_label("") == "cliente"


def test_backend_retirado_no_aparece_aunque_tenga_eventos_viejos(monkeypatch):
    """Un servidor que ya no existe (p. ej. uno retirado) y solo queda en el historial de eventos no se dibuja."""
    from atlasgeo_ai.tools import gateway_activity as ga

    monkeypatch.setattr(ga, "_catalog_cache", None)
    data = ga._with_catalog({"backends": {"servidor_retirado": {"status": "up", "tools": 6, "last_seen": "x"},
                                          "qgis": {"status": "up", "tools": 3, "last_seen": "x"}}})
    assert "servidor_retirado" not in data["backends"]
    assert data["backends"]["qgis"]["tools"] == 3


def test_sin_registro_legible_no_se_quita_ningun_backend(monkeypatch):
    from atlasgeo_ai.gateway import config
    from atlasgeo_ai.tools import gateway_activity as ga

    def registro_roto():
        raise ValueError("config ilegible")

    monkeypatch.setattr(ga, "_catalog_cache", None)
    monkeypatch.setattr(config, "get_server_registry", registro_roto)
    assert ga.known_backends() is None
    data = ga._with_catalog({"backends": {"otro": {"status": "up", "tools": 1, "last_seen": "x"}}})
    assert "otro" in data["backends"]
