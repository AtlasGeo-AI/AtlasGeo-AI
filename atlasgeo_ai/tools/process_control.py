# ==============================================================================
# SCRIPT_ID: tools_process_control
# DESCRIPTION: Control de procesos atascados desde la WebUI: descartar una llamada
#   "en ejecucion" que nunca cerro (evento tool_cancelled) y matar el programa
#   asociado (ENVI/IDL, QGIS, Metashape, ArcGIS Pro). Solo nombres de proceso de una
#   lista cerrada; nunca recibe comandos ni rutas del cliente. Por defecto solo mata
#   PIDs lanzados por AtlasGeo (registro launched_pids.json); matar todas las instancias
#   por nombre exige force_all=True.
# INPUTS: {"software": "envi|qgis|metashape|arcgispro", "force_all": "bool"}
# OUTPUTS: {"killed": "list[str]", "not_running": "list[str]", "denied": "list[str]"}
# DEPENDENCIES: [stdlib, atlasgeo_ai.core.activity_store, atlasgeo_ai.paths]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import contextlib
import json
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

# Lista cerrada: software -> ejecutables que se pueden terminar.
KILLABLE: dict[str, tuple[str, ...]] = {
    "envi": ("envi.exe", "envi_idl.exe", "idl.exe", "idlrt.exe", "idl_opserver.exe"),
    "qgis": ("qgis-bin.exe", "qgis-ltr-bin.exe", "qgis-bin-ltr.exe"),
    "metashape": ("metashape.exe",),
    "arcgispro": ("ArcGISPro.exe",),
}

_registry_lock = threading.RLock()
_REGISTRY_NAME = "launched_pids.json"
_REGISTRY_MAX_AGE_S = 7 * 24 * 3600     # un pid registrado hace mas de una semana ya pudo reutilizarse
_DENIED_CODES = {5}                    # ERROR_ACCESS_DENIED
_NOT_FOUND_CODES = {128}               # taskkill: "proceso no encontrado"
_DENIED_MARKERS = ("access is denied", "acceso denegado", "access denied")
_NOT_FOUND_MARKERS = ("not found", "no se encontr", "no running instance", "no tasks are running")


# --- Registro de PIDs lanzados por AtlasGeo -------------------------------------------------------------------

def _registry_path(registry: Path | None = None) -> Path:
    if registry is not None:
        return Path(registry)
    from atlasgeo_ai.paths import launched_pids_path

    return launched_pids_path()


