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
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from atlasgeo_ai.paths import gee_runtime_dir
from atlasgeo_ai.tools.config_store import atomic_write_text

log = logging.getLogger(__name__)

TERMINAL = {"COMPLETED", "FAILED", "CANCELLED"}
MAX_KEPT = 50
_ES = {
    "READY": "En cola", "RUNNING": "Exportando", "COMPLETED": "Completada", "FAILED": "Falló",
    "CANCELLED": "Cancelada", "CANCEL_REQUESTED": "Cancelando", "UNSUBMITTED": "Sin enviar",
}


def store_path() -> Path:
    return gee_runtime_dir() / "exports.json"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _load() -> list[dict[str, Any]]:
    try:
        data = json.loads(store_path().read_text(encoding="utf-8"))
        return [e for e in data if isinstance(e, dict) and e.get("task_id")] if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def _save(items: list[dict[str, Any]]) -> None:
    try:
        atomic_write_text(store_path(), json.dumps(items[-MAX_KEPT:], ensure_ascii=False, indent=1, default=str))
    except OSError:
        pass   # el registro es una ayuda: sin el, la tarea sigue en Earth Engine


def record(task_id: str, description: str = "", folder: str = "", **extra: Any) -> None:
    """Registra una exportacion recien iniciada (estado inicial READY). Nunca lanza."""
    try:
        items = [e for e in _load() if e["task_id"] != task_id]
        items.append({"task_id": task_id, "description": description, "folder": folder, "state": "READY",
                      "started_at": _now(), "updated_at": _now(), "error": None, **extra})
        _save(items)
    except Exception:  # noqa: BLE001 - el registro nunca rompe una exportacion
        log.debug("el registro nunca rompe una exportacion", exc_info=True)


KINDS = {"export": "Exportación", "asset": "Subida de asset", "script": "Script al Code Editor"}

# Archivos que deja una exportacion de GEE en Drive: GeoTIFF (partido en teselas `<nombre>-0000...` si es grande),
# tablas y las piezas de un shapefile. Unica regla para bajar (gee_download_export) y para limpiar el registro.
EXPORT_FILE_EXTS = (".tif", ".tiff", ".csv", ".geojson", ".json", ".kml", ".kmz", ".shp", ".shx", ".dbf", ".prj",
                    ".cpg", ".tfrecord", ".gz")


def export_stem(description: str) -> str:
    """Descripcion de la tarea sin extension (`ndvi.tif` -> `ndvi`)."""
    d = str(description or "")
    low = d.lower()
    ext = next((e for e in EXPORT_FILE_EXTS if low.endswith(e)), "")
    return d[: len(d) - len(ext)] if ext else d


def is_export_file(stem: str, filename: str) -> bool:
    """True si `filename` es un archivo de la exportacion `stem` (`stem.ext` o `stem-<tesela>.ext`)."""
    low = filename.lower()
    if not stem or not low.endswith(EXPORT_FILE_EXTS):
        return False
    return filename.startswith(f"{stem}.") or filename.startswith(f"{stem}-")


def is_drive_export(entry: dict[str, Any]) -> bool:
    """Exportacion que vive en Drive (las anteriores a gee_export no guardaban `target`: eran todas a Drive)."""
    return (entry.get("kind") or "export") == "export" and entry.get("target", "drive") == "drive"


def note(kind: str, description: str, target: str = "", error: str | None = None) -> None:
    """Deja en el registro una accion que ya termino (p. ej. un script subido al Code Editor). Nunca lanza."""
    import uuid

    tid = f"{kind}-{uuid.uuid4().hex[:8]}"
    record(tid, description, "", kind=kind, target=target)
    update_state(tid, "FAILED" if error else "COMPLETED", error)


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
        out.append({**e, "kind": e.get("kind") or "export", "kind_label": KINDS.get(e.get("kind") or "export", "Tarea"),
                    "label": _ES.get(e.get("state"), str(e.get("state") or "?")),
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


def _drive_export_names(ee: Any) -> set[str]:
    """Nombres de los archivos de exportacion que siguen en Drive (sin papelera), con la sesion de Earth Engine."""
    from googleapiclient.discovery import build

    svc = build("drive", "v3", credentials=ee.data.get_persistent_credentials(), cache_discovery=False)
    by_ext = " or ".join(f"name contains '{e}'" for e in EXPORT_FILE_EXTS)
    names: set[str] = set()
    token = None
    while True:
        res = svc.files().list(q=f"trashed=false and ({by_ext})", fields="nextPageToken,files(name)",
                               pageSize=1000, pageToken=token).execute()
        names.update(f["name"] for f in res.get("files", []))
        token = res.get("nextPageToken")
        if not token:
            return names


def sync_drive(ee: Any, grace_s: float = 180.0) -> int:
    """Quita del registro las exportaciones COMPLETED cuyo archivo ya no esta en Drive (borrado o en papelera).

    Devuelve cuantas quito. Si Drive no responde lanza la excepcion y no toca nada. Las terminadas hace menos de
    `grace_s` se respetan: Drive puede tardar en mostrar el archivo recien exportado."""
    names = _drive_export_names(ee)
    now = datetime.now(timezone.utc)

    def alive(e: dict[str, Any]) -> bool:
        if e.get("state") != "COMPLETED":
            return True
        try:
            if (now - datetime.fromisoformat(e["updated_at"])).total_seconds() < grace_s:
                return True
        except (KeyError, ValueError):
            pass
        if not is_drive_export(e):          # assets, Cloud Storage, subidas y scripts: no viven en Drive
            return True
        stem = export_stem(e.get("description") or "")
        return not stem or any(is_export_file(stem, n) for n in names)

    items = _load()
    kept = [e for e in items if alive(e)]
    if len(kept) != len(items):
        _save(kept)
    return len(items) - len(kept)


def refresh(ee: Any) -> None:
    """Actualiza el estado de las tareas activas con UNA llamada a Earth Engine."""
    pending = {e["task_id"] for e in _load() if e.get("state") not in TERMINAL}
    if not pending:
        _delete_finished_staging(ee)
        return
    seen: set[str] = set()
    for t in ee.batch.Task.list():
        if t.id in pending:
            st = t.status()
            update_state(t.id, st.get("state"), st.get("error_message"))
            seen.add(t.id)
    for tid in pending - seen:
        update_state(tid, "FAILED", "Earth Engine ya no conoce la tarea (¿otro proyecto o expiró?).")
    _delete_finished_staging(ee)


def _delete_finished_staging(ee: Any) -> None:
    """Las subidas de GeoTIFF dejan una copia en el bucket del usuario: al terminar la ingestion (bien o mal) se borra."""
    items = _load()
    changed = False
    for e in items:
        if e.get("gcs") and e.get("state") in TERMINAL and not e.get("gcs_deleted"):
            try:
                from atlasgeo_ai.tools.gee_asset_upload import delete_staged

                e["gcs_deleted"] = delete_staged(ee, str(e.get("project") or ""), str(e["gcs"]))
                changed = True
            except Exception:  # noqa: BLE001 - sin permiso o sin red: se reintenta en el siguiente refresco
                logging.getLogger(__name__).debug("no se pudo borrar %s", e["gcs"], exc_info=True)
    if changed:
        _save(items)
