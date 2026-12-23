"""Ejecuta una receta de AtlasGeo (`.atlas.json`) como job en segundo plano DENTRO del gateway: cada paso llama a
su tool por el router (mismas compuertas de workspace y de escritura que el LLM), pasa los resultados a los
pasos siguientes y espera los procesos largos (jobs de Metashape, exportaciones de Earth Engine) hasta que terminan. Sin LLM:
cero tokens por paso. Deja `progress.json` y `results.json` en `<workspace>/.atlasgeo/workflow_jobs/<job_id>/`
(el vigilante lo lee igual que un job de Metashape), se cancela con un archivo `cancel` (CLI) o desde el
gateway, y retoma desde un paso (from_step) con los resultados de la corrida anterior. Antes de empezar extrae
al workspace las entradas que son un subconjunto de una base; en cada paso aplica su CRS
(tools/recipe_data.py). Los bloques Notify dejan avisos en progress.json (`notifications`, la WebUI los
muestra y los manda a Windows) y Stop (o una condicion que no se cumple sin rama "no") termina el job como
`stopped`. La caja Timer espera (tools/timer_step.py) y Script ejecuta Python (tools/script_step.py) sin salir
del job. Cada paso arranca cuando terminan los pasos de los que depende (lineas del editor o `${steps...}`):
las ramas corren en paralelo y los pasos de un mismo servidor MCP van en fila, una llamada a la vez."""

from __future__ import annotations

import asyncio
import contextlib
import contextvars
import logging
import os
import shutil
import time
import uuid
from pathlib import Path
from typing import Any, Awaitable, Callable

from atlasgeo_ai.core.config_store import file_lock, read_json_dict, read_json_or_quarantine, write_json
from atlasgeo_ai.paths import workflow_jobs_index_path, workspace_meta_dir
from atlasgeo_ai.tools import recipe_data, recipes, script_step, timer_step

log = logging.getLogger(__name__)

Call = Callable[[str, dict[str, Any]], Awaitable[tuple[dict[str, Any] | None, str | None]]]
RouteOf = Callable[[str], "str | None"]

HEARTBEAT_S = 20.0          # el vigilante declara atascado un job que no se actualiza en 30 min
WAIT_POLL_S = 15.0
TERMINAL = ("done", "error", "cancelled", "stopped")

# Procesos largos: la tool responde con un id y el avance se consulta con otra tool.
WAITERS = (
    {"id_key": "job_id", "status_tool": "get_job_status", "cancel_tool": "cancel_job", "state": "state",
     "done": {"done"}, "failed": {"error", "cancelled", "stalled"}},
)
# Tools cuya sobrescritura se confirma con un flag: lo ponen solo si el usuario lo autorizo al ejecutar.
# Como recibe cada tool el permiso de reemplazar su salida cuando el usuario lanza la receta con confirm_overwrite.
OVERWRITE_FLAGS = {"run_processing": ("parameter", "CONFIRM_DESTRUCTIVE"),
                   "db_save_layers": (None, "confirm_destructive"),
                   "spatial_db_write": (None, "confirm_destructive"),
                   **{tool: (None, "overwrite") for tool in (
                       "export_layers_to_gpkg", "gee_export", "gee_run_code", "envi_run_model", "run_envi_task", "download_assets",
                       "download_scene", "metashape_create_project", "metashape_export_bands", "metashape_export_index",
                       "metashape_run_stage", "process_photos")}}

# Receta en curso en esta tarea: una receta no lanza otra receta.
RUNNING: contextvars.ContextVar[str | None] = contextvars.ContextVar("atlasgeo_recipe_running", default=None)
# La lanzo el USUARIO (boton Ejecutar de la WebUI): eso ya es su aprobacion, asi que no aplica la compuerta de
# confirmacion tras un fallo (que es para el LLM). No es un argumento de tool: el LLM no puede activarlo.
USER_LAUNCH: contextvars.ContextVar[bool] = contextvars.ContextVar("atlasgeo_recipe_user_launch", default=False)
_TASKS: dict[str, asyncio.Task] = {}
FINISHED_JOB_MAX_AGE_S = 24 * 3600   # carpeta de un job terminado (progreso, resultados, salida de las cajas Script)


def index_path() -> Path:
    return workflow_jobs_index_path()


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
        write_json(index_path(), idx)


def prune_finished(max_age_s: float = FINISHED_JOB_MAX_AGE_S) -> int:
    """Borra los jobs terminados hace mas de `max_age_s` (su carpeta y su entrada del indice) y las entradas cuya
    carpeta ya no existe. Conserva siempre la ultima corrida de cada workflow: `from_step` retoma desde sus resultados.
    Devuelve cuantos quito."""
    cutoff = time.time() - max_age_s
    removed = 0
    with file_lock(index_path()):
        idx = load_index()
        newest: dict[tuple[str, str], tuple[str, str]] = {}
        for job_id, entry in idx.items():
            key = (str(entry.get("workspace") or ""), str(entry.get("workflow") or ""))
            started = str(entry.get("started_at") or "")
            if key not in newest or started > newest[key][0]:
                newest[key] = (started, job_id)
        keep = {job_id for _, job_id in newest.values()} | set(_TASKS)
        for job_id, entry in list(idx.items()):
            if job_id in keep:
                continue
            folder = Path(entry.get("dir") or "")
            if not folder.is_dir():
                idx.pop(job_id)
                removed += 1
                continue
            data = read_json_dict(folder / "progress.json")
            if data.get("state") in TERMINAL and 0 < float(data.get("ended_at") or 0) < cutoff:
                shutil.rmtree(folder, ignore_errors=True)
                idx.pop(job_id)
                removed += 1
        if removed:
            write_json(index_path(), idx)
    return removed


def job_dir(job_id: str) -> Path | None:
    entry = load_index().get(job_id)
    return Path(entry["dir"]) if entry else None


def status(job_id: str) -> dict[str, Any]:
    jd = job_dir(job_id)
    if jd is None:
        return {"error": f"job '{job_id}' desconocido"}
    data = read_json_dict(jd / "progress.json")
    if not data:
        return {"job_id": job_id, "state": "unknown", "error": "sin progress.json", "job_dir": str(jd)}
    return {**data, "job_id": job_id, "job_dir": str(jd)}


