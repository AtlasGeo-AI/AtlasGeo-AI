# ==============================================================================
# SCRIPT_ID: recipe_runner
# DESCRIPTION: Ejecuta una receta de AtlasGeo (`.atlas.json`) como job en segundo plano DENTRO del gateway: cada
#   paso llama a su tool por el router (mismas compuertas de workspace y de escritura que el LLM), pasa los
#   resultados a los pasos siguientes y espera los procesos largos (jobs de Metashape, tareas de ODM) hasta que
#   terminan. Sin LLM: cero tokens por paso. Deja `progress.json` y `results.json` en
#   `<workspace>/.atlasgeo/workflow_jobs/<job_id>/` (el vigilante lo lee igual que un job de Metashape), se
#   cancela con un archivo `cancel` (CLI) o desde el gateway, y retoma desde un paso (from_step) con los
#   resultados de la corrida anterior.
# INPUTS: {"recipe": "dict receta", "values": "dict entradas", "call": "async (tool, args) -> (payload, error)"}
# OUTPUTS: {"progress.json": "estado del job", "results.json": "resultado de cada paso"}
# DEPENDENCIES: [asyncio, tools.recipes, tools.config_store]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import asyncio
import contextvars
import json
import os
import time
import uuid
from pathlib import Path
from typing import Any, Awaitable, Callable

from atlasgeo_ai.paths import workflows_dir
from atlasgeo_ai.tools import recipes
from atlasgeo_ai.tools.config_store import atomic_write_text, file_lock, read_json_or_quarantine

Call = Callable[[str, dict[str, Any]], Awaitable[tuple[dict[str, Any] | None, str | None]]]
RouteOf = Callable[[str], "str | None"]

HEARTBEAT_S = 20.0          # el vigilante declara atascado un job que no se actualiza en 30 min
WAIT_POLL_S = 15.0
TERMINAL = ("done", "error", "cancelled")

# Procesos largos: la tool responde con un id y el avance se consulta con otra tool.
WAITERS = (
    {"id_key": "job_id", "status_tool": "get_job_status", "cancel_tool": "cancel_job", "state": "state",
     "done": {"done"}, "failed": {"error", "cancelled", "stalled"}},
    {"id_key": "task_id", "status_tool": "get_task_status", "cancel_tool": "cancel_task", "state": "status.code",
     "done": {40}, "failed": {30, 50}},
)
# Tools cuya sobrescritura se confirma con un flag: lo ponen solo si el usuario lo autorizo al ejecutar.
OVERWRITE_FLAGS = {"run_processing": ("parameter", "CONFIRM_DESTRUCTIVE"),
                   "export_layers_to_gpkg": (None, "confirm_destructive"),
                   "spatial_db_write": (None, "confirm_destructive")}

# Receta en curso en esta tarea: una receta no lanza otra receta.
RUNNING: contextvars.ContextVar[str | None] = contextvars.ContextVar("atlasgeo_recipe_running", default=None)
_TASKS: dict[str, asyncio.Task] = {}


def index_path() -> Path:
    return workflows_dir() / "jobs.json"


def load_index() -> dict[str, dict[str, Any]]:
    path = index_path()
    if not path.exists():
        return {}
    data = read_json_or_quarantine(path)
    return data if isinstance(data, dict) else {}


def _register(job_id: str, entry: dict[str, Any]) -> None:
    with file_lock(index_path()):
        idx = load_index()
        idx[job_id] = entry
        atomic_write_text(index_path(), json.dumps(idx, ensure_ascii=False, indent=2))


def job_dir(job_id: str) -> Path | None:
    entry = load_index().get(job_id)
    return Path(entry["dir"]) if entry else None


def _write(path: Path, data: Any) -> None:
    atomic_write_text(path, json.dumps(data, ensure_ascii=False, indent=2, default=str))


