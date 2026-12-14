"""Logica de gee_download_export."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from atlasgeo_ai.builtin_mcps.gee.engine import ee_session, regions, transfer
from atlasgeo_ai.builtin_mcps.gee.engine.settings import MAX_DRIVE_BYTES
from atlasgeo_ai.builtin_mcps.gee.engine.transfer import _drive_q
from atlasgeo_ai.paths import DRIVE_FOLDER_MIME
from atlasgeo_ai.tools import gee_auth, gee_exports

log = logging.getLogger(__name__)


def _download_export_impl(
    task_id: str = "", name: str = "", output_dir: str = "", workspace: str = ""
) -> dict[str, Any]:
    task_id, name = (task_id or "").strip(), (name or "").strip()
    if not task_id and not name:
        return {"error": "Indica `task_id` (el de gee_export o gee.export hacia Drive) o `name` (la descripcion de la exportacion)."}
    target = regions._workspace_target("", workspace)
    out_dir = Path(output_dir) if output_dir else (target[1] / "outputs" / "gee" if target else None)
    if out_dir is None:
        return {"error": "No hay workspace donde guardar: elige uno (workspace_select) o indica `workspace`."}
    if output_dir:
        from atlasgeo_ai.workspaces.pathguard import within_workspace

        if not within_workspace(out_dir):
            return {"error": "output_dir debe estar dentro de un workspace registrado."}
    ee, err = ee_session._get_ee()
    if err:
        return {"error": err}
    desc, folder = name, ""
    try:
        if task_id:
            task = next((t for t in ee.batch.Task.list() if t.id == task_id), None)
            if task is None:
                return {"error": f"No encuentro la tarea {task_id} (¿otro proyecto o ya expiro?)."}
            st = task.status()
            gee_exports.update_state(task_id, st.get("state"), st.get("error_message"))
            if st.get("state") != "COMPLETED":
                return {
                    "error": f"La exportacion esta en estado {st.get('state')}: espera a que termine (COMPLETED).",
                    "state": st.get("state"),
                    "task_id": task_id,
                }
            desc = st.get("description") or ""
            entry = next((e for e in gee_exports.list_exports() if e.get("task_id") == task_id), {})
            if entry and not gee_exports.is_drive_export(entry):
                return {"error": f"La tarea {task_id} no fue a Drive (destino: {entry.get('target')}): no hay nada "
                                 "que bajar de Drive. Un asset se usa desde GEE; Cloud Storage, desde tu bucket."}
            folder = entry.get("folder", "")
        desc = gee_exports.export_stem(desc)
        if not desc:
            return {"error": "La exportacion no tiene descripcion: pasa `name`."}
        svc = transfer._drive_service(ee)
        q = f"trashed=false and mimeType!='{DRIVE_FOLDER_MIME}' and name contains '{_drive_q(desc)}'"
        if folder:
            fq = f"trashed=false and mimeType='{DRIVE_FOLDER_MIME}' and name='{_drive_q(folder)}'"
            ids = [f["id"] for f in svc.files().list(q=fq, fields="files(id)", pageSize=20).execute().get("files", [])]
            if ids:
                q += " and (" + " or ".join(f"'{i}' in parents" for i in ids) + ")"
        found = svc.files().list(
            q=q, fields="files(id,name,size,createdTime)", pageSize=100, orderBy="createdTime desc"
        ).execute().get("files", [])
        newest: dict[str, dict[str, Any]] = {}
        for f in found:  # varias exportaciones con el mismo nombre: la mas reciente
            n = f["name"]
            if gee_exports.is_export_file(desc, n) and n not in newest:
                newest[n] = f
        if not newest:
            where = f" (carpeta {folder})" if folder else ""
            return {
                "error": f"No hay archivos de '{desc}' en tu Google Drive{where}. "
                "Si la exportacion acaba de terminar, reintenta en un minuto."
            }
        if sum(int(f.get("size") or 0) for f in newest.values()) > MAX_DRIVE_BYTES:
            return {"error": "La exportacion supera el limite de 4 GB para bajarla por aqui: descargala desde Drive."}
        out_dir.mkdir(parents=True, exist_ok=True)
        files = []
        for fname, f in sorted(newest.items()):
            wanted = out_dir / fname
            used = transfer._drive_download(svc, f["id"], wanted) or wanted
            # Si el archivo estaba abierto en otro programa se guarda como <nombre>_2...: `note` lo dice.
            files.append({"name": fname, **transfer._saved(str(used), str(wanted))})
    except Exception as exc:  # noqa: BLE001
        log.error("gee_download_export fallo: %s", exc)
        msg = str(exc)
        if "insufficient" in msg.lower() or "403" in msg or "accessNotConfigured" in msg or "has not been used" in msg:
            return {
                "error": "Google rechazo el acceso a Drive (permiso o API de Drive desactivada en el proyecto). Vuelve a "
                "iniciar sesion con Google (`atlasgeo gee login`) aceptando el permiso de Drive y activa la API de "
                f"Google Drive en el proyecto. Detalle: {msg[:200]}"
            }
        return {"error": gee_auth._explain(msg)}
    return {
        "status": "ok",
        "task_id": task_id or None,
        "description": desc,
        "drive_folder": folder or None,
        "output_dir": str(out_dir),
        "files": files,
        "next_step": "Comprueba el resultado con gee_validate_output (pasa region=<AOI> para verificar el recorte)."
        + (" La exportacion vino en varias partes: unelas con un mosaico." if len(files) > 1 else ""),
    }