def listing(limit: int = 20) -> list[dict[str, Any]]:
    items = sorted(load_index().items(), key=lambda kv: kv[1].get("started_at", ""), reverse=True)[:limit]
    out = []
    for job_id, entry in items:
        data = read_json_dict(Path(entry["dir"]) / "progress.json")
        out.append({"job_id": job_id, "workflow": entry.get("workflow"), "workspace": entry.get("workspace"),
                    "state": data.get("state", "unknown"), "stage": data.get("stage"),
                    "started_at": entry.get("started_at")})
    return out


def events_since(since: float, limit: int = 15) -> list[dict[str, Any]]:
    """Avisos de las recetas recientes posteriores a `since` (epoch): bloques Notify, recetas detenidas y con
    error. La WebUI los consulta para mostrarlos y mandarlos a Windows."""
    events: list[dict[str, Any]] = []
    items = sorted(load_index().items(), key=lambda kv: kv[1].get("started_at", ""), reverse=True)[:limit]
    for job_id, entry in items:
        data = read_json_dict(Path(entry["dir"]) / "progress.json")
        name = entry.get("workflow") or ""
        for note in data.get("notifications") or []:
            if note.get("kind") == "notify" and float(note.get("at") or 0) > since:
                events.append({"job_id": job_id, "workflow": name, "kind": "notify", "message": note.get("message"),
                               "at": note["at"]})
        ended = float(data.get("ended_at") or 0)
        if ended > since and data.get("state") in ("stopped", "error"):
            events.append({"job_id": job_id, "workflow": name, "kind": data["state"], "at": ended,
                           "message": data.get("message") if data["state"] == "stopped" else data.get("error")})
    return sorted(events, key=lambda e: e["at"])


def request_cancel(job_id: str) -> dict[str, Any]:
    """Pide cancelar: el job se detiene antes del siguiente paso y cancela el proceso largo que este esperando."""
    jd = job_dir(job_id)
    if jd is None:
        return {"error": f"job '{job_id}' desconocido"}
    state = read_json_dict(jd / "progress.json").get("state")
    if state in TERMINAL:
        return {"job_id": job_id, "state": state, "nota": "El job ya habia terminado."}
    (jd / "cancel").write_text(time.strftime("%Y-%m-%dT%H:%M:%S"), encoding="utf-8")
    return {"job_id": job_id, "state": "cancelando",
            "nota": "Se detiene en el siguiente control (como mucho unos segundos)."}


def previous_results(job_id: str | None) -> dict[str, Any]:
    """Resultados por paso de una corrida anterior (para retomar sin repetir los pasos que salieron bien)."""
    jd = job_dir(job_id) if job_id else None
    return read_json_dict(jd / "results.json") if jd else {}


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
            "percent": 0.0, "message": "", "error": None, "paso_fallido": None, "products": {}, "notifications": [],
            "started_at": time.strftime("%Y-%m-%dT%H:%M:%S"), "updated_at": time.time(),
            "steps": [{"n": n, "id": s["id"], "tool": s.get("tool") or f"control:{s.get('control')}", "status": "pending"}
                      for n, s in enumerate(steps, 1)],
        }
        self.results: dict[str, Any] = {}

    def save(self, **changes: Any) -> None:
        self.progress.update(changes, updated_at=time.time())
        write_json(self.dir / "progress.json", self.progress, default=str)

    def step(self, n: int, **changes: Any) -> None:
        self.progress["steps"][n - 1].update(changes)
        self.save()

    def keep_result(self, sid: str, value: Any) -> None:
        self.results[sid] = value
        write_json(self.dir / "results.json", self.results, default=str)

    def cancel_requested(self) -> bool:
        return (self.dir / "cancel").exists()

    def notify(self, sid: str, message: str, kind: str = "notify") -> None:
        self.progress["notifications"].append({"at": time.time(), "step": sid, "kind": kind, "message": message})
        self.save()


class _Cancelled(Exception):
    pass


class _Stopped(Exception):
    """Un bloque Stop o una condicion sin rama 'no' termino la receta (no es un error)."""

    def __init__(self, n: int, sid: str, reason: str) -> None:
        super().__init__(reason)
        self.n, self.sid, self.reason = n, sid, reason


# Tools que procesan una lista de elementos y responden {<hechos>: [...], "errors": [...]} sin marcar error:
# si nada salio bien el paso falla; si salio una parte, queda hecho con el aviso.
DONE_ITEM_KEYS = ("loaded", "added", "layers", "resolved")
MAX_ERRORS_SHOWN = 2
ERROR_CHARS = 400             # largo maximo del error de un paso (progress.json y avisos)
ERROR_ITEM_CHARS = 200        # largo de cada error cuando se resumen varios


def _errors_of(result: dict[str, Any]) -> list[Any]:
    errors = result.get("errors")
    return errors if isinstance(errors, list) else []


def _first_errors(errors: list[Any]) -> str:
    return " | ".join(str(e.get("error") if isinstance(e, dict) else e)[:ERROR_ITEM_CHARS] for e in errors[:MAX_ERRORS_SHOWN])


def item_errors(result: dict[str, Any]) -> str | None:
    """Mensaje de error si la tool no hizo ningun elemento y reporto errores; None si hizo al menos uno."""
    errors = _errors_of(result)
    if not errors or not any(k in result for k in DONE_ITEM_KEYS):
        return None
    if any(result.get(k) for k in DONE_ITEM_KEYS):
        return None
    return f"ningun elemento salio bien ({len(errors)} con error): " + _first_errors(errors)


class _StepFailed(Exception):
    def __init__(self, n: int, sid: str, error: str) -> None:
        super().__init__(error)
        self.n, self.sid, self.error = n, sid, error


def _branch_region(recipe: dict[str, Any], control: str, chosen: bool) -> set[str]:
    """Return nodes reachable only from the branch that was not selected."""
    graph, roots = recipes.layout_graph(recipe)
    ports = roots.get(control, {})
    keep = "output_1" if chosen else "output_2"
    drop = "output_2" if chosen else "output_1"
    selected = recipes.reachable(graph, ports.get(keep, set()))
    rejected = recipes.reachable(graph, ports.get(drop, set()))
    return rejected - selected


