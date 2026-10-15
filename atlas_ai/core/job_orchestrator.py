# ==============================================================================
# SCRIPT_ID: core_job_orchestrator
# DESCRIPTION: Ciclo de vida de trabajos orquestados por el gateway (Fase 2.1
#   del plan de desarrollo): scripts, consultas o pipelines multi-paso
#   lanzados por herramientas MCP que quieren progreso/estado visible en la
#   WebUI en tiempo real (vía EventBus) y linaje automático en Obsidian al
#   terminar (Regla Memory-First). Distinto de `atlas_ai.tools.console.Job`,
#   que es el motor de trabajos deterministas de la WebUI (skills,
#   dependencias, etc.) — ese ya funciona y no se toca aquí.
# INPUTS: {"name": "str", "parent_job_id": "str | None"}
# OUTPUTS: {"Job": "id, status, steps, output_files"}
# DEPENDENCIES: [asyncio]
# ==============================================================================

from __future__ import annotations

import asyncio
import contextlib
import inspect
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
    report_path: str | None = None
    params: dict[str, Any] = field(default_factory=dict)
    sources: list[str] = field(default_factory=list)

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
            "report_path": self.report_path,
            "params": self.params,
            "sources": self.sources,
            "duration_s": self._duration(),
        }

    def _duration(self) -> float | None:
        if not self.finished_at:
            return None
        try:
            return round(
                (datetime.fromisoformat(self.finished_at) - datetime.fromisoformat(self.started_at)).total_seconds(), 2
            )
        except ValueError:
            return None


def _first_text(result: dict[str, Any]) -> str:
    for block in result.get("content", []) or []:
        if isinstance(block, dict) and block.get("type") == "text":
            return str(block.get("text", ""))[:300]
    return "error"


