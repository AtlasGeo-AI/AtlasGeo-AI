"""Assets, scripts del Code Editor y estado de tareas de Earth Engine."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from atlasgeo_ai.builtin_mcps.gee.engine import ee_session
from atlasgeo_ai.builtin_mcps.gee.engine.logger import log
from atlasgeo_ai.tools import gee_assets, gee_auth, gee_exports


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


def _scripts_remote_impl(op: str, ref: str = "", code: str = "", target: str = "", overwrite: bool = False,
                         tool: bool = False) -> dict[str, Any]:
    """Repositorios del Code Editor: browse | push | move | delete (tools/gee_scripts_repo.py)."""
    from atlasgeo_ai.tools import gee_scripts_repo

    ee, err = ee_session._get_ee()
    if err:
        return {"error": err}
    if op == "browse":
        return gee_scripts_repo.browse(ee, ref)
    if op == "push":
        return gee_scripts_repo.push_script(ee, ref, code, overwrite, tool)
    if op == "move":
        return gee_scripts_repo.move_script(ee, ref, target, overwrite, tool)
    return gee_scripts_repo.delete_script(ee, ref)


def _follow_impl(repo: str, write: bool = False, unfollow: bool = False) -> dict[str, Any]:
    """Registra (con su modo) o quita un repositorio compartido; al registrarlo lo rastrea en el acto, asi sus scripts
    quedan en el cerebro sin esperar la revision periodica."""
    from atlasgeo_ai.tools import gee_scripts_repo, gee_tracker

    if unfollow:
        return gee_scripts_repo.unfollow_repo(repo)
    ee, err = ee_session._get_ee()
    if err:
        return {"error": err}
    out = gee_scripts_repo.follow_repo(ee, repo, write)
    if not out.get("error"):
        out["tracked"] = gee_tracker.track(ee, force=True)
    return out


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
