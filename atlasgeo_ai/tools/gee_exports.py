# ==============================================================================
# SCRIPT_ID: tools_gee_exports
# DESCRIPTION: Registro local de las exportaciones de Google Earth Engine a Drive (tareas que siguen corriendo en
#   Google cuando el LLM ya termino) y su estado. El MCP de GEE registra cada tarea al iniciarla; la WebUI y
#   `gee_task_status` la consultan a Earth Engine (una sola llamada Task.list) y guardan el estado. Solo guarda
#   metadatos (id, descripcion, carpeta, estado); nunca resultados ni credenciales.
# INPUTS: {"task_id": "str", "description": "str", "folder": "str"}
# OUTPUTS: {"exports": "list[dict] con state, elapsed_s, error"}
# DEPENDENCIES: [earthengine-api (solo al refrescar)]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from atlasgeo_ai.paths import user_home

TERMINAL = {"COMPLETED", "FAILED", "CANCELLED"}
MAX_KEPT = 50
_ES = {
    "READY": "En cola", "RUNNING": "Exportando", "COMPLETED": "Completada", "FAILED": "Falló",
    "CANCELLED": "Cancelada", "CANCEL_REQUESTED": "Cancelando", "UNSUBMITTED": "Sin enviar",
}


def store_path() -> Path:
    return user_home() / "gee_exports.json"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _load() -> list[dict[str, Any]]:
    try:
        data = json.loads(store_path().read_text(encoding="utf-8"))
        return [e for e in data if isinstance(e, dict) and e.get("task_id")] if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def _save(items: list[dict[str, Any]]) -> None:
    p = store_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(p.parent), suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(items[-MAX_KEPT:], fh, ensure_ascii=False, indent=1)
        os.replace(tmp, p)
    except OSError:
        try:
            os.unlink(tmp)
        except OSError:
            pass


def record(task_id: str, description: str = "", folder: str = "", **extra: Any) -> None:
    """Registra una exportacion recien iniciada (estado inicial READY). Nunca lanza."""
    try:
        items = [e for e in _load() if e["task_id"] != task_id]
        items.append({"task_id": task_id, "description": description, "folder": folder, "state": "READY",
                      "started_at": _now(), "updated_at": _now(), "error": None, **extra})
        _save(items)
    except Exception:  # noqa: BLE001 - el registro nunca rompe una exportacion
        pass


def update_state(task_id: str, state: str | None, error: str | None = None) -> None:
    """Guarda el estado visto en Earth Engine (si la tarea no estaba registrada, no hace nada)."""
    if not state:
        return
    items = _load()
    for e in items:
        if e["task_id"] == task_id and (e.get("state") != state or e.get("error") != error):
            e.update(state=state, error=error, updated_at=_now())
            _save(items)
            return


def _elapsed(e: dict[str, Any]) -> float | None:
    try:
        a = datetime.fromisoformat(e["started_at"])
        b = datetime.fromisoformat(e["updated_at"]) if e.get("state") in TERMINAL else datetime.now(timezone.utc)
        return round(max((b - a).total_seconds(), 0.0), 0)
    except (KeyError, ValueError):
        return None


def list_exports() -> list[dict[str, Any]]:
    """Exportaciones registradas, la mas reciente primero, con etiqueta en espanol y tiempo transcurrido."""
    out = []
    for e in reversed(_load()):
        out.append({**e, "label": _ES.get(e.get("state"), str(e.get("state") or "?")),
                    "active": e.get("state") not in TERMINAL, "elapsed_s": _elapsed(e)})
    return out


def init_ee() -> tuple[Any, str | None]:
    """Earth Engine inicializado con la sesion/proyecto de AtlasGeo, o (None, mensaje)."""
    from atlasgeo_ai.tools import gee_auth

    st = gee_auth.status()
    if not st.get("installed"):
        return None, "Falta earthengine-api."
    if not st.get("logged_in") or not st.get("project"):
        return None, "Conecta Google Earth Engine y elige el proyecto en esta vista."
    try:
        import ee  # type: ignore

        ee.Initialize(project=st["project"])
        return ee, None
    except Exception as exc:  # noqa: BLE001
        return None, gee_auth._explain(str(exc))


def refresh(ee: Any) -> None:
    """Actualiza el estado de las tareas activas con UNA llamada a Earth Engine."""
    pending = {e["task_id"] for e in _load() if e.get("state") not in TERMINAL}
    if not pending:
        return
    seen: set[str] = set()
    for t in ee.batch.Task.list():
        if t.id in pending:
            st = t.status()
            update_state(t.id, st.get("state"), st.get("error_message"))
            seen.add(t.id)
    for tid in pending - seen:
        update_state(tid, "FAILED", "Earth Engine ya no conoce la tarea (¿otro proyecto o expiró?).")