def _expand_for_steps(recipe: dict[str, Any]
                      ) -> tuple[list[tuple[int, dict[str, Any], int, dict[str, Any] | None, bool]],
                                 dict[str, list[dict[str, Any]]]]:
    """Separa los cuerpos de FOR para expandirlos cuando el bucle ya tenga sus entradas ejecutadas."""
    original = recipe.get("steps", [])
    graph, roots = recipes.layout_graph(recipe)
    bodies: dict[str, list[dict[str, Any]]] = {}
    consumed: set[str] = set()
    for step in original:
        if step.get("control") != "for":
            continue
        step_id = step["id"]
        ports = roots.get(step_id, {})
        body = recipes.reachable(graph, ports.get("output_1", set()))
        exits = recipes.reachable(graph, ports.get("output_2", set()))
        body -= exits
        if not body:
            raise recipes.RecipeError(f"FOR {step_id} requiere conectar cuerpo y salida.")
        bodies[step_id] = [item for item in original if item.get("id") in body]
        consumed.update(body)
    expanded = [(index, step, 0, None, False) for index, step in enumerate(original, 1)
                if step.get("id") not in consumed]
    return expanded, bodies


def _aggregate_loop_values(values: list[Any]) -> dict[str, Any]:
    """Conserva resultados por elemento y resume banderas booleanas de validación."""
    records = [value for value in values if isinstance(value, dict)]
    aggregate: dict[str, Any] = {"count": len(values), "items": values}
    keys = {key for record in records for key in record}
    for key in keys:
        aggregate[key] = [record.get(key) if isinstance(record, dict) else None for record in values]
    for flag in ("ok", "valid", "is_valid"):
        flags = [record[flag] for record in records if isinstance(record.get(flag), bool)]
        if flags:
            valid_count = sum(flags)
            aggregate.update(ok=all(flags), all_valid=all(flags), any_valid=any(flags),
                             valid_count=valid_count, invalid_count=len(flags) - valid_count,
                             validities=flags)
            break
    if "path" in aggregate and isinstance(aggregate["path"], list):
        aggregate["paths"] = [path for path in aggregate["path"] if isinstance(path, str) and path]
        aggregate["path"] = aggregate["paths"][-1] if aggregate["paths"] else None
    return aggregate


_GATE_FLAGS = ("ok", "valid", "is_valid")
_GATE_PATHS = ("path", "output_path", "output.OUTPUT")


def _gate_payload(recipe: dict[str, Any], sid: str, results: dict[str, Any]) -> dict[str, Any]:
    """Lo que una decision pasa a las cajas siguientes: el resultado de cada caja que entra en ella.
    `passed` = las que pasaron (su `ok` es verdadero, o no se validaron, como una RGB), `failed` = las que no, y
    `paths.<caja>` = la ruta de cada una. Asi lo que sigue a la decision usa lo que paso por ella."""
    passed, failed, paths = [], [], {}
    for src in _sources_of(recipe, sid):
        res = results.get(src)
        if not isinstance(res, dict):
            continue
        path = next((v for v in (_get(res, k) for k in _GATE_PATHS) if isinstance(v, str) and v), None)
        flag = next((res[f] for f in _GATE_FLAGS if isinstance(res.get(f), bool)), None)
        if path is None:
            continue
        paths[src] = path
        (failed if flag is False else passed).append({"name": src, "path": path})
    return {"passed": passed, "failed": failed, "paths": paths}


def _sources_of(recipe: dict[str, Any], sid: str) -> list[str]:
    """Pasos conectados directamente ANTES de `sid` (lineas del editor)."""
    return [str(e[0]) for e in (recipe.get("layout") or {}).get("links") or []
            if isinstance(e, (list, tuple)) and len(e) >= 2 and str(e[1]) == sid]


def _previous_files(recipe: dict[str, Any], sid: str, results: dict[str, Any]) -> list[str]:
    files: list[str] = []
    for src in _sources_of(recipe, sid):
        files += recipe_data.result_files(results.get(src))
    return files


async def _prepare_inputs(job: _Job, recipe: dict[str, Any], values: dict[str, Any],
                          workspace: dict[str, Any]) -> None:
    """Entradas de tipo capa que son un subconjunto de una base -> GeoPackage del workspace."""
    specs = recipe.get("inputs") or {}
    pending = [(name, value) for name, value in values.items()
               if (specs.get(name) or {}).get("type") == "layer" and isinstance(value, dict)]
    if not pending:
        return
    prepared = {}
    for name, spec in pending:
        job.save(stage=f"Preparando la entrada {name}")
        try:
            res = await recipe_data.materialize(name, spec, workspace)
        except (recipe_data.DataError, KeyError, ValueError, RuntimeError, OSError) as exc:
            raise _StepFailed(0, f"entrada {name}", str(exc)) from exc
        values[name] = res["path"]
        prepared[name] = res
    job.save(inputs_prepared=prepared)


def _decision_expr(kind: str, expr: Any) -> Any:
    """La condicion completa de un bloque de decision (para el mensaje cuando no se cumple)."""
    if kind in recipes.MULTI:
        return {recipes.MULTI[kind]: [recipes.as_expression(e) for e in (expr if isinstance(expr, list) else [expr])]}
    if kind == "not":
        return {"NOT": recipes.as_expression(expr)}
    return expr


def _control_parent(recipe: dict[str, Any], sid: str) -> str | None:
    controls={s.get("id") for s in recipe.get("steps",[]) if s.get("control") in {"if","elif"}}
    for edge in recipe.get("layout",{}).get("links",[]):
        if isinstance(edge,list) and len(edge)>=2 and str(edge[1])==sid and str(edge[0]) in controls \
                and (len(edge)<3 or str(edge[2])=="output_2"):
            return str(edge[0])
    return None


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
            return payload, str(err)[:ERROR_CHARS]
        job.step(n, detail=str((payload or {}).get("stage") or state or ""))
        await asyncio.sleep(WAIT_POLL_S)


