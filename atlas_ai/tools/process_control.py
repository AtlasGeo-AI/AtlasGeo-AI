# ==============================================================================
# SCRIPT_ID: tools_process_control
# DESCRIPTION: Control de procesos atascados desde la WebUI: descartar una llamada
#   "en ejecucion" que nunca cerro (evento tool_cancelled) y matar el programa
#   asociado (ENVI/IDL, QGIS, Metashape, ArcGIS Pro). Solo nombres de proceso de una
#   lista cerrada; nunca recibe comandos ni rutas del cliente.
# INPUTS: {"software": "envi|qgis|metashape|arcgispro"}
# OUTPUTS: {"killed": "list[str]", "not_running": "list[str]"}
# DEPENDENCIES: [stdlib, atlas_ai.core.activity_store]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import subprocess
import sys
from datetime import datetime
from typing import Any, Callable

# Lista cerrada: software -> ejecutables que se pueden terminar.
KILLABLE: dict[str, tuple[str, ...]] = {
    "envi": ("envi.exe", "envi_idl.exe", "idl.exe", "idl_opserver.exe"),
    "qgis": ("qgis-bin.exe", "qgis-ltr-bin.exe", "qgis-bin-ltr.exe"),
    "metashape": ("metashape.exe",),
    "arcgispro": ("ArcGISPro.exe",),
}


def kill_software(name: str, *, run: Callable[..., Any] = subprocess.run) -> dict[str, Any]:
    """Termina (con sus hijos) los procesos del software indicado. `name` debe estar en KILLABLE."""
    key = (name or "").strip().lower()
    if key not in KILLABLE:
        return {"error": f"software no permitido: {name!r} (permitidos: {', '.join(sorted(KILLABLE))})"}
    killed: list[str] = []
    missing: list[str] = []
    for exe in KILLABLE[key]:
        if sys.platform.startswith("win"):
            cmd = ["taskkill", "/F", "/T", "/IM", exe]
        else:
            cmd = ["pkill", "-f", exe.removesuffix(".exe")]
        try:
            res = run(cmd, capture_output=True, text=True, timeout=20)
            ok = getattr(res, "returncode", 1) == 0
        except Exception:  # noqa: BLE001 - sin permisos o sin la utilidad: se informa, no se rompe
            ok = False
        (killed if ok else missing).append(exe)
    return {"software": key, "killed": killed, "not_running": missing}


def cancel_running(*, call_id: str | None = None, server: str | None = None, store: Any = None) -> dict[str, Any]:
    """Descarta de la vista una llamada en ejecucion (o todas las de un servidor / todas si no se indica nada).

    Escribe un evento `tool_cancelled` en el mismo JSONL que lee la vista; no toca el proceso real."""
    from atlas_ai.core.activity_store import ActivityStore

    store = store or ActivityStore()
    payload = {k: v for k, v in (("call_id", call_id), ("server", server)) if v}
    store.append({"name": "tool_cancelled", "payload": {**payload, "reason": "usuario"},
                  "ts": datetime.now().isoformat(timespec="seconds")})
    return {"status": "ok", "cancelled": payload or "todas"}
