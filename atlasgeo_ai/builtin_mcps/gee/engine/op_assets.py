"""Assets, scripts del Code Editor y estado de tareas de Earth Engine."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from atlasgeo_ai.builtin_mcps.gee.engine import ee_session
from atlasgeo_ai.builtin_mcps.gee.engine.logger import log
from atlasgeo_ai.tools import gee_assets, gee_auth, gee_exports, gee_recipes


def _list_assets_impl(parent: str = "", limit: int = 200) -> dict[str, Any]:
    ee, err = ee_session._get_ee()
    if err:
        return {"error": err}
    try:
        return gee_assets.list_assets(
            ee, gee_auth.status().get("project") or "", parent, limit
        )
    except Exception as exc:  # noqa: BLE001
        log.error(f"[gee] gee_list_assets fallo: {exc}")
        return {"error": gee_auth._explain(str(exc))}


def _upload_asset_impl(path: str, name: str, bucket: str) -> dict[str, Any]:
    from atlasgeo_ai.gateway.pathguard import within_workspace
    from atlasgeo_ai.tools import gee_asset_upload

    pth = Path(str(path or "").strip()).expanduser()
    if not pth.is_file():
        return {"error": f"No existe el archivo: {pth}"}
    if not within_workspace(pth):
        return {"error": "El archivo debe estar dentro de un workspace registrado."}
    ee, err = ee_session._get_ee()
    if err:
        return {"error": err}
    return gee_asset_upload.upload_asset(
        ee, gee_auth.status().get("project") or "", str(pth), name, bucket
    )


def _scripts_remote_impl(op: str, path: str, code: str, repo: str, overwrite: bool, script_id: str = "") -> dict[str, Any]:
    from atlasgeo_ai.tools import gee_scripts_repo

    if op == "push" and str(script_id or "").strip():
        if str(code or "").strip():
            return {"error": "pasa `code` o `script_id`, no los dos."}
        try:
            saved = gee_recipes.load_saved_code(script_id, "js")
        except ValueError as exc:
            return {"error": str(exc)}
        if saved["lang"] != "js":
            return {"error": f"'{saved['name']}' es Python: el Code Editor solo admite JavaScript. Escribelo en JavaScript con gee_run_code(lang='js')."}
        code, path = saved["code"], path or saved["name"]

    ee, err = ee_session._get_ee()
    if err:
        return {"error": err}
    try:
        if op == "list":
            return gee_scripts_repo.list_scripts(ee, repo)
        if op == "read":
            return gee_scripts_repo.read_script(ee, path, repo)
        return gee_scripts_repo.push_script(ee, path, code, repo, overwrite)
    except ValueError as exc:
        return {"error": str(exc)}


def _delete_asset_impl(asset_id: str) -> dict[str, Any]:
    from atlasgeo_ai.tools import gee_asset_upload

    ee, err = ee_session._get_ee()
    if err:
        return {"error": err}
    return gee_asset_upload.delete_asset(ee, gee_auth.status().get("project") or "", asset_id)


def _task_status_impl(task_id: str = "") -> dict[str, Any]:
    ee, err = ee_session._get_ee()
    if err:
        return {"error": err}
    if not (task_id or "").strip():  # sin id: las ultimas exportaciones del proyecto
        try:
            gee_exports.refresh(ee)
            rows = []
            for t in ee.batch.Task.list()[:10]:
                s = t.status()
                rows.append({"task_id": t.id, "state": s.get("state"), "description": s.get("description"),
                             "error": s.get("error_message")})
            return {"tasks": rows}
        except Exception as exc:  # noqa: BLE001
            return {"error": gee_auth._explain(str(exc))}
    try:
        info = next((t for t in ee.batch.Task.list() if t.id == task_id), None)
        if info is None:
            return {
                "error": f"No encuentro la tarea {task_id} (¿otro proyecto o ya expiró?)."
            }
        st = info.status()
    except Exception as exc:  # noqa: BLE001
        return {"error": gee_auth._explain(str(exc))}
    state = st.get("state")
    gee_exports.update_state(task_id, state, st.get("error_message"))
    out: dict[str, Any] = {
        "task_id": task_id,
        "state": state,
        "description": st.get("description"),
    }
    if state == "COMPLETED":
        out["next_step"] = (
            "El archivo ya esta en tu Google Drive (carpeta indicada al exportar). gee_download_export(task_id) lo baja al workspace."
        )
    elif state in ("FAILED", "CANCELLED"):
        out["error"] = st.get("error_message") or f"La tarea termino en {state}."
    return out