class JobOrchestrator:
    """Registro central de Jobs con notificación por EventBus y linaje
    automático en Obsidian al finalizar (éxito o error)."""

    def __init__(
        self,
        event_bus: EventBus,
        vault: Any = None,
        logger: Any = None,
        *,
        max_jobs: int = 200,
        report_hook: Callable[[Job], Awaitable[str | None]] | None = None,
    ) -> None:
        self.event_bus = event_bus
        # Corrutina opcional (job) -> ruta del reporte: se invoca al terminar los
        # jobs creados con report=True para generar el reporte SIN el LLM (F3).
        self.report_hook = report_hook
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

    @contextlib.asynccontextmanager
    async def step(self, job: Job, name: str):
        """``async with orch.step(job, "Sandbox"):`` — marca el paso en ejecución y
        lo cierra como success/error (re-lanza la excepción)."""
        st = self.add_step(job, name)
        await self.start_step(job, st)
        try:
            yield st
        except BaseException as exc:
            await self.finish_step(job, st, "error", f"{type(exc).__name__}: {exc}"[:300])
            raise
        else:
            if st.status == "running":
                await self.finish_step(job, st, "success", st.detail)

    async def track(
        self,
        name: str,
        fn: Callable[[Job], Awaitable[Any]],
        *,
        lineage: bool = False,
        sources: list[str] | None = None,
        params: dict[str, Any] | None = None,
        report: bool = False,
    ) -> Any:
        """Ejecuta ``fn(job)`` como Job visible (F1) y devuelve SU resultado.

        A diferencia de ``run`` (que devuelve el Job), esto es para envolver una
        tool MCP local sin cambiar lo que responde: si ``fn`` falla, la excepción
        se re-lanza tras registrar el job como error."""
        job = self.create(name)
        box: dict[str, Any] = {}

        async def _wrapped(j: Job) -> Any:
            box["result"] = await fn(j)
            return box["result"]

        await self.run(job, _wrapped, sources=sources, params=params, lineage=lineage, report=report)
        if "result" not in box:
            raise RuntimeError(job.error or f"job '{name}' no produjo resultado")
        result = box["result"]
        if isinstance(result, dict) and job.report_path:
            result = {**result, "report_path": job.report_path}
            if isinstance(result.get("content"), list):
                result["content"] = [
                    *result["content"],
                    {"type": "text", "text": f"[atlas] reporte automático generado: {job.report_path}"},
                ]
        return result

    async def run(
        self,
        job: Job,
        coro_fn: Callable[[Job], Awaitable[Any]],
        *,
        sources: list[str] | None = None,
        params: dict[str, Any] | None = None,
        lineage: bool = True,
        report: bool = False,
    ) -> Job:
        """Ejecuta ``coro_fn(job)`` como task supervisada: publica job_started/
        job_done en el EventBus y registra linaje automático en el vault
        (Regla Memory-First) al terminar, sin que el llamador tenga que
        acordarse de hacerlo."""
        task = asyncio.get_running_loop().create_task(
            self._run(job, coro_fn, sources or [], params or {}, lineage, report)
        )
        self._tasks[job.id] = task
        # Sin esto _tasks crecia sin limite (una entrada por job para siempre).
        task.add_done_callback(
            lambda t, jid=job.id: self._tasks.pop(jid, None) if self._tasks.get(jid) is t else None
        )
        await task
        return job

    async def _run(
        self,
        job: Job,
        coro_fn: Callable[[Job], Awaitable[Any]],
        sources: list[str],
        params: dict[str, Any],
        lineage: bool = True,
        report: bool = False,
    ) -> None:
        job.status = "running"
        job.params, job.sources = params, sources
        started = asyncio.get_running_loop().time()
        # Un EventBus roto (disco lleno, suscriptor que falla) no debe dejar el job
        # en "running" para siempre ni impedir que se ejecute.
        await self._safe_publish(
            "job_started",
            {"id": job.id, "name": job.name, "params": params, "sources": sources},
        )
        try:
            result = await coro_fn(job)
            job.status = "success"
            if isinstance(result, dict) and result.get("output_files"):
                job.output_files = [str(p) for p in result["output_files"]]
            if isinstance(result, dict) and result.get("isError"):
                job.status = "error"
                job.error = _first_text(result)
            elif any(st.status == "error" for st in job.steps):
                job.status = "error"
                job.error = next((st.detail for st in job.steps if st.status == "error"), None)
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
            if lineage:
                # El cerebro escribe a disco (sincrono): fuera del event loop.
                await asyncio.to_thread(self._log_lineage, job, sources, params, duration)
            if report and self.report_hook is not None and job.output_files:
                with contextlib.suppress(Exception):
                    if inspect.iscoroutinefunction(self.report_hook):
                        job.report_path = await self.report_hook(job)
                    else:  # hook sincrono (puede ser pesado): a un hilo
                        res = await asyncio.to_thread(self.report_hook, job)
                        job.report_path = await res if inspect.isawaitable(res) else res
                    if job.report_path and job.memory_note and hasattr(self.vault, "record_report"):
                        await asyncio.to_thread(
                            self.vault.record_report,
                            f"Reporte: {job.name}", job.report_path, job_node=job.memory_note,
                        )
            await self._safe_publish(
                "job_done",
                {
                    "id": job.id, "status": job.status, "error": job.error,
                    "output_files": job.output_files, "memory_note": job.memory_note,
                    "report_path": job.report_path, "duration_s": round(duration, 2),
                },
            )

    async def _safe_publish(self, name: str, payload: dict[str, Any]) -> None:
        """Publica en el EventBus sin propagar fallos (la CancelledError sí pasa)."""
        try:
            await self.event_bus.publish(name, payload)
        except Exception as exc:  # noqa: BLE001
            if self.logger is not None:
                with contextlib.suppress(Exception):
                    self.logger.error(f"[job_orchestrator] no se pudo publicar '{name}': {exc}")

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
                    + (
                        " Productos: " + ", ".join(job.output_files) + "."
                        if job.output_files
                        else ""
                    )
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