# Exportaciones de Earth Engine a Drive, Cloud Storage o asset: el paso las lanza y termina; la receta espera a que
# Google las complete (como un job de Metashape) para que la caja siguiente, p. ej. gee_download_export, las encuentre.
GEE_STATUS_TOOL = "gee_task_status"
GEE_DONE = {"COMPLETED"}
GEE_FAILED = {"FAILED", "CANCELLED", "CANCEL_REQUESTED"}
GEE_REMOTE = {"drive", "gcs", "asset"}


def _gee_tasks(result: dict[str, Any]) -> list[str]:
    """task_id de las exportaciones que lanzo un paso de GEE: la de gee_export, las de la seccion Exportar de
    gee_run_code (un resultado o un diccionario) y las que el script inicio con Export.* o gee.export."""
    ids: list[str] = []

    def add(value: Any) -> None:
        if isinstance(value, str) and value.strip() and value not in ids:
            ids.append(value)

    export = result.get("export")
    if isinstance(export, dict):
        add(export.get("task_id"))
        for item in (export.get("files") or {}).values():
            if isinstance(item, dict):
                add(item.get("task_id"))
    if result.get("destination") in GEE_REMOTE:
        add(result.get("task_id"))
    for task_id in result.get("task_ids") or []:
        add(task_id)
    return ids


async def _wait_gee_tasks(job: _Job, call: Call, task_ids: list[str], deadline: float | None,
                          n: int) -> tuple[dict[str, str], str | None]:
    """Consulta cada exportacion hasta que todas terminen. Devuelve ({task_id: estado}, error o None)."""
    states = {task_id: "" for task_id in task_ids}
    while True:
        if job.cancel_requested() or (deadline and time.time() > deadline):
            raise _Cancelled("cancelado por el usuario (las exportaciones siguen en Google)" if job.cancel_requested()
                             else "tope de tiempo del paso: las exportaciones de Earth Engine no terminaron")
        for task_id in [t for t, state in states.items() if state not in GEE_DONE]:
            payload, failure = await call(GEE_STATUS_TOOL, {"task_id": task_id})
            state = str((payload or {}).get("state") or "")
            states[task_id] = state
            if state in GEE_FAILED or (failure and not state):
                why = (payload or {}).get("error") or failure or ""
                return states, f"la exportacion {task_id} de Earth Engine termino en {state or 'error'}: {why}"[:ERROR_CHARS]
        pending = [t for t, state in states.items() if state not in GEE_DONE]
        if not pending:
            return states, None
        shown = ", ".join(sorted({states[t] or "en cola" for t in pending}))
        job.step(n, detail=f"esperando {len(pending)} exportacion(es) de Earth Engine ({shown})")
        await asyncio.sleep(WAIT_POLL_S)


def _dependents(recipe: dict[str, Any], sid: str) -> set[str]:
    """Pasos que dependen de `sid`: los que van despues por una linea del editor o usan su resultado
    (`${steps.<sid>...}`), directa o indirectamente. Si `sid` falla, solo esos se saltan."""
    graph, _ = recipes.layout_graph(recipe)
    for step in recipe.get("steps") or []:
        for src in _step_refs(step):
            graph.setdefault(src, set()).add(step["id"])
    return recipes.reachable(graph, set(graph.get(sid, set())))


def _reused(recipe: dict[str, Any], from_step: int, prior: dict[str, Any]) -> set[str]:
    """Pasos que se reutilizan al retomar: los anteriores a `from_step` y los posteriores que ya salieron bien en
    la corrida anterior y no dependen del paso desde el que se retoma (otras ramas)."""
    steps = recipe.get("steps") or []
    if from_step <= 1 or from_step > len(steps):
        return set()
    start_index = from_step
    start = steps[from_step - 1]["id"]
    graph, roots = recipes.layout_graph(recipe)
    for step in steps:
        if step.get("control") != "for":
            continue
        sid = step["id"]
        ports = roots.get(sid, {})
        body = recipes.reachable(graph, ports.get("output_1", set()))
        body -= recipes.reachable(graph, ports.get("output_2", set()))
        if start in body:
            start = sid
            start_index = next(index for index, item in enumerate(steps, 1) if item.get("id") == sid)
            break
    rerun = {start} | _dependents(recipe, start)
    return {s["id"] for n, s in enumerate(steps, 1)
            if n < start_index or (s["id"] in prior and s["id"] not in rerun)}


