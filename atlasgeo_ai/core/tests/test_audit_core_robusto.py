# ==============================================================================
# SCRIPT_ID: core_audit_robusto_tests
# DESCRIPTION: Auditoria de robustez de core: JobOrchestrator (bus roto,
#   cancelacion, poda sin matar jobs en curso) y ActivityStore (perfil/JSONL
#   corrupto, payload gigante, rotacion). Sin LLM, todo en tmp_path.
# INPUTS: {}
# OUTPUTS: {"asserts": "ningun fallo del bus/disco deja un job colgado"}
# DEPENDENCIES: [pytest, core.activity_store, core.job_orchestrator]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import asyncio
import json
from pathlib import Path

from atlasgeo_ai.core.activity_store import (
    MAX_EVENT_LINE_BYTES,
    ActivityStore,
    read_events,
    read_tool_usage,
)
from atlasgeo_ai.core.event_bus import EventBus
from atlasgeo_ai.core.job_orchestrator import JobOrchestrator


class _BusRoto:
    """EventBus cuyo publish siempre falla (disco lleno, suscriptor roto)."""

    async def publish(self, name, payload):
        raise OSError("disco lleno")


def test_orquestador_sobrevive_a_un_bus_que_falla():
    orch = JobOrchestrator(_BusRoto())

    async def fn(job):
        return {"ok": True}

    async def main():
        job = orch.create("demo")
        await orch.run(job, fn, lineage=False)
        return job

    job = asyncio.run(main())
    assert job.status == "success"
    assert job.finished_at is not None


def test_cancelar_job_en_curso_no_se_cuelga_y_limpia_tasks(tmp_path):
    orch = JobOrchestrator(EventBus(store=ActivityStore(tmp_path / "ev.jsonl")))

    async def lento(job):
        await asyncio.sleep(60)

    async def main():
        job = orch.create("largo")
        runner = asyncio.create_task(orch.run(job, lento, lineage=False))
        for _ in range(50):  # esperar a que la task exista
            if job.id in orch._tasks:
                break
            await asyncio.sleep(0.01)
        assert await asyncio.wait_for(orch.cancel(job.id), timeout=5) is True
        with_exc = None
        try:
            await asyncio.wait_for(runner, timeout=5)
        except asyncio.CancelledError as exc:  # run() propaga la cancelacion
            with_exc = exc
        assert with_exc is not None or job.status == "cancelled"
        # cancelar de nuevo / un id desconocido no revienta
        assert await orch.cancel(job.id) is False
        assert await orch.cancel("no-existe") is False
        return job

    job = asyncio.run(main())
    assert job.status == "cancelled"
    assert job.finished_at is not None
    assert orch._tasks == {}


def test_poda_de_jobs_no_elimina_los_que_estan_corriendo():
    orch = JobOrchestrator(EventBus(), max_jobs=3)

    async def main():
        gate = asyncio.Event()

        async def espera(job):
            await gate.wait()

        vivos = [orch.create(f"v{i}") for i in range(2)]
        tasks = [asyncio.create_task(orch.run(j, espera, lineage=False)) for j in vivos]
        await asyncio.sleep(0.05)
        for i in range(10):  # inunda: fuerza la poda repetidamente
            orch.create(f"x{i}")
        assert all(orch.get(j.id) is not None for j in vivos)
        gate.set()
        await asyncio.gather(*tasks)

    asyncio.run(main())


def test_read_tool_usage_tolera_json_corrupto(tmp_path):
    path = tmp_path / "ev.jsonl"
    usage = tmp_path / "tool_usage.json"
    usage.write_text("[1, 2, 3]", encoding="utf-8")  # lista, no dict
    assert read_tool_usage(path) == []
    usage.write_text(json.dumps({
        "a/x": {"server": "a", "tool": "x", "calls": "muchas", "total_ms": "n/a"},
        "b/y": {"server": "b", "tool": "y", "calls": 3, "total_ms": 30.0},
        "c/z": "no es fila",
    }), encoding="utf-8")
    rows = read_tool_usage(path)
    assert [r["tool"] for r in rows] == ["y", "x"]
    assert rows[0]["avg_ms"] == 10.0 and rows[1]["avg_ms"] == 0.0


def test_flush_usage_con_fila_corrupta_en_disco_no_se_atasca(tmp_path):
    path = tmp_path / "ev.jsonl"
    (tmp_path / "tool_usage.json").write_text(
        json.dumps({"s/t": {"server": "s", "tool": "t", "calls": "x", "ok": None, "total_ms": "?"}}),
        encoding="utf-8",
    )
    store = ActivityStore(path, flush_interval_s=0)
    store.append({"name": "tool_called", "ts": "t",
                  "payload": {"server": "s", "tool": "t", "success": True, "duration_ms": 5}})
    store.flush_usage()
    rows = read_tool_usage(path)
    assert rows and rows[0]["calls"] == 1  # se sobrescribe la basura y se sigue contando
    assert store._pending == {}


def test_evento_gigante_se_trunca_y_el_archivo_no_crece_sin_limite(tmp_path):
    path = tmp_path / "ev.jsonl"
    store = ActivityStore(path, max_bytes=200_000, flush_interval_s=0)
    store.append({"name": "tool_called", "ts": "t", "payload": {"blob": "x" * 5_000_000}})
    assert path.stat().st_size < MAX_EVENT_LINE_BYTES + 1000
    ev = read_events(path)
    assert ev[0]["name"] == "tool_called"
    assert ev[0]["payload"]["truncado"] is True
    for i in range(3000):
        store.append({"name": "x", "ts": "t", "payload": {"i": i, "pad": "y" * 100}})
    assert path.stat().st_size <= 200_000 + 1000


def test_read_events_anidamiento_hostil_no_lanza(tmp_path):
    path = tmp_path / "ev.jsonl"
    bomba = "[" * 200_000 + "]" * 200_000
    path.write_text('{"name":"ok","payload":{}}\n' + bomba + "\n", encoding="utf-8")
    assert [e["name"] for e in read_events(path)] == ["ok"]


def test_append_sobre_ruta_imposible_no_lanza(tmp_path):
    bloqueo = tmp_path / "es_un_archivo"
    bloqueo.write_text("x", encoding="utf-8")
    store = ActivityStore(bloqueo / "sub" / "ev.jsonl", flush_interval_s=0)
    store.append({"name": "x", "payload": {}, "ts": "t"})  # no debe lanzar
    assert read_events(Path(bloqueo) / "sub" / "ev.jsonl") == []