def _read(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def status(job_id: str) -> dict[str, Any]:
    jd = job_dir(job_id)
    if jd is None:
        return {"error": f"job '{job_id}' desconocido"}
    data = _read(jd / "progress.json")
    if not data:
        return {"job_id": job_id, "state": "unknown", "error": "sin progress.json", "job_dir": str(jd)}
    return {**data, "job_id": job_id, "job_dir": str(jd)}


def listing(limit: int = 20) -> list[dict[str, Any]]:
    items = sorted(load_index().items(), key=lambda kv: kv[1].get("started_at", ""), reverse=True)[:limit]
    out = []
    for job_id, entry in items:
        data = _read(Path(entry["dir"]) / "progress.json")
        out.append({"job_id": job_id, "workflow": entry.get("workflow"), "workspace": entry.get("workspace"),
                    "state": data.get("state", "unknown"), "stage": data.get("stage"),
                    "started_at": entry.get("started_at")})
    return out


def request_cancel(job_id: str) -> dict[str, Any]:
    """Pide cancelar: el job se detiene antes del siguiente paso y cancela el proceso largo que este esperando."""
    jd = job_dir(job_id)
    if jd is None:
        return {"error": f"job '{job_id}' desconocido"}
    state = _read(jd / "progress.json").get("state")
    if state in TERMINAL:
        return {"job_id": job_id, "state": state, "nota": "El job ya habia terminado."}
    (jd / "cancel").write_text(time.strftime("%Y-%m-%dT%H:%M:%S"), encoding="utf-8")
    return {"job_id": job_id, "state": "cancelando",
            "nota": "Se detiene en el siguiente control (como mucho unos segundos)."}


def previous_results(job_id: str | None) -> dict[str, Any]:
    """Resultados por paso de una corrida anterior (para retomar sin repetir los pasos que salieron bien)."""
    jd = job_dir(job_id) if job_id else None
    return _read(jd / "results.json") if jd else {}


def _get(data: Any, dotted: str) -> Any:
    for part in dotted.split("."):
        if not isinstance(data, dict):
            return None
        data = data.get(part)
    return data


def _waiter(tool: str, payload: dict[str, Any], route_of: RouteOf) -> dict[str, Any] | None:
    for w in WAITERS:
        if not payload.get(w["id_key"]) or route_of(w["status_tool"]) is None:
            continue
        nested = tool == "workflow_run" and w["id_key"] == "job_id"   # workflow_run devuelve el job de Metashape
        if nested or route_of(tool) == route_of(w["status_tool"]):
            return w
    return None


def _with_overwrite(tool: str, args: dict[str, Any]) -> dict[str, Any]:
    flag = OVERWRITE_FLAGS.get(tool)
    if flag is None:
        return args
    nest, key = flag
    if nest is None:
        return {**args, key: True}
    return {**args, nest: {**(args.get(nest) or {}), key: True}}


class _Job:
    def __init__(self, job_id: str, folder: Path, nombre: str, recipe: dict[str, Any]) -> None:
        self.id, self.dir, self.nombre = job_id, folder, nombre
        steps = recipe["steps"]
        self.progress: dict[str, Any] = {
            "job_id": job_id, "workflow": nombre, "software": "atlas", "state": "running", "stage": "En cola",
            "percent": 0.0, "message": "", "error": None, "paso_fallido": None, "products": {},
            "started_at": time.strftime("%Y-%m-%dT%H:%M:%S"), "updated_at": time.time(),
            "steps": [{"n": n, "id": s["id"], "tool": s["tool"], "status": "pending"} for n, s in enumerate(steps, 1)],
        }
        self.results: dict[str, Any] = {}

    def save(self, **changes: Any) -> None:
        self.progress.update(changes, updated_at=time.time())
        _write(self.dir / "progress.json", self.progress)

    def step(self, n: int, **changes: Any) -> None:
        self.progress["steps"][n - 1].update(changes)
        self.save()

    def keep_result(self, sid: str, value: Any) -> None:
        self.results[sid] = value
        _write(self.dir / "results.json", self.results)

    def cancel_requested(self) -> bool:
        return (self.dir / "cancel").exists()


class _Cancelled(Exception):
    pass


class _StepFailed(Exception):
    def __init__(self, n: int, sid: str, error: str) -> None:
        super().__init__(error)
        self.n, self.sid, self.error = n, sid, error


async def _await_call(job: _Job, coro: Awaitable[Any], deadline: float | None) -> Any:
    """Espera una llamada larga dando senales de vida, atendiendo la cancelacion y el tope de tiempo del paso."""
    task = asyncio.ensure_future(coro)
    while True:
        done, _ = await asyncio.wait({task}, timeout=HEARTBEAT_S)
        if done:
            return task.result()
        if job.cancel_requested() or (deadline and time.time() > deadline):
            task.cancel()
            raise _Cancelled("cancelado por el usuario" if job.cancel_requested() else "tope de tiempo del paso")
        job.save()


async def _wait_job(job: _Job, call: Call, waiter: dict[str, Any], ident: Any, deadline: float | None,
                    n: int) -> tuple[dict[str, Any] | None, str | None]:
    args = {waiter["id_key"]: ident}
    while True:
        if job.cancel_requested() or (deadline and time.time() > deadline):
            await call(waiter["cancel_tool"], args)
            reason = "cancelado por el usuario" if job.cancel_requested() else "tope de tiempo del paso"
            raise _Cancelled(reason)
        payload, failure = await call(waiter["status_tool"], args)
        if failure:
            return None, f"no se pudo consultar el avance: {failure}"
        state = _get(payload or {}, waiter["state"])
        if state in waiter["done"]:
            return payload, None
        if state in waiter["failed"]:
            err = (payload or {}).get("error") or (payload or {}).get("message") or f"estado {state}"
            return payload, str(err)[:400]
        job.step(n, detail=str((payload or {}).get("stage") or state or ""))
        await asyncio.sleep(WAIT_POLL_S)


async def _run(job: _Job, recipe: dict[str, Any], values: dict[str, Any], workspace: dict[str, str],
               from_step: int, prior: dict[str, Any], call: Call, route_of: RouteOf, overwrite: bool,
               on_done: Callable[[dict[str, Any]], Any] | None) -> None:
    RUNNING.set(job.nombre)
    steps = recipe["steps"]
    context = {"inputs": values, "workspace": workspace, "steps": job.results}
    current = 0
    try:
        for n, step in enumerate(steps, 1):
            current = n
            sid = step["id"]
            if n < from_step:
                if sid in prior:
                    job.keep_result(sid, prior[sid])
                job.step(n, status="reused" if sid in prior else "skipped")
                continue
            if job.cancel_requested():
                raise _Cancelled("cancelado por el usuario")
            label = f"{n}/{len(steps)} {sid} ({step['tool']})"
            job.save(stage=label, percent=round(100.0 * (n - 1) / len(steps), 1))
            job.step(n, status="running", started_at=time.strftime("%Y-%m-%dT%H:%M:%S"))
            try:
                args = recipes.resolve(step.get("arguments") or {}, context)
            except recipes.ResolveError as exc:
                raise _StepFailed(n, sid, str(exc)) from exc
            if overwrite:
                args = _with_overwrite(step["tool"], args)
            timeout = step.get("timeout_min")
            deadline = time.time() + float(timeout) * 60 if timeout else None
            payload, failure = await _await_call(job, call(step["tool"], args), deadline)
            if failure:
                raise _StepFailed(n, sid, failure)
            result = dict(payload or {})
            waiter = _waiter(step["tool"], result, route_of) if step.get("wait", True) else None
            if waiter:
                final, failure = await _wait_job(job, call, waiter, result[waiter["id_key"]], deadline, n)
                result["job"] = final or {}
                if failure:
                    job.keep_result(sid, result)
                    raise _StepFailed(n, sid, failure)
            job.keep_result(sid, result)
            job.step(n, status="done", finished_at=time.strftime("%Y-%m-%dT%H:%M:%S"))
        products, avisos = {}, []
        for name, value in (recipe.get("outputs") or {}).items():
            try:
                products[name] = recipes.resolve(value, context)
            except recipes.ResolveError as exc:
                avisos.append(f"outputs.{name}: {exc}")
        job.save(state="done", stage="Terminado", percent=100.0, products=products, message=" ".join(avisos))
    except _StepFailed as exc:
        job.step(exc.n, status="error", error=exc.error)
        job.save(state="error", paso_fallido=exc.n, error=f"paso {exc.n} ({exc.sid}): {exc.error}")
    except _Cancelled as exc:
        if current:
            job.step(current, status="cancelled")
        job.save(state="cancelled", error=str(exc), paso_fallido=current or None)
    except asyncio.CancelledError:
        job.save(state="error", paso_fallido=current or None, error="el gateway se detuvo durante el job")
        raise
    except Exception as exc:  # noqa: BLE001 - un fallo inesperado deja el job cerrado, nunca "running" para siempre
        job.save(state="error", paso_fallido=current or None, error=f"{type(exc).__name__}: {exc}"[:400])
    finally:
        _TASKS.pop(job.id, None)
        if on_done is not None:
            try:
                on_done(dict(job.progress))
            except Exception:  # noqa: BLE001 - registrar la corrida es una ayuda
                pass


def start(nombre: str, recipe: dict[str, Any], values: dict[str, Any], workspace: dict[str, str], *, call: Call,
          route_of: RouteOf, from_step: int = 1, prior: dict[str, Any] | None = None, overwrite: bool = False,
          on_done: Callable[[dict[str, Any]], Any] | None = None) -> dict[str, Any]:
    """Lanza la receta en segundo plano (requiere un event loop en marcha) y devuelve el job."""
    job_id = uuid.uuid4().hex[:8]
    folder = Path(workspace["path"]) / ".atlasgeo" / "workflow_jobs" / job_id
    folder.mkdir(parents=True, exist_ok=True)
    job = _Job(job_id, folder, nombre, recipe)
    job.save()
    (folder / "pid").write_text(str(os.getpid()), encoding="utf-8")
    _register(job_id, {"dir": str(folder), "workflow": nombre, "workspace": workspace["name"],
                       "started_at": job.progress["started_at"]})
    task = asyncio.get_running_loop().create_task(
        _run(job, recipe, values, workspace, from_step, prior or {}, call, route_of, overwrite, on_done))
    _TASKS[job_id] = task
    return {"job_id": job_id, "job_dir": str(folder), "steps": len(recipe["steps"]), "from_step": from_step}
