# ==============================================================================
# SCRIPT_ID: core_job_orchestrator
# DESCRIPTION: Ciclo de vida de trabajos orquestados por el gateway (Fase 2.1
#   del plan de desarrollo): scripts, consultas o pipelines multi-paso
#   lanzados por herramientas MCP que quieren progreso/estado visible en la
#   WebUI en tiempo real (vía EventBus) y linaje automático en Obsidian al
#   terminar (Regla Memory-First). Distinto de `atlas_ai.tools.console.Job`,
#   que es el motor de trabajos deterministas de la WebUI (instalar MCP,
#   skill, etc.) — ese ya funciona y no se toca aquí.
# INPUTS: {"name": "str", "parent_job_id": "str | None"}
# OUTPUTS: {"Job": "id, status, steps, output_files"}
# DEPENDENCIES: [asyncio]
# ==============================================================================

from __future__ import annotations

import asyncio
import contextlib
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Awaitable, Callable, Literal
from uuid import uuid4

from atlas_ai.core.event_bus import EventBus

JobStatus = Literal["pending", "running", "success", "error", "cancelled"]


@dataclass
class JobStep:
    name: str
    status: JobStatus = "pending"
    started_at: str | None = None
    finished_at: str | None = None
    detail: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "status": self.status,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "detail": self.detail,
        }


@dataclass
class Job:
    name: str
    id: str = field(default_factory=lambda: uuid4().hex[:10])
    status: JobStatus = "pending"
    steps: list[JobStep] = field(default_factory=list)
    started_at: str = field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))
    finished_at: str | None = None
    output_files: list[str] = field(default_factory=list)
    memory_note: str | None = None
    parent_job_id: str | None = None
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "status": self.status,
            "steps": [s.to_dict() for s in self.steps],
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "output_files": self.output_files,
            "memory_note": self.memory_note,
            "parent_job_id": self.parent_job_id,
            "error": self.error,
        }


class JobOrchestrator:
    """Registro central de Jobs con notificación por EventBus y linaje
    automático en Obsidian al finalizar (éxito o error)."""

    def __init__(self, event_bus: EventBus, vault: Any = None, logger: Any = None, *, max_jobs: int = 200) -> None:
        self.event_bus = event_bus
        self.vault = vault
        self.logger = logger
        self._jobs: dict[str, Job] = {}
        self._tasks: dict[str, asyncio.Task] = {}
        self._max_jobs = max_jobs

    def create(self, name: str, *, parent_job_id: str | None = None) -> Job:
        job = Job(name=name, parent_job_id=parent_job_id)
        self._jobs[job.id] = job
        if len(self._jobs) > self._max_jobs:
            for old_id in list(self._jobs)[: len(self._jobs) - self._max_jobs]:
                if old_id not in self._tasks or self._tasks[old_id].done():
                    self._jobs.pop(old_id, None)
        return job

    def add_step(self, job: Job, name: str) -> JobStep:
        step = JobStep(name=name)
        job.steps.append(step)
        return step

    async def start_step(self, job: Job, step: JobStep) -> None:
        step.status = "running"
        step.started_at = datetime.now().isoformat(timespec="seconds")
        await self.event_bus.publish(
            "job_step", {"id": job.id, "step": step.name, "status": "running"}
        )

    async def finish_step(self, job: Job, step: JobStep, status: JobStatus, detail: str = "") -> None:
        step.status = status
        step.detail = detail
        step.finished_at = datetime.now().isoformat(timespec="seconds")
        await self.event_bus.publish(
            "job_step", {"id": job.id, "step": step.name, "status": status, "detail": detail}
        )

    async def run(
        self,
        job: Job,
        coro_fn: Callable[[Job], Awaitable[Any]],
        *,
        sources: list[str] | None = None,
        params: dict[str, Any] | None = None,
    ) -> Job:
        """Ejecuta ``coro_fn(job)`` como task supervisada: publica job_started/
        job_done en el EventBus y registra linaje automático en el vault
        (Regla Memory-First) al terminar, sin que el llamador tenga que
        acordarse de hacerlo."""
        task = asyncio.get_running_loop().create_task(
            self._run(job, coro_fn, sources or [], params or {})
        )
        self._tasks[job.id] = task
        await task
        return job

    async def _run(
        self,
        job: Job,
        coro_fn: Callable[[Job], Awaitable[Any]],
        sources: list[str],
        params: dict[str, Any],
    ) -> None:
        job.status = "running"
        started = asyncio.get_running_loop().time()
        await self.event_bus.publish("job_started", {"id": job.id, "name": job.name})
        try:
            result = await coro_fn(job)
            job.status = "success"
            if isinstance(result, dict) and result.get("output_files"):
                job.output_files = [str(p) for p in result["output_files"]]
        except asyncio.CancelledError:
            job.status = "cancelled"
            raise
        except Exception as exc:  # noqa: BLE001
            job.status = "error"
            job.error = f"{type(exc).__name__}: {exc}"
            if self.logger is not None:
                self.logger.error(f"[job_orchestrator] '{job.name}' ({job.id}) falló: {exc}")
        finally:
            job.finished_at = datetime.now().isoformat(timespec="seconds")
            duration = asyncio.get_running_loop().time() - started
            await self.event_bus.publish(
                "job_done", {"id": job.id, "status": job.status, "error": job.error}
            )
            self._log_lineage(job, sources, params, duration)

    def _log_lineage(
        self, job: Job, sources: list[str], params: dict[str, Any], duration: float
    ) -> None:
        if self.vault is None:
            return
        with contextlib.suppress(Exception):
            note_path = self.vault.log_execution(
                task=job.name,
                status=job.status,
                summary=(
                    f"Job {job.id}: {len(job.steps)} paso(s), "
                    f"{sum(1 for s in job.steps if s.status == 'error')} error(es)."
                    + (f" {job.error}" if job.error else "")
                ),
                sources=sources,
                params=params,
                duration_seconds=duration,
                tags=["job_orchestrator", job.status],
            )
            job.memory_note = note_path

    async def cancel(self, job_id: str) -> bool:
        task = self._tasks.get(job_id)
        if task is None or task.done():
            return False
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
        return True

    def get(self, job_id: str) -> Job | None:
        return self._jobs.get(job_id)

    def list_jobs(self) -> list[Job]:
        return list(reversed(self._jobs.values()))