async def _run_control(job: _Job, recipe: dict[str, Any], step: dict[str, Any], n: int,
                       context: dict[str, Any], skipped_by_branch: set[str], workspace: dict[str, Any],
                       call: Call) -> None:
    sid, kind = step["id"], step["control"]
    if kind in {"notify", "stop"}:
        try:
            text = str(recipes.resolve(step.get("message") or "", context))
        except recipes.ResolveError as exc:
            raise _StepFailed(n, sid, str(exc)) from exc
        job.keep_result(sid, {"message": text})
        if kind == "stop":
            raise _Stopped(n, sid, text or "Detenido por la receta.")
        job.notify(sid, text)
    elif kind in recipes.DECISIONS:
        expr = step.get("expression")
        parent = _control_parent(recipe, sid)
        parent_value = (context["steps"].get(parent, {}) or {}).get("result") if parent else None
        job.step(n, status="running")
        try:
            if kind == "elif":
                decision = parent_value is False and recipes.evaluate_when(expr, context)
            else:
                decision = recipes.evaluate_when(_decision_expr(kind, expr), context)
        except (recipes.RecipeError, recipes.ResolveError) as exc:
            raise _StepFailed(n, sid, str(exc)) from exc
        job.keep_result(sid, {"result": decision, **_gate_payload(recipe, sid, context["steps"])})
        if decision is False and not recipes.layout_graph(recipe)[1].get(sid, {}).get("output_2"):
            job.step(n, status="done", detail="no se cumplio")
            raise _Stopped(n, sid, f"La condicion '{sid}' no se cumplio: "
                                   f"{recipes.condition_text(_decision_expr(kind, expr))}")
        skipped_by_branch.update(_branch_region(recipe, sid, decision))
    elif kind == "else":
        parent = _control_parent(recipe, sid)
        parent_value = (context["steps"].get(parent, {}) or {}).get("result") if parent else None
        decision = parent_value is False
        skipped_by_branch.update(_branch_region(recipe, sid, decision))
        job.keep_result(sid, {"result": decision})
    elif kind == "for":
        try:
            loop_values = (recipes.resolve(step["items"], context) if step.get("items") is not None
                           else list(range(1, int(step.get("count", 1)) + 1)))
        except (recipes.RecipeError, recipes.ResolveError) as exc:
            raise _StepFailed(n, sid, str(exc)) from exc
        if not isinstance(loop_values, list) or not loop_values:
            raise _StepFailed(n, sid, "FOR no produjo elementos para iterar.")
        if len(loop_values) > 100:
            raise _StepFailed(n, sid, "FOR excede el máximo de 100 iteraciones.")
        if step.get("items") is not None and any(not isinstance(value, str) or not value.strip()
                                                  for value in loop_values):
            raise _StepFailed(n, sid, "FOR EACH requiere que cada elemento resuelva a una ruta de archivo.")
        count = len(loop_values)
        job.keep_result(sid, {"iterations": count, "count": count, "items": loop_values})
    elif kind == "timer":
        timer = step["timer"]
        try:
            target = (Path(str(recipes.resolve(timer["path"], context))).expanduser()
                      if timer["mode"] == "file" else None)
        except recipes.ResolveError as exc:
            raise _StepFailed(n, sid, str(exc)) from exc
        job.step(n, status="running")
        try:
            waited = await timer_step.wait(timer, target, job.cancel_requested, lambda text: job.step(n, detail=text))
        except timer_step.TimerError as exc:
            raise _StepFailed(n, sid, str(exc)) from exc
        except timer_step.TimerCancelled as exc:
            raise _Cancelled(str(exc)) from exc
        job.keep_result(sid, waited)
        job.step(n, detail=f"esperó {timer_step.clock_text(waited['waited_s'])}")
    elif kind == "script":
        try:
            args = recipes.resolve(step.get("arguments") or {}, context)
            file_path = recipes.resolve(step["file"], context) if step.get("file") else None
            code = script_step.source_of(step, file_path)
        except (recipes.RecipeError, recipes.ResolveError, script_step.ScriptError, OSError) as exc:
            raise _StepFailed(n, sid, str(exc)) from exc
        if not isinstance(args, dict):
            raise _StepFailed(n, sid, "Los parametros de la caja Script deben ser pares nombre / valor.")
        job.step(n, status="running")
        timeout = float(step["timeout_min"]) * 60 if step.get("timeout_min") else None
        try:
            result = await script_step.run(step, code, args, workspace, job.dir / "scripts" / sid, timeout)
        except script_step.ScriptError as exc:
            raise _StepFailed(n, sid, str(exc)) from exc
        job.keep_result(sid, result)
    elif kind == "workspace":
        from atlasgeo_ai.workspaces import workspace as workspace_api
        from atlasgeo_ai.workspaces.pathguard import workspace_roots

        try:
            resolved_artifact = recipes.resolve(step["artifact"], context)
        except (recipes.RecipeError, recipes.ResolveError, OSError, RuntimeError) as exc:
            raise _StepFailed(n, sid, f"No se pudo localizar el artefacto: {exc}") from exc
        source_values = resolved_artifact if isinstance(resolved_artifact, list) else [resolved_artifact]
        if not source_values or any(not isinstance(value, str) or not value.strip() for value in source_values):
            raise _StepFailed(n, sid, "El artefacto debe resolver a una ruta o lista de rutas de archivo.")
        roots = workspace_roots()
        target_name = step["workspace"]
        target_root = roots.get(target_name)
        if target_root is None:
            raise _StepFailed(n, sid, f"El workspace '{target_name}' no está registrado.")
        sources: list[Path] = []
        for value in source_values:
            try:
                source = Path(value).expanduser().resolve(strict=True)
            except (OSError, RuntimeError, ValueError) as exc:
                raise _StepFailed(n, sid, f"No se pudo abrir el artefacto '{value}': {exc}") from exc
            if not (source.is_file() or (source.is_dir() and source.suffix.lower() == ".gdb")):
                raise _StepFailed(n, sid, f"El artefacto '{source}' no es un archivo ni una Geodatabase (.gdb).")
            if not any(source.is_relative_to(Path(root).resolve()) for root in roots.values()):
                raise _StepFailed(n, sid, "Solo se pueden transferir archivos que ya estén dentro de un workspace registrado.")
            sources.append(source)
        destinations: list[Path] = []
        try:
            for index, source in enumerate(sources, 1):
                filename = step.get("filename") or source.name
                if len(sources) > 1 and step.get("filename"):
                    requested = Path(filename)
                    filename = f"{requested.stem}_{index}{requested.suffix}"
                elif len(sources) > 1:
                    filename = f"{index}_{filename}"
                destination = (Path(target_root) / "outputs" / "workflow_handoffs" / job.id / sid / filename).resolve()
                destination.relative_to(Path(target_root).resolve())
                destination.parent.mkdir(parents=True, exist_ok=True)
                if source.is_dir():                                    # Geodatabase: es una carpeta
                    shutil.copytree(source, destination, dirs_exist_ok=True)
                else:
                    shutil.copy2(source, destination)
                destinations.append(destination)
                if source.suffix.lower() == ".shp":
                    for suffix in (".shx", ".dbf", ".prj", ".cpg", ".qix"):
                        sidecar = source.with_suffix(suffix)
                        if sidecar.is_file() and sidecar.resolve().parent == source.parent:
                            shutil.copy2(sidecar, destination.with_suffix(suffix))
            meta = workspace_api.read_workspace_meta(Path(target_root))
            workspace.update(name=target_name, path=str(Path(target_root)),
                             epsg=int(meta["epsg"]) if str(meta.get("epsg") or "").isdigit() else None)
        except (OSError, ValueError, RuntimeError) as exc:
            raise _StepFailed(n, sid, f"No se pudo publicar el artefacto en el workspace: {exc}") from exc
        job.keep_result(sid, {"path": str(destinations[-1]), "paths": [str(path) for path in destinations],
                              "source": [str(path) for path in sources], "workspace": target_name,
                              "count": len(destinations)})
    job.step(n, status="done")


