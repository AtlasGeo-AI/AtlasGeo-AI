"""JobRunner: lanza, cancela y transmite (SSE) los jobs de la WebUI."""

from __future__ import annotations

import asyncio
import json
from typing import Any

from atlasgeo_ai.views.webui.jobs.job import Job, JobCancelled
from atlasgeo_ai.views.webui.jobs.registry import HANDLERS, TITLES

# Jobs que miran job.cancelled ellos mismos (hilos): no se les hace task.cancel() para que cierren limpio.
COOPERATIVE = {"lidar-classify-zones", "lidar-classify-ml", "lidar-train-model", "lidar-auto-dtm"}


class JobRunner:
    """Registro de Jobs activos con stream SSE."""

    def __init__(self) -> None:
        self._jobs: dict[str, Job] = {}
        self._tasks: set[asyncio.Task] = set()
        self._max = 50

    def start(self, kind: str, params: dict[str, Any] | None = None) -> str:
        title = TITLES.get(kind, kind)
        job = Job(kind, title)
        self._jobs[job.id] = job
        if len(self._jobs) > self._max:
            # poda: solo jobs TERMINADOS (los más antiguos primero); nunca uno en ejecución
            excess = len(self._jobs) - self._max
            for old_id in [i for i, j in self._jobs.items() if j.status != "running" and i != job.id]:
                if excess <= 0:
                    break
                self._jobs.pop(old_id, None)
                excess -= 1
        handler = HANDLERS.get(kind)
        if handler is None:
            job.emit("err", f"Tipo de trabajo desconocido: {kind}")
            job.finish("error", f"unknown kind {kind}")
            return job.id
        job.task = asyncio.get_running_loop().create_task(self._run(job, handler, params or {}))
        # referencia fuerte: el loop solo guarda weakrefs a las Task
        self._tasks.add(job.task)
        job.task.add_done_callback(self._tasks.discard)
        return job.id

    def cancel(self, job_id: str) -> bool:
        """Detiene un Job en marcha. Los que trabajan por hilos (LiDAR ML) paran solos en su siguiente latido;
        el resto se cancela en su próximo await (un proceso externo ya lanzado no se mata)."""
        job = self._jobs.get(job_id)
        if job is None or job.status != "running":
            return False
        job.cancel_event.set()
        job.emit("warn", "Deteniendo…")
        if job.kind not in COOPERATIVE and job.task is not None:
            job.task.cancel()
        return True

    async def _run(self, job: Job, handler: Any, params: dict[str, Any]) -> None:
        job.emit("sys", f"Iniciando: {job.title}")
        try:
            from atlasgeo_ai.builtin_mcps.lidar.core import pdal_cli

            pdal_cli.cancel_check.set(lambda: job.cancelled)   # los hilos del Job lo heredan: PDAL se mata al cancelar
        except ImportError:
            pass
        try:
            await handler(job, params)
            job.emit("ok", "Proceso completado correctamente")
            job.finish("success")
        except (JobCancelled, asyncio.CancelledError):
            job.emit("warn", "Proceso detenido por el usuario")
            job.finish("cancelled")
        except SystemExit as exc:
            msg = str(exc) or "cancelado"
            job.emit("err", f"[error] {msg}")
            job.finish("error", msg)
        except Exception as exc:  # noqa: BLE001
            if job.cancelled:                   # el hilo lanzó su propia excepción de cancelación
                job.emit("warn", "Proceso detenido por el usuario")
                job.finish("cancelled")
                return
            msg = f"{type(exc).__name__}: {exc}"
            job.emit("err", f"[error] {msg}")
            job.finish("error", msg)

    def get(self, job_id: str) -> Job | None:
        return self._jobs.get(job_id)

    def list(self) -> list[dict[str, Any]]:
        return [j.snapshot() for j in reversed(list(self._jobs.values()))]

    async def stream(self, job_id: str):
        """Generador SSE: primero el buffer y luego las líneas vivas."""
        job = self.get(job_id)
        if job is None:
            yield {"event": "error", "data": json.dumps({"error": "job no encontrado"})}
            return
        sent_n = 0
        idle = 0.0
        while True:
            fresh = [r for r in list(job.lines) if r["n"] > sent_n]      # por nº de línea: no se pierde la cola final
            for row in fresh:
                yield {"event": "line", "data": json.dumps(row)}
                sent_n = row["n"]
            if job.status != "running":
                # última pasada: líneas emitidas justo antes de terminar (p. ej. el resultado `[autodtm]`)
                for row in [r for r in list(job.lines) if r["n"] > sent_n]:
                    yield {"event": "line", "data": json.dumps(row)}
                    sent_n = row["n"]
                yield {"event": "done", "data": json.dumps({"status": job.status, "error": job.error})}
                return
            await asyncio.sleep(0.2)
            idle = 0.0 if fresh else idle + 0.2
            if idle >= 15:
                idle = 0.0
                yield {"event": "ping", "data": ""}
