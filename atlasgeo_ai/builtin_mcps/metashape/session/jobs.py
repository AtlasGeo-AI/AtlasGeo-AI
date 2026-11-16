"""Jobs de Metashape: operaciones largas en segundo plano con progreso consultable y cancelacion.

Cada job tiene su carpeta (`<salida>/_atlasgeo_jobs/<id>/`) con `progress.json` (lo escribe Metashape),
`request.json` y `worker.log`. Corre headless (un proceso propio) o en tu ventana (el puente lo atiende).
"""

from __future__ import annotations

import json
import subprocess
import time
import uuid
from pathlib import Path
from typing import Any

from atlasgeo_ai.builtin_mcps import get_logger
from atlasgeo_ai.builtin_mcps.metashape.atlasgeo_metashape import protocol
from atlasgeo_ai.builtin_mcps.metashape.atlasgeo_metashape.jsonio import write_json
from atlasgeo_ai.builtin_mcps.metashape.session import bridge, headless, manager
from atlasgeo_ai.paths import metashape_dir

log = get_logger("metashape-mcp", server_name="metashape")

STALL_SECONDS = 600
PROCS: dict[str, subprocess.Popen] = {}
_PROGRESS_KEYS = ("state", "stage", "percent", "message", "products", "error", "pasos", "paso_fallido", "workflow",
                  "desde")
TERMINAL = ("done", "error", "cancelled", "stalled")


def index_path() -> Path:
    return metashape_dir() / "jobs.json"


def load_index() -> dict[str, dict[str, str]]:
    try:
        data = json.loads(index_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):   # ValueError cubre JSONDecodeError y UnicodeDecodeError
        return {}
    if not isinstance(data, dict):  # un indice corrupto no debe tumbar list_jobs/get_job_status
        return {}
    out = {}
    for k, v in data.items():
        if isinstance(v, str):
            out[str(k)] = {"dir": v, "mode": "headless"}
        elif isinstance(v, dict) and isinstance(v.get("dir"), str):
            out[str(k)] = {key: str(val) for key, val in v.items()}
    return out


def save_index(idx: dict[str, dict[str, str]]) -> None:
    write_json(index_path(), idx)


def _initial_progress() -> dict[str, Any]:
    return {"state": "running", "stage": "En cola", "percent": 0.0, "message": "", "products": {}, "error": None,
            "updated_at": time.time()}


def busy_live_job() -> str | None:
    """Job en curso en tu ventana (la ventana atiende uno a la vez)."""
    for job_id, entry in load_index().items():
        if entry.get("mode") == "live" and status(job_id).get("state") == "running":
            return job_id
    return None


def start(op: str, params: dict[str, Any], job_root: Path, *, project: str | None = None, chunk: Any = None,
          target: str = "auto", label: str = "", extra: dict[str, str] | None = None) -> dict[str, Any]:
    where, err = manager.resolve_target(target)
    if err:
        return {"error": err}
    if where == "live":
        busy = busy_live_job()
        if busy:
            return {"error": f"Tu Metashape ya esta con el job {busy}: espera a que termine o usa target='headless'."}
    job_id = uuid.uuid4().hex[:8]
    job_dir = job_root / "_atlasgeo_jobs" / job_id
    job_dir.mkdir(parents=True, exist_ok=True)
    write_json(job_dir / "progress.json", _initial_progress())
    body = {**manager.payload(op, params, project, chunk), "job_dir": str(job_dir)}
    entry = {"dir": str(job_dir), "mode": where, "op": op, "label": label, **(extra or {})}
    if where == "headless":
        proc = headless.start(body, job_dir)
        if isinstance(proc, str):   # interprete/exe inexistente: el job no debe quedar "running"
            write_json(job_dir / "progress.json", {**_initial_progress(), "state": "error", "message": "no arranco",
                                                   "error": proc})
            return {"error": proc}
        PROCS[job_id] = proc
        (job_dir / "pid").write_text(str(proc.pid), encoding="utf-8")
    else:
        with manager.RUN_LOCK:
            err = manager.SESSION.ensure(launch=True)
            if err:
                return {"error": err}
            rid = manager.SESSION.submit(body)
        entry["rid"] = rid.name
    idx = load_index()
    idx[job_id] = entry
    save_index(idx)
    log.info("[metashape] job %s (%s, %s) en %s", job_id, op, where, job_dir)
    return {"job_id": job_id, "target": where, "job_dir": str(job_dir),
            "next_step": "consulta el avance con get_job_status(job_id); puede tardar de minutos a horas."}


