# ==============================================================================
# SCRIPT_ID: vigilante
# DESCRIPTION: Modo vigilante: script ligero (sin LLM, cero tokens) que sigue un job largo leyendo su
#   progress.json. Las fases terminadas solo se anotan; ante un ERROR, un job ATASCADO (sin avance), una
#   cancelacion o el FIN, deja el evento, avisa con una notificacion de Windows y TERMINA: al terminar, el cliente
#   LLM que lo lanzo en segundo plano (p. ej. Claude Code) se reactiva para resolver o verificar. Eventos en
#   `<workspace>/.atlasgeo/eventos.jsonl` (cola para sesiones cerradas u otros clientes).
# INPUTS: {"job": "str job_id o carpeta del job", "intervalo": "int s", "atascado_min": "int min"}
# OUTPUTS: {"stdout": "JSON del evento que lo desperto", "eventos.jsonl": "historial de eventos"}
# DEPENDENCIES: [psutil, tools.automatizacion]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import argparse
import json
import logging
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from atlasgeo_ai.paths import workspace_meta_dir
from atlasgeo_ai.tools import workflow_args

log = logging.getLogger(__name__)

WAKE = {"done": "fin", "error": "error", "cancelled": "cancelado", "stopped": "detenido", "stalled": "atascado"}
DEFAULT_INTERVAL_S = 15
DEFAULT_STALL_MIN = 30
EVENTS_FILE = "eventos.jsonl"


def resolve_job(job: str) -> tuple[str, Path] | None:
    """(job_id, carpeta) desde un job_id (de Metashape o de una receta de AtlasGeo) o la ruta de la carpeta."""
    path = Path(job)
    if (path / "progress.json").is_file():
        return path.name, path
    from atlasgeo_ai.builtin_mcps.metashape.session import jobs
    from atlasgeo_ai.tools import recipe_runner

    entry = jobs.load_index().get(job) or recipe_runner.load_index().get(job)
    return (job, Path(entry["dir"])) if entry else None


def events_path(job_dir: Path) -> Path:
    from atlasgeo_ai.gateway.pathguard import workspace_containing, workspace_roots
    from atlasgeo_ai.paths import metashape_runtime_dir

    ws = workspace_containing(job_dir)
    root = workspace_roots().get(ws) if ws else None
    return (workspace_meta_dir(root) / EVENTS_FILE) if root else (metashape_runtime_dir() / EVENTS_FILE)


def _append(path: Path, event: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(event, ensure_ascii=False) + "\n")