async def _run_tool(job: _Job, recipe: dict[str, Any], step: dict[str, Any], n: int, label: str,
                    context: dict[str, Any], workspace: dict[str, Any], call: Call, route_of: RouteOf,
                    overwrite: bool) -> None:
    sid = step["id"]
    try:
        if "when" in step and not recipes.evaluate_when(step["when"], context):
            job.step(n, status="skipped", detail="condicion when no satisfecha")
            return
        args = recipes.resolve(step.get("arguments") or {}, context)
        args = recipes.inline_code_file(step["tool"], args)    # el script del archivo, en su version actual
        args = recipes.with_code_reason(step["tool"], args, sid)
        args = recipes.filter_bands(step["tool"], args)        # solo las bandas elegidas en la caja
        args = await asyncio.to_thread(recipe_data.polygon_bboxes, args, step["tool"])   # poligono -> bbox
    except (recipes.RecipeError, recipes.ResolveError, recipe_data.DataError, OSError) as exc:
        raise _StepFailed(n, sid, str(exc)) from exc
    job.save(stage=label)
    job.step(n, status="running", started_at=time.strftime("%Y-%m-%dT%H:%M:%S"))
    if overwrite:
        args = _with_overwrite(step["tool"], args)
    # Sin `crs` en el paso: el del workspace, sin cambiar un CRS que la receta ya le puso a la tool.
    crs = step["crs"] if isinstance(step.get("crs"), dict) else {"mode": "workspace", "implicit": True}
    try:
        args, crs_info = await asyncio.to_thread(recipe_data.harmonize, step["tool"], args, crs,
                                                 _previous_files(recipe, sid, context["steps"]), workspace)
    except (recipe_data.DataError, OSError, ValueError) as exc:
        raise _StepFailed(n, sid, f"CRS: {exc}") from exc
    job.step(n, crs=crs_info)
    timeout = step.get("timeout_min")
    deadline = time.time() + float(timeout) * 60 if timeout else None
    result: dict[str, Any] = {}
    repeat_count = int(step.get("repeat", 1))
    for repeat_index in range(repeat_count):
        from atlasgeo_ai.core import session
        current = session.current()
        info = session.SessionInfo(id=current.id, workspace=workspace["name"], client=current.client) if current else None
        if info:
            with session.bind(info):
                payload, failure = await _await_call(job, call(step["tool"], args), deadline)
        else:
            payload, failure = await _await_call(job, call(step["tool"], args), deadline)
        if failure:
            raise _StepFailed(n, sid, failure)
        result = dict(payload or {})
        failure = item_errors(result)
        if failure:
            raise _StepFailed(n, sid, failure)
        waiter = _waiter(step["tool"], result, route_of) if step.get("wait", True) else None
        if waiter:
            final, failure = await _wait_job(job, call, waiter, result[waiter["id_key"]], deadline, n)
            result["job"] = final or {}
            if failure:
                job.step(n, job=result["job"])
                raise _StepFailed(n, sid, failure)
        gee = route_of(GEE_STATUS_TOOL)
        tasks = _gee_tasks(result) if step.get("wait", True) and gee and route_of(step["tool"]) == gee else []
        if tasks:
            result["gee_tasks"], failure = await _wait_gee_tasks(job, call, tasks, deadline, n)
            if failure:
                raise _StepFailed(n, sid, failure)
        if repeat_index + 1 < repeat_count:
            context["steps"][sid] = result
    job.keep_result(sid, result)
    partial = _errors_of(result)
    job.step(n, status="done", finished_at=time.strftime("%Y-%m-%dT%H:%M:%S"),
             **({"detail": f"{len(partial)} elemento(s) con error: " + _first_errors(partial)} if partial else {}))


def _step_refs(step: dict[str, Any]) -> set[str]:
    """Pasos cuyo resultado usa `step` (`${steps.<id>...}` en cualquiera de sus campos)."""
    return {r.split(".")[1] for r in recipes.refs([step.get("arguments"), step.get("expression"), step.get("message"),
                                                    step.get("when"), step.get("code"), step.get("artifact"),
                                                    step.get("items"), step.get("timer")])
            if r.startswith("steps.") and "." in r}


def _predecessors(recipe: dict[str, Any]) -> dict[str, set[str]]:
    """De que pasos depende cada uno: los unidos por una linea del editor y los que usa su resultado. Un paso sin
    ninguna linea ni referencia (o toda una receta sin lineas, escrita a mano o por el LLM) conserva el orden de la
    lista: espera al anterior. Solo las ramas conectadas corren en paralelo."""
    steps = recipe.get("steps") or []
    graph, _ = recipes.layout_graph(recipe)
    preds: dict[str, set[str]] = {s["id"]: set() for s in steps}
    for src, targets in graph.items():
        for dst in targets:
            if src in preds and dst in preds:
                preds[dst].add(src)
    for step in steps:
        preds[step["id"]] |= {u for u in _step_refs(step) if u in preds and u != step["id"]}
    linked = {src for src, targets in graph.items() if targets} | {dst for targets in graph.values() for dst in targets}
    for prev, step in zip(steps, steps[1:]):
        if step["id"] not in linked and not preds[step["id"]]:
            preds[step["id"]].add(prev["id"])
    return preds


def _plan_units(recipe: dict[str, Any], schedule: list[Any], loop_bodies: dict[str, list[dict[str, Any]]]
                ) -> tuple[dict[str, tuple[int, dict[str, Any]]], dict[str, set[str]]]:
    """Unidades que se programan (cada paso fuera de un For y cada For con su cuerpo) y de que unidades depende cada
    una: (unidades {id: (n, paso)}, dependencias {id: {ids}})."""
    preds = _predecessors(recipe)
    unit_of = {s["id"]: s["id"] for _, s, *_ in schedule}
    for loop_id, body in loop_bodies.items():
        unit_of.update({b["id"]: loop_id for b in body})
    units = {s["id"]: (n, s) for n, s, *_ in schedule}
    needs = {uid: {unit_of[p] for member, owner in unit_of.items() if owner == uid
                   for p in preds.get(member, set()) if p in unit_of} - {uid} for uid in units}
    return units, needs