def status(job_id: str) -> dict[str, Any]:
    entry = load_index().get(job_id)
    if not entry:
        return {"error": f"job '{job_id}' desconocido (ver list_jobs)"}
    jd = Path(entry["dir"])
    try:
        data = json.loads((jd / "progress.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"job_id": job_id, "state": "unknown", "error": "sin progress.json"}
    if not isinstance(data, dict):
        return {"job_id": job_id, "state": "unknown", "error": "progress.json corrupto"}
    if data.get("state") == "running":
        proc = PROCS.get(job_id)
        stale = time.time() - float(data.get("updated_at", 0) or 0) > STALL_SECONDS
        if proc is not None and proc.poll() is not None:
            data.update(state="error", message="ver worker.log",
                        error=data.get("error") or f"el proceso terminó (rc={proc.returncode}) sin cerrar el job")
        elif proc is None and stale:
            data.update(state="stalled",
                        message=f"sin actualizar hace >{STALL_SECONDS // 60} min (¿se cerró Metashape?)")
    out = {"job_id": job_id, "mode": entry.get("mode"), "op": entry.get("op"),
           **{k: data.get(k) for k in _PROGRESS_KEYS if k in data or k in ("state", "error")}, "job_dir": str(jd)}
    if entry.get("workflow") and out.get("state") in TERMINAL and not entry.get("registrado"):
        _record_workflow_run(job_id, entry["workflow"], {**out, "project": entry.get("project")})
    return out


def _record_workflow_run(job_id: str, workflow: str, status: dict[str, Any]) -> None:
    """F4: la corrida terminada queda en el cerebro enlazada a la ficha del workflow (una sola vez)."""
    from atlasgeo_ai.tools import workflows

    if workflows.record_run(workflow, status) is None:
        return
    idx = load_index()
    if job_id in idx:
        idx[job_id]["registrado"] = "1"
        save_index(idx)


def list_all() -> list[dict[str, Any]]:
    return [status(j) for j in load_index()]


def cancel(job_id: str) -> dict[str, Any]:
    entry = load_index().get(job_id)
    if not entry:
        return {"error": f"job '{job_id}' desconocido"}
    jd = Path(entry["dir"])
    try:
        data = json.loads((jd / "progress.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    running = data.get("state") == "running"
    if running:
        (jd / "cancel").write_text("", encoding="utf-8")   # el runtime lo ve en el siguiente progreso
    if entry.get("mode") == "live":
        if running and entry.get("rid"):   # aun en cola: el puente lo descarta sin empezar
            (bridge.box_dir() / (entry["rid"] + protocol.CANCEL_SUFFIX)).write_text("", encoding="utf-8")
    else:
        proc = PROCS.get(job_id)
        pid = proc.pid if proc else None
        if pid is None:
            try:
                pid = int((jd / "pid").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                pid = None
        # Un job ya terminado no se mata: su PID pudo reciclarse para otro proceso del usuario.
        if not running or (proc is not None and proc.poll() is not None) or (pid is not None and pid <= 0):
            pid = None
        if pid is not None:
            headless.kill(pid)
    if running:
        data.update(state="cancelled", message="cancelado por el usuario", updated_at=time.time())
        write_json(jd / "progress.json", data)
    return {"job_id": job_id, "state": "cancelled"}