def _load_registry(registry: Path | None = None) -> dict[str, list[dict[str, Any]]]:
    try:
        data = json.loads(_registry_path(registry).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    # Registro corrupto/manipulado: solo se conservan listas de filas dict (el resto se descarta).
    return {str(k): [r for r in v if isinstance(r, dict)] for k, v in data.items() if isinstance(v, list)}


def _save_registry(data: dict[str, list[dict[str, Any]]], registry: Path | None = None) -> None:
    from atlasgeo_ai.tools.config_store import atomic_write_text

    try:
        atomic_write_text(_registry_path(registry), json.dumps(data, ensure_ascii=False))
    except OSError:
        pass  # el registro es una ayuda: sin el, kill_software pide confirmacion


def _update_registry(change: Callable[[dict[str, list[dict[str, Any]]]], None], registry: Path | None = None) -> None:
    """Lectura-modificacion-escritura del registro con lock entre hilos Y procesos (el daemon y los backends de
    ENVI/Metashape escriben el mismo archivo). Al escribir se podan las filas caducadas: el archivo no crece sin fin."""
    from atlasgeo_ai.tools.config_store import file_lock

    path = _registry_path(registry)
    cutoff = time.time() - _REGISTRY_MAX_AGE_S
    with _registry_lock, contextlib.ExitStack() as stack:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            stack.enter_context(file_lock(path))
        except (OSError, TimeoutError):
            pass   # sin lock entre procesos se sigue igual: el registro es una ayuda
        data = _load_registry(registry)
        change(data)
        pruned = {k: [r for r in rows if _row_fresh(r, cutoff)] for k, rows in data.items()}
        _save_registry({k: rows for k, rows in pruned.items() if rows}, registry)


def _row_fresh(row: dict[str, Any], cutoff: float) -> bool:
    try:
        return float(row.get("ts", 0)) >= cutoff
    except (TypeError, ValueError):
        return False


def register_pid(software: str, pid: int, exe: str | None = None, *, registry: Path | None = None) -> None:
    """Anota un PID lanzado por AtlasGeo (los lanzadores de ENVI/QGIS/Metashape/ArcGIS Pro deben llamarlo tras Popen)."""
    key = (software or "").strip().lower()
    # bool es subclase de int: True seria el PID 1
    if key not in KILLABLE or isinstance(pid, bool) or not isinstance(pid, int) or pid <= 1:
        return

    def change(data: dict[str, list[dict[str, Any]]]) -> None:
        rows = [r for r in data.get(key, []) if r.get("pid") != pid]
        rows.append({"pid": pid, "exe": exe or "", "ts": time.time()})
        data[key] = rows

    _update_registry(change, registry)


def forget_pid(software: str, pid: int, *, registry: Path | None = None) -> None:
    """Quita del registro un PID que ya termino (los lanzadores lo llaman al acabar el proceso)."""
    _forget_pids(software, [pid], registry)


def _registered_rows(software: str, registry: Path | None = None) -> list[tuple[int, float]]:
    """(pid, ts) validos y no caducados; las filas corruptas se ignoran (nunca lanzan)."""
    cutoff = time.time() - _REGISTRY_MAX_AGE_S
    out: list[tuple[int, float]] = []
    for r in _load_registry(registry).get((software or "").strip().lower(), []):
        try:
            pid, ts = r.get("pid"), float(r.get("ts", 0))
        except (TypeError, ValueError):
            continue
        if isinstance(pid, int) and not isinstance(pid, bool) and pid > 1 and ts >= cutoff:
            out.append((pid, ts))
    return out


def registered_pids(software: str, *, registry: Path | None = None) -> list[int]:
    """PIDs de `software` lanzados por AtlasGeo y aun no caducados."""
    return [pid for pid, _ in _registered_rows(software, registry)]


def _pid_recycled(pid: int, registered_ts: float) -> bool:
    """True si el PID pertenece hoy a un proceso creado DESPUES de registrarlo (PID reciclado).

    Sin psutil o sin poder consultar devuelve False (comportamiento previo)."""
    try:
        import psutil

        return psutil.Process(pid).create_time() > registered_ts + 5.0
    except Exception:  # noqa: BLE001 - ImportError, NoSuchProcess, AccessDenied...
        return False


def _forget_pids(software: str, pids: list[int], registry: Path | None = None) -> None:
    if not pids:
        return
    key = software.strip().lower()

    def change(data: dict[str, list[dict[str, Any]]]) -> None:
        data[key] = [r for r in data.get(key, []) if r.get("pid") not in pids]

    _update_registry(change, registry)


# --- Utilidades ------------------------------------------------------------------------------------------

def _classify(res: Any) -> str:
    """'killed' | 'denied' | 'not_running' | 'failed' segun el resultado de taskkill/kill."""
    code = getattr(res, "returncode", 1)
    if code == 0:
        return "killed"
    text = f"{getattr(res, 'stdout', '') or ''} {getattr(res, 'stderr', '') or ''}".lower()
    if code in _DENIED_CODES or any(m in text for m in _DENIED_MARKERS):
        return "denied"
    if code in _NOT_FOUND_CODES or any(m in text for m in _NOT_FOUND_MARKERS):
        return "not_running"
    return "failed"


def _find_pids(exe: str) -> list[int] | None:
    """PIDs en ejecucion de una imagen (tasklist/pgrep). None si no se pudo consultar."""
    try:
        if sys.platform.startswith("win"):
            out = subprocess.run(["tasklist", "/FI", f"IMAGENAME eq {exe}", "/FO", "CSV", "/NH"],
                                 capture_output=True, text=True, timeout=20).stdout or ""
            pids: list[int] = []
            for line in out.splitlines():
                parts = [p.strip('"') for p in line.strip().split('","')]
                if len(parts) >= 2 and parts[0].lower() == exe.lower() and parts[1].isdigit():
                    pids.append(int(parts[1]))
            return pids
        out = subprocess.run(["pgrep", "-f", exe.removesuffix(".exe")],
                             capture_output=True, text=True, timeout=20).stdout or ""
        return [int(x) for x in out.split() if x.isdigit()]
    except Exception:  # noqa: BLE001 - sin la utilidad: se trata como "no se pudo comprobar"
        return None


def _kill_cmd(pid: int) -> list[str]:
    if sys.platform.startswith("win"):
        return ["taskkill", "/F", "/T", "/PID", str(pid)]
    return ["kill", "-KILL", str(pid)]


def kill_software(
    name: str,
    *,
    run: Callable[..., Any] = subprocess.run,
    force_all: bool = False,
    registry: Path | None = None,
    find_pids: Callable[[str], list[int] | None] = _find_pids,
    is_recycled: Callable[[int, float], bool] = _pid_recycled,
) -> dict[str, Any]:
    """Termina (con sus hijos) los procesos del software indicado. `name` debe estar en KILLABLE.

    Por defecto SOLO mata los PIDs que AtlasGeo lanzo (registro `launched_pids.json`). Si hay instancias en
    ejecucion que AtlasGeo no lanzo (p. ej. del propio usuario) NO se tocan: se devuelve `requires_confirmation`
    con los PIDs encontrados; repetir con `force_all=True` mata todas las instancias por nombre de imagen.
    Resultado: `killed`, `not_running`, `denied` (sin permisos: codigo 5 / "Access is denied") y `failed`."""
    key = (name or "").strip().lower()
    if key not in KILLABLE:
        return {"error": f"software no permitido: {name!r} (permitidos: {', '.join(sorted(KILLABLE))})"}
    killed: list[str] = []
    missing: list[str] = []
    denied: list[str] = []
    failed: list[str] = []

    def _apply(label: str, status: str) -> None:
        {"killed": killed, "not_running": missing, "denied": denied}.get(status, failed).append(label)

    def _execute(cmd: list[str]) -> str:
        try:
            return _classify(run(cmd, capture_output=True, text=True, timeout=20))
        except Exception:  # noqa: BLE001 - sin utilidad o sin permisos: se informa, no se rompe
            return "failed"

    mine = _registered_rows(key, registry)
    if mine:
        gone: list[int] = []
        for pid, ts in mine:
            # PID reciclado por el SO: ya no es el proceso que lanzo AtlasGeo, NO se mata.
            if is_recycled(pid, ts):
                _apply(f"pid {pid}", "not_running")
                gone.append(pid)
                continue
            status = _execute(_kill_cmd(pid))
            _apply(f"pid {pid}", status)
            if status in ("killed", "not_running"):
                gone.append(pid)
        _forget_pids(key, gone, registry)
        return {"software": key, "scope": "launched_by_atlas", "killed": killed, "not_running": missing,
                "denied": denied, "failed": failed}

    if not force_all:
        found: dict[str, list[int]] = {}
        unknown = False
        for exe in KILLABLE[key]:
            pids = find_pids(exe)
            if pids is None:
                unknown = True
            elif pids:
                found[exe] = pids
        if found or unknown:
            return {
                "software": key, "scope": "none", "killed": [], "not_running": [], "denied": [], "failed": [],
                "requires_confirmation": True, "running": found,
                "message": (
                    "AtlasGeo no lanzo ningun proceso de este software: las instancias en ejecucion pueden ser del usuario "
                    "y no se tocaron. Repite con force_all=true para terminarlas todas por nombre."
                    if found else "No se pudo comprobar que procesos hay en ejecucion; repite con force_all=true."
                ),
            }
        return {"software": key, "scope": "none", "killed": [], "not_running": list(KILLABLE[key]), "denied": [],
                "failed": []}

    for exe in KILLABLE[key]:
        if sys.platform.startswith("win"):
            cmd = ["taskkill", "/F", "/T", "/IM", exe]
        else:
            cmd = ["pkill", "-f", exe.removesuffix(".exe")]
        _apply(exe, _execute(cmd))
    return {"software": key, "scope": "all_instances", "killed": killed, "not_running": missing,
            "denied": denied, "failed": failed}


def cancel_running(*, call_id: str | None = None, server: str | None = None, store: Any = None) -> dict[str, Any]:
    """Descarta de la vista una llamada en ejecucion (o todas las de un servidor / todas si no se indica nada).

    Escribe un evento `tool_cancelled` en el mismo JSONL que lee la vista; no toca el proceso real."""
    from atlasgeo_ai.core.activity_store import ActivityStore

    store = store or ActivityStore()
    payload = {k: v for k, v in (("call_id", call_id), ("server", server)) if v}
    store.append({"name": "tool_cancelled", "payload": {**payload, "reason": "usuario"},
                  "ts": datetime.now().isoformat(timespec="seconds")})
    return {"status": "ok", "cancelled": payload or "todas"}
