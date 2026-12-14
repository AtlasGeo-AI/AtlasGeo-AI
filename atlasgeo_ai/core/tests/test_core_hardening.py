"""Endurecimiento de core/: uso acumulado en memoria con volcado diferido (sumando entre instancias), metricas
con ventana deslizante y JobOrchestrator sin fuga de tareas."""

from __future__ import annotations

import asyncio
import json

from atlasgeo_ai.core import metrics as metrics_mod
from atlasgeo_ai.core.activity_store import ActivityStore, read_tool_usage
from atlasgeo_ai.core.event_bus import EventBus
from atlasgeo_ai.core.job_orchestrator import JobOrchestrator
from atlasgeo_ai.core.metrics import MetricsCollector


def _call(tool: str = "run", ok: bool = True) -> dict:
    return {"name": "tool_called", "ts": "2026-10-10T10:00:00",
            "payload": {"server": "qgis", "tool": tool, "success": ok, "duration_ms": 10}}


def test_uso_no_se_reescribe_por_evento_y_se_vuelca_al_flush(tmp_path) -> None:
    st = ActivityStore(tmp_path / "workflow_events.jsonl", flush_interval_s=0)
    for _ in range(5):
        st.append(_call())
    assert not st.usage_path.exists()                      # nada en disco aun
    st.flush_usage()
    assert json.loads(st.usage_path.read_text(encoding="utf-8"))["qgis/run"]["calls"] == 5


def test_dos_instancias_suman_en_vez_de_pisarse(tmp_path) -> None:
    p = tmp_path / "workflow_events.jsonl"
    a, b = ActivityStore(p, flush_interval_s=0), ActivityStore(p, flush_interval_s=0)
    a.append(_call())
    b.append(_call())
    b.append(_call(ok=False))
    a.flush_usage()
    b.flush_usage()
    row = read_tool_usage(p)[0]
    assert (row["calls"], row["ok"], row["fail"]) == (3, 2, 1)


def test_metricas_recuperan_el_estado_con_la_ventana_deslizante(monkeypatch) -> None:
    col = MetricsCollector()
    for _ in range(3):
        col.record("qgis", success=False, duration_ms=5, error="x")
    assert col.snapshot()[0].status == "down"
    for _ in range(metrics_mod.WINDOW_EVENTS):             # los fallos salen de la ventana
        col.record("qgis", success=True, duration_ms=5)
    m = col.snapshot()[0]
    assert m.status == "up"
    assert m.tool_calls_error == 3                         # los contadores acumulados siguen

    clock = [1000.0]
    monkeypatch.setattr(metrics_mod.time, "monotonic", lambda: clock[0])
    col2 = MetricsCollector()
    col2.record("x", success=False, duration_ms=1)
    assert col2.snapshot()[0].status == "down"
    clock[0] += metrics_mod.DEFAULT_WINDOW_S + 1           # el fallo es viejo
    assert col2.snapshot()[0].status == "up"


def test_job_orchestrator_no_acumula_tasks_y_lineage_va_a_hilo() -> None:
    import threading

    seen_threads: list[str] = []

    class _Knowledge:
        def log_execution(self, **kw):
            seen_threads.append(threading.current_thread().name)
            return "nota"

    async def _run() -> None:
        orch = JobOrchestrator(EventBus(), knowledge=_Knowledge())
        for i in range(5):
            job = orch.create(f"j{i}")

            async def fn(_j):
                return {"output_files": []}

            await orch.run(job, fn)
        await asyncio.sleep(0)                              # deja correr los done-callbacks
        assert orch._tasks == {}
        assert seen_threads and all(t != threading.main_thread().name for t in seen_threads)

    asyncio.run(_run())


def test_call_tool_fallido_deja_su_motivo_y_el_panel_lo_sigue_leyendo():
    import logging

    from atlasgeo_ai.tools import gateway_activity

    lineas: list[str] = []

    class _Log(logging.Handler):
        def emit(self, record):
            lineas.append(record.getMessage())

    logger = logging.getLogger("t_event_bus_motivo")
    logger.addHandler(_Log())
    logger.setLevel(logging.INFO)
    bus = EventBus(logger=logger)
    payload = {"tool": "spatial_db_query", "server": "__local__", "success": False, "duration_ms": 141.0,
               "error": "no such table:\n tabla_x"}
    asyncio.run(bus.publish("tool_called", payload))
    assert lineas == ["[gateway] call_tool 'spatial_db_query' -> '__local__' (fail, 141.0ms): no such table: tabla_x"]
    m = gateway_activity._CALL_RE.match(lineas[0].removeprefix("[gateway] "))
    assert m and m.group("state") == "fail" and m.group("error") == "no such table: tabla_x"


def test_job_sin_nada_que_aprender_no_publica_nodo_del_cerebro() -> None:
    """`brain_node` es el id de la leccion o el error que guardo el cerebro: None si no hubo nada que aprender."""
    class _Knowledge:
        def log_execution(self, **kw):
            return None

    async def _run() -> dict:
        orch = JobOrchestrator(EventBus(), knowledge=_Knowledge())
        job = orch.create("j")

        async def fn(_j):
            return {"output_files": []}

        await orch.run(job, fn)
        return job.to_dict()

    out = asyncio.run(_run())
    assert out["brain_node"] is None and "memory_note" not in out