def _loop_summary(previous: dict[str, Any] | None, collected: dict[str, list[Any]]) -> dict[str, Any]:
    """Resultado de un For al terminar: los de su cuerpo por vuelta y que elementos salieron validos o no (segun los
    indicadores ok/valid/is_valid de sus pasos)."""
    aggregates = {body_id: _aggregate_loop_values(items) for body_id, items in collected.items()}
    summary = dict(previous or {})
    summary["results"] = aggregates
    source_items = summary.get("items") or []
    valid_items, invalid_items, unvalidated_items = [], [], []
    for item_index, item in enumerate(source_items):
        flags = [vals[item_index].get(flag) for vals in collected.values()
                 if item_index < len(vals) and isinstance(vals[item_index], dict)
                 for flag in ("ok", "valid", "is_valid")
                 if isinstance(vals[item_index].get(flag), bool)]
        if flags and all(flags):
            valid_items.append(item)
        elif flags:
            invalid_items.append(item)
        else:
            unvalidated_items.append(item)
    summary.update(valid_items=valid_items, invalid_items=invalid_items, unvalidated_items=unvalidated_items,
                   valid_count=len(valid_items), invalid_count=len(invalid_items),
                   all_valid=len(valid_items) == len(source_items), any_valid=bool(valid_items),
                   processed_count=len(valid_items) + len(invalid_items))
    for aggregate in aggregates.values():
        if "valid_count" in aggregate:
            for key in ("valid_count", "invalid_count", "all_valid", "any_valid"):
                summary.setdefault(key, aggregate[key])
            break
    return summary


async def _run_units(job: _Job, units: dict[str, Any], needs: dict[str, set[str]],
                     run_unit: Callable[[str], Awaitable[None]], running: set[int]) -> None:
    """Lanza cada unidad cuando terminaron aquellas de las que depende (las ramas corren en paralelo). Un Stop, un
    Cancelar o un fallo inesperado cortan las demas ramas y las marca como interrumpidas."""
    pending = list(units)
    finished: set[str] = set()
    tasks: dict[asyncio.Task[None], str] = {}
    try:
        while pending or tasks:
            ready = [u for u in pending if needs[u] <= finished]
            if not ready and not tasks:              # dependencia circular: sigue en el orden de la receta
                ready = pending[:1]
            for uid in ready:
                pending.remove(uid)
                tasks[asyncio.create_task(run_unit(uid))] = uid
            done_tasks, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in done_tasks:
                finished.add(tasks.pop(task))
                task.result()                        # Stop, Cancelar o un fallo inesperado cortan la receta
    except BaseException:
        cut = set(running)                           # ramas que quedan a medias por un Stop o un Cancelar
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        for n in cut:
            job.step(n, status="cancelled", detail="interrumpido: otra rama detuvo o cancelo la receta")
        raise


def _save_outcome(job: _Job, recipe: dict[str, Any], context: dict[str, Any], failures: list[_StepFailed]) -> None:
    """Estado final de una receta que llego al final: sus salidas y si termino bien, con pasos fallidos o con
    salidas que no se pudieron resolver."""
    products, avisos = {}, []
    for name, value in (recipe.get("outputs") or {}).items():
        try:
            products[name] = recipes.resolve(value, context)
        except recipes.ResolveError as exc:
            avisos.append(f"outputs.{name}: {exc}")
    if failures:
        first = min(failures, key=lambda f: f.n)
        detail = " | ".join(f"paso {f.n} ({f.sid}): {f.error}" for f in failures)
        log.error("Workflow '%s' (%s) terminado con errores: %s", job.nombre, job.id, detail)
        job.save(state="error", stage="Terminado con errores", percent=100.0, products=products,
                 paso_fallido=first.n, error=detail)
    elif avisos:
        msg = " ".join(avisos)
        log.error("Workflow '%s' (%s) con salidas incompletas: %s", job.nombre, job.id, msg)
        job.save(state="error", stage="Salidas incompletas", percent=100.0, products=products,
                 error="No se pudieron resolver todas las salidas: " + msg, message=msg)
    else:
        job.save(state="done", stage="Terminado", percent=100.0, products=products)


