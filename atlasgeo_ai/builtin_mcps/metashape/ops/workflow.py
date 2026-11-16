"""Adaptador de workflows de Metashape: valida el Batch Process contra lo que ya tiene el proyecto y lo ejecuta como
job fase por fase (con retomar desde un paso). La receta se usa TAL CUAL: sus parametros no se cambian."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from atlasgeo_ai.builtin_mcps.metashape.atlasgeo_metashape import batch
from atlasgeo_ai.builtin_mcps.metashape.ops.common import TIMEOUT_INFO_S, job_root, where, workspace_fotogrametria
from atlasgeo_ai.builtin_mcps.metashape.session import jobs, manager
from atlasgeo_ai.tools import workflows


def _resolve(workflow: str) -> dict[str, Any]:
    """Alias registrado (Workflows) o ruta a un .xml de Batch Process."""
    data = workflows.steps(workflow)
    if not data.get("error"):
        if data["software"] != "metashape":
            return {"error": f"'{workflow}' es un workflow de {data['software']}, no de Metashape: usa workflow_run."}
        return {"nombre": workflow, "version": data.get("version"), "pasos": data.get("pasos") or [],
                "guarda_proyecto": data.get("guarda_proyecto", True), "registrado": True}
    path = Path(workflow)
    if path.is_file() and workflows.workflow_software(path) == "metashape":
        parsed = workflows.read_steps(path, "metashape")
        return {"nombre": path.stem, "version": None, "pasos": parsed.get("pasos") or [],
                "guarda_proyecto": parsed.get("guarda_proyecto", True), "registrado": False}
    return {"error": f"'{workflow}' no es un workflow registrado ni un .xml de Batch Process (ver workflow_list)."}


def _project_state(project: str | None, chunk: Any, dest: str) -> tuple[set[str], str | None]:
    info = manager.call("project_info", {}, project=project, chunk=chunk, target=dest, timeout=TIMEOUT_INFO_S)
    if "error" in info:
        return set(), info["error"]
    chunks = info.get("chunks") or []
    active = next((c for c in chunks if c["label"] == info.get("active_chunk")), chunks[0] if chunks else {})
    return batch.project_state(active), info.get("project")


def run_impl(workflow: str, project: str | None, chunk: Any, desde_paso: int, target: str, solo_validar: bool,
             forzar: bool, reporte: bool, calibracion_fija: bool = False) -> dict[str, Any]:
    wf = _resolve(workflow)
    if "error" in wf:
        return wf
    if not wf["pasos"]:
        return {"error": f"El workflow '{wf['nombre']}' no tiene pasos."}
    if not 1 <= desde_paso <= len(wf["pasos"]):
        return {"error": f"desde_paso debe estar entre 1 y {len(wf['pasos'])}."}
    dest, err = where(target, project)
    if err:
        return err
    state, opened = _project_state(project, chunk, dest)
    if opened is None and not project:
        return {"error": "El proyecto de tu ventana no esta guardado: guardalo (.psx) para que el workflow pueda "
                         "guardar tras cada paso y retomarse."}
    # Al retomar, lo que generaron los pasos ya terminados cuenta como existente.
    for s in wf["pasos"][:desde_paso - 1]:
        state |= set(batch.RULES.get(s["paso"], ((), ()))[1])
    validacion = batch.validate(wf["pasos"][desde_paso - 1:], state)
    for s in validacion["pasos"]:
        s["n"] += desde_paso - 1
    if solo_validar:
        return {"workflow": wf["nombre"], "estado_inicial": sorted(state), **validacion}
    if not validacion["valido"] and not forzar:
        return {"error": f"El workflow '{wf['nombre']}' tiene {validacion['errores']} paso(s) que fallarian: corrige "
                         "el .xml (o repite con forzar=true si sabes que el proyecto ya tiene lo necesario).",
                "validacion": validacion}
    calibracion_fija = calibracion_fija or workspace_fotogrametria(project, opened)["calibracion_fija"]
    params = {"pasos": wf["pasos"], "desde": desde_paso, "workflow": wf["nombre"], "version": wf["version"],
              "guarda_proyecto": wf["guarda_proyecto"], "reporte": reporte, "calibracion_fija": calibracion_fija}
    extra = {"workflow": wf["nombre"], "project": opened or project} if wf["registrado"] else None
    res = jobs.start("batch", params, job_root(project, dest), project=project, chunk=chunk, target=dest,
                     label=wf["nombre"], extra=extra)
    if "job_id" in res:
        res.update(workflow=wf["nombre"], pasos=[s["paso"] for s in wf["pasos"]], desde_paso=desde_paso,
                   avisos=[m for s in validacion["pasos"] for m in s["mensajes"] if s["estado"] == "aviso"],
                   vigilante="job_watch(job_id) devuelve el comando del vigilante si esta activado en el workspace.")
    return res