def _read_progress(job_dir: Path) -> dict[str, Any]:
    try:
        data = json.loads((job_dir / "progress.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _pid_alive(job_dir: Path) -> bool | None:
    """Si el proceso headless del job sigue vivo (None si no hay pid: job en la ventana del usuario)."""
    try:
        pid = int((job_dir / "pid").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    try:
        import psutil

        return psutil.pid_exists(pid) and psutil.Process(pid).status() != psutil.STATUS_ZOMBIE
    except Exception:  # noqa: BLE001
        return None


def _accion(tipo: str, politica: str, data: dict[str, Any]) -> str:
    if tipo == "fin":
        return "Verifica el resultado (metashape_quality, productos, reporte); si dejo una leccion, guardala con log_execution."
    if tipo == "cancelado":
        return "El usuario cancelo el job: no lo relances sin que lo pida."
    paso = data.get("paso_fallido")
    retomar = f" y retoma con workflow_run(..., from_step={paso})" if paso else ""
    if politica == "resolver":
        return f"Analiza el error, corrige (max. 3 intentos){retomar}; luego relanza el vigilante."
    return ("Explica el error al usuario y deja tu arreglo con job_confirmation(action='propose', workflow, "
            f"proposal, retry); espera su decision con el comando que te devuelve{retomar} solo si la aprueba.")


def _record_end(job_id: str) -> None:
    """Al terminar, el estado del job deja la corrida registrada (cerebro y ultima corrida del workflow)."""
    try:
        from atlasgeo_ai.builtin_mcps.metashape.session import jobs

        jobs.status(job_id)
    except Exception:  # noqa: BLE001 - registrar es una ayuda: el evento se entrega igual
        log.debug("registrar es una ayuda: el evento se entrega igual", exc_info=True)


# Script constante: el titulo y el texto llegan por variables de entorno y nunca se interpolan en el comando
# (un error con `$(...)` o un backtick no debe ejecutarse en PowerShell).
_NOTIFY_SCRIPT = (
    "Add-Type -AssemblyName System.Windows.Forms; $n = New-Object System.Windows.Forms.NotifyIcon; "
    "$n.Icon = [System.Drawing.SystemIcons]::Information; $n.Visible = $true; "
    "$n.ShowBalloonTip(10000, $env:ATLASGEO_NOTIFY_TITLE, $env:ATLASGEO_NOTIFY_TEXT, 'Info'); "
    "Start-Sleep -Seconds 8; $n.Dispose()"
)
NOTIFY_TEXT_MAX = 200


def notify(title: str, text: str) -> None:
    """Notificacion de Windows (globo de la bandeja), sin modulos extra. Nunca falla."""
    if os.name != "nt":
        return
    env = {**os.environ, "ATLASGEO_NOTIFY_TITLE": title, "ATLASGEO_NOTIFY_TEXT": text[:NOTIFY_TEXT_MAX]}
    try:
        subprocess.Popen(["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", _NOTIFY_SCRIPT],
                         env=env, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except OSError:
        pass


def watch(job: str, interval: float = DEFAULT_INTERVAL_S, stall_min: float = DEFAULT_STALL_MIN,
          max_s: float | None = None) -> dict[str, Any]:
    """Sigue el job hasta un evento que requiere al LLM y lo devuelve. `max_s` corta la espera (tests)."""
    found = resolve_job(job)
    if found is None:
        return {"tipo": "error", "error": f"job '{job}' desconocido (ver list_jobs)"}
    job_id, job_dir = found
    from atlasgeo_ai.tools import automatizacion

    cfg = automatizacion.for_path(job_dir) or dict(automatizacion.DEFAULTS)
    events = events_path(job_dir)
    last_stage = None
    t0 = time.time()
    while True:
        data = _read_progress(job_dir)
        state = data.get("state")
        stage = data.get("stage")
        if stage and stage != last_stage and state == "running":
            _append(events, {"tipo": "fase", "job_id": job_id, "etapa": stage, "at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                             "visto": True})
            last_stage = stage
        if state == "running":
            if _pid_alive(job_dir) is False and _read_progress(job_dir).get("state") == "running":
                state, data = "error", {**data, "error": data.get("error") or "el proceso de Metashape termino sin "
                                                                              "cerrar el job (ver worker.log)"}
            elif time.time() - float(data.get("updated_at") or time.time()) > stall_min * 60:
                state = "stalled"
        if state in WAKE:
            tipo = WAKE[state]
            _record_end(job_id)
            event = {"tipo": tipo, "job_id": job_id, "job_dir": str(job_dir), "workflow": data.get("workflow"),
                     "estado": state, "etapa": stage, "paso_fallido": data.get("paso_fallido"),
                     "error": data.get("error"), "politica_errores": cfg["errores"],
                     "accion": _accion(tipo, cfg["errores"], data), "at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                     "visto": False}
            _append(events, event)
            notify(f"AtlasGeo · {tipo}", f"{data.get('workflow') or job_id}: {data.get('error') or stage or state}")
            return event
        if max_s is not None and time.time() - t0 > max_s:
            return {"tipo": "sigue", "job_id": job_id, "estado": state, "etapa": stage}
        time.sleep(interval)


def pending(workspace: str, mark_seen: bool = True) -> list[dict[str, Any]]:
    """Eventos que requieren al LLM y aun no se atendieron (cola para sesiones cerradas u otros clientes)."""
    from atlasgeo_ai.gateway.pathguard import workspace_roots

    root = workspace_roots().get(workspace)
    if root is None:
        return []
    path = workspace_meta_dir(root) / EVENTS_FILE
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    events, out = [], []
    for line in lines:
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if not ev.get("visto"):
            out.append(dict(ev))
            ev["visto"] = mark_seen
        events.append(ev)
    if mark_seen and out:
        from atlasgeo_ai.tools.config_store import atomic_write_text

        atomic_write_text(path, "".join(json.dumps(e, ensure_ascii=False) + "\n" for e in events))
    return out


def wait_decision(workspace: str, cid: str, interval: float = 5.0, max_s: float | None = None) -> dict[str, Any]:
    """Espera (sin LLM) a que el usuario apruebe o rechace la propuesta `cid` y termina con la decision."""
    from atlasgeo_ai.tools import confirmaciones

    item = confirmaciones.wait(workspace, cid, interval, max_s)
    if item.get("error") or item.get("sigue_esperando"):
        return item
    aprobada = item["estado"] == confirmaciones.APROBADA
    retry = workflow_args.english(item.get("reintento"))
    accion = (f"El usuario APROBO: relanza con workflow_run(name='{item['workflow']}', "
              f"**{json.dumps(retry, ensure_ascii=False)})."
              if aprobada else "El usuario RECHAZO la propuesta: no relances; preguntale como seguir.")
    return {"tipo": "decision", "confirmacion": cid, "workflow": item["workflow"], "estado": item["estado"],
            "accion": accion}


def command(job_id: str) -> str:
    return f'"{sys.executable}" -m atlasgeo_ai.tools.vigilante {job_id}'


def decision_command(workspace: str, cid: str) -> str:
    return f'"{sys.executable}" -m atlasgeo_ai.tools.vigilante --confirmacion {cid} --workspace "{workspace}"'


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Vigila un job largo y termina solo ante error, atasco o fin; o espera "
                                             "la decision del usuario sobre una propuesta (--confirmacion).")
    ap.add_argument("job", nargs="?", help="job_id (list_jobs) o carpeta del job")
    ap.add_argument("--intervalo", type=float, default=DEFAULT_INTERVAL_S, help="segundos entre lecturas")
    ap.add_argument("--atascado-min", type=float, default=DEFAULT_STALL_MIN, help="minutos sin avance = atascado")
    ap.add_argument("--confirmacion", help="id de la propuesta (job_confirmation) cuya decision se espera")
    ap.add_argument("--workspace", help="workspace de la propuesta (con --confirmacion)")
    args = ap.parse_args(argv)
    if args.confirmacion:
        if not args.workspace:
            ap.error("--confirmacion requiere --workspace")
        result = wait_decision(args.workspace, args.confirmacion, min(args.intervalo, 5.0))
    elif args.job:
        result = watch(args.job, args.intervalo, args.atascado_min)
    else:
        ap.error("indica el job o --confirmacion")
    print(json.dumps(result, ensure_ascii=False), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