async def _run(job: _Job, recipe: dict[str, Any], values: dict[str, Any], workspace: dict[str, str],
               from_step: int, prior: dict[str, Any], call: Call, route_of: RouteOf, overwrite: bool,
               on_done: Callable[[dict[str, Any]], Any] | None) -> None:
    """Ejecuta la receta. Cada paso arranca cuando terminan los pasos de los que depende, asi las ramas corren en
    paralelo; los pasos de un mismo programa van en fila (una llamada a la vez por servidor MCP). Las ramas son
    independientes: si un paso falla se saltan solo los que dependen de el y el resto sigue; al final el job queda
    con error y lista cada paso que fallo. El cuerpo de un For corre vuelta por vuelta, en el orden de la receta."""
    RUNNING.set(job.nombre)
    context = {"inputs": values, "workspace": workspace, "steps": job.results}
    running: set[int] = set()                    # pasos en curso (para marcarlos si se cancela o se detiene)
    last = [0]
    skipped_by_branch: set[str] = set()
    blocked: dict[str, str] = {}                  # paso -> paso fallido del que depende
    failures: list[_StepFailed] = []
    reused = _reused(recipe, from_step, prior)
    locks: dict[str, asyncio.Lock] = {}
    progress = {"done": 0, "total": 0}
    try:
        await _prepare_inputs(job, recipe, values, workspace)
        schedule, loop_bodies = _expand_for_steps(recipe)
        progress["total"] = len(schedule)
        units, needs = _plan_units(recipe, schedule, loop_bodies)

        def lock_of(step: dict[str, Any]) -> asyncio.Lock | None:
            if step.get("control"):
                return None
            server = route_of(step["tool"]) or step.get("server") or step["tool"]
            return locks.setdefault(server, asyncio.Lock())

        async def execute(n: int, step: dict[str, Any], ctx: dict[str, Any], skips: set[str],
                          blocks: dict[str, str], label: str) -> str:
            """Un paso: 'skipped' | 'reused' | 'failed' | 'done'. Las decisiones anotan su rama en `skips` y un
            fallo bloquea en `blocks` a los pasos que dependen de el."""
            sid = step["id"]
            if sid in skipped_by_branch or sid in skips:
                job.step(n, status="skipped", detail="rama no seleccionada")
                return "skipped"
            cause = blocked.get(sid) or blocks.get(sid)
            if cause:
                job.step(n, status="skipped", detail=f"depende de '{cause}', que fallo")
                return "skipped"
            if sid in reused:
                if sid in prior:
                    job.keep_result(sid, prior[sid])
                if step.get("control") in recipes.DECISIONS | {"else"}:
                    decision = (prior.get(sid) or {}).get("result")
                    if isinstance(decision, bool):
                        skips.update(_branch_region(recipe, sid, decision))
                job.step(n, status="reused" if sid in prior else "skipped")
                return "reused"
            if job.cancel_requested():
                raise _Cancelled("cancelado por el usuario")
            lock = lock_of(step)
            if lock is not None:
                await lock.acquire()
            running.add(n)
            last[0] = n
            job.save(percent=round(100.0 * progress["done"] / max(progress["total"], 1), 1))
            try:
                if step.get("control"):
                    await _run_control(job, recipe, step, n, ctx, skips, workspace, call)
                else:
                    await _run_tool(job, recipe, step, n, label, ctx, workspace, call, route_of, overwrite)
                return "done"
            except _StepFailed as exc:
                failures.append(exc)
                log.error("Workflow '%s' (%s) paso %d (%s) fallo: %s", job.nombre, job.id, n, exc.sid, exc.error)
                job.step(n, status="error", error=exc.error)
                for dep in _dependents(recipe, sid):
                    blocks.setdefault(dep, sid)
                return "failed"
            finally:
                running.discard(n)
                progress["done"] += 1
                if lock is not None:
                    lock.release()

        async def run_unit(uid: str) -> None:
            n, step = units[uid]
            outcome = await execute(n, step, context, skipped_by_branch, blocked, f"{uid} ({step.get('tool', 'control')})")
            if outcome != "done" or step.get("control") != "for":
                return
            items = (context["steps"].get(uid) or {}).get("items") or []
            body = loop_bodies.get(uid) or []
            progress["total"] += len(items) * len(body)
            collected: dict[str, list[Any]] = {b["id"]: [] for b in body}
            for index, item in enumerate(items):
                ctx = {**context, "loop": {"item": item, "index": index, "count": len(items)}}
                skips: set[str] = set()                  # ramas y bloqueos de esta vuelta, no de las siguientes
                blocks: dict[str, str] = {}
                for body_step in body:
                    bn = next(i for i, s in enumerate(recipe["steps"], 1) if s.get("id") == body_step["id"])
                    outcome = await execute(bn, body_step, ctx, skips, blocks,
                                            f"{body_step['id']} · iteración {index + 1}")
                    collected[body_step["id"]].append(
                        prior.get(body_step["id"]) if outcome == "reused"
                        else context["steps"].get(body_step["id"]) if outcome == "done" else None)
            job.keep_result(uid, _loop_summary(context["steps"].get(uid), collected))

        await _run_units(job, units, needs, run_unit, running)
        _save_outcome(job, recipe, context, failures)
    except _Stopped as exc:
        if exc.n:
            job.step(exc.n, status="stopped")
        for item in job.progress["steps"]:
            if item["status"] == "pending":
                item["status"] = "skipped"
        log.warning("Workflow '%s' (%s) detenido en '%s': %s", job.nombre, job.id, exc.sid, exc.reason)
        job.notify(exc.sid, exc.reason, kind="stopped")
        job.save(state="stopped", stage="Detenido", percent=100.0, message=exc.reason, error=None)
    except _StepFailed as exc:                     # una entrada de la receta no se pudo preparar
        log.error("Workflow '%s' (%s) fallo al preparar '%s': %s", job.nombre, job.id, exc.sid, exc.error)
        job.save(state="error", paso_fallido=1, error=f"{exc.sid}: {exc.error}")
    except _Cancelled as exc:
        for n in running or ({last[0]} if last[0] else set()):
            job.step(n, status="cancelled")
        log.warning("Workflow '%s' (%s) cancelado: %s", job.nombre, job.id, exc)
        job.save(state="cancelled", error=str(exc), paso_fallido=last[0] or None)
    except asyncio.CancelledError:
        log.error("Workflow '%s' (%s) interrumpido: el gateway se detuvo durante el job", job.nombre, job.id)
        job.save(state="error", paso_fallido=last[0] or None, error="el gateway se detuvo durante el job")
        raise
    except Exception as exc:  # noqa: BLE001 - un fallo inesperado deja el job cerrado, nunca "running" para siempre
        log.error("Workflow '%s' (%s) error inesperado: %s: %s", job.nombre, job.id, type(exc).__name__, exc)
        job.save(state="error", paso_fallido=last[0] or None, error=f"{type(exc).__name__}: {exc}"[:ERROR_CHARS])
    finally:
        if job.progress.get("state") in TERMINAL:
            job.save(ended_at=time.time())
        _TASKS.pop(job.id, None)
        if on_done is not None:
            try:
                on_done(dict(job.progress))
            except Exception:
                log.debug("registrar la corrida es una ayuda", exc_info=True)


def running_jobs() -> int:
    """Recetas que siguen corriendo en este proceso (el daemon no se apaga por inactividad mientras haya alguna)."""
    return sum(1 for task in _TASKS.values() if not task.done())


def start(nombre: str, recipe: dict[str, Any], values: dict[str, Any], workspace: dict[str, str], *, call: Call,
          route_of: RouteOf, from_step: int = 1, prior: dict[str, Any] | None = None, overwrite: bool = False,
          on_done: Callable[[dict[str, Any]], Any] | None = None) -> dict[str, Any]:
    """Lanza la receta en segundo plano (requiere un event loop en marcha) y devuelve el job."""
    recipe = recipes.upgrade(recipe)
    with contextlib.suppress(OSError, ValueError, RuntimeError):   # podar es una ayuda: nunca impide lanzar
        prune_finished()
    job_id = uuid.uuid4().hex[:8]
    folder = workspace_meta_dir(workspace["path"]) / "workflow_jobs" / job_id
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
