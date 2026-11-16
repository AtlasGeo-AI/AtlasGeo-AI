# ==============================================================================
# SCRIPT_ID: confirmaciones
# DESCRIPTION: Politica "pedir confirmacion" de la automatizacion por workspace. Cuando un workflow falla en un
#   workspace con errores=confirmar, el LLM PROPONE el arreglo (texto + argumentos del reintento) y la propuesta
#   queda `esperando_confirmacion` hasta que el usuario la aprueba o rechaza (WebUI, CLI o chat). Mientras tanto
#   `workflow_run` no relanza ese workflow. Se guarda en `<workspace>/.atlasgeo/confirmaciones.json`.
# INPUTS: {"workspace": "str", "workflow": "str alias", "propuesta": "str", "reintento": "dict args de workflow_run"}
# OUTPUTS: {"dict": "confirmacion con su estado"}
# DEPENDENCIES: [tools.automatizacion, tools.workflows, tools.config_store]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import json
import time
import uuid
from pathlib import Path
from typing import Any

from atlasgeo_ai.tools.config_store import atomic_write_text, file_lock

FILE = "confirmaciones.json"
ESPERANDO = "esperando_confirmacion"
APROBADA, RECHAZADA, EJECUTADA = "aprobada", "rechazada", "ejecutada"
FAILED_STATES = ("error", "stalled")
RETRY_KEYS = ("project", "desde_paso", "target", "forzar", "parametros", "herramienta", "output_dir")


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def _root(workspace: str) -> Path:
    from atlasgeo_ai.tools import automatizacion

    return automatizacion.settings_path(workspace).parent


def _path(workspace: str) -> Path:
    return _root(workspace) / FILE


def _load(workspace: str) -> dict[str, Any]:
    try:
        data = json.loads(_path(workspace).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"items": {}}
    return data if isinstance(data, dict) and isinstance(data.get("items"), dict) else {"items": {}}


def _save(workspace: str, data: dict[str, Any]) -> None:
    atomic_write_text(_path(workspace), json.dumps(data, ensure_ascii=False, indent=2))


def policy(workspace: str | None) -> str:
    from atlasgeo_ai.tools import automatizacion

    if not workspace:
        return automatizacion.DEFAULTS["errores"]
    try:
        return automatizacion.get(workspace)["errores"]
    except KeyError:
        return automatizacion.DEFAULTS["errores"]


def proponer(workspace: str, workflow: str, propuesta: str, reintento: dict[str, Any] | None = None) -> dict[str, Any]:
    """El LLM deja su propuesta de arreglo tras un fallo; reemplaza a la que hubiera abierta para ese workflow."""
    from atlasgeo_ai.tools import workflows

    propuesta = (propuesta or "").strip()
    if not propuesta:
        return {"error": "propuesta vacia: explica al usuario que fallo y que vas a cambiar."}
    if workflows.info(workflow).get("estado") == "no_registrado":
        return {"error": f"No hay un workflow llamado '{workflow}' (workflow_list)."}
    run = workflows.last_run(workflow) or {}
    retry = {k: v for k, v in (reintento or {}).items() if k in RETRY_KEYS}
    try:
        path = _path(workspace)
    except KeyError as exc:
        return {"error": str(exc)}
    with file_lock(path):
        data = _load(workspace)
        for item in data["items"].values():
            if item["workflow"] == workflow and item["estado"] == ESPERANDO:
                item.update(estado=RECHAZADA, decidida_en=_now(), decidida_por="reemplazada")
        cid = uuid.uuid4().hex[:8]
        data["items"][cid] = {"id": cid, "workspace": workspace, "workflow": workflow, "estado": ESPERANDO,
                              "job_id": run.get("job_id"), "fallo": run.get("error"),
                              "paso_fallido": run.get("paso_fallido"), "propuesta": propuesta[:2000],
                              "reintento": retry, "creada": _now()}
        _save(workspace, data)
    return data["items"][cid]


def decidir(workspace: str, cid: str, aprobar: bool, por: str = "usuario") -> dict[str, Any]:
    try:
        path = _path(workspace)
    except KeyError as exc:
        return {"error": str(exc)}
    with file_lock(path):
        data = _load(workspace)
        item = data["items"].get(cid)
        if item is None:
            return {"error": f"No hay una confirmacion '{cid}' en el workspace {workspace}."}
        if item["estado"] != ESPERANDO:
            return {"error": f"La confirmacion {cid} ya esta {item['estado']}."}
        item.update(estado=APROBADA if aprobar else RECHAZADA, decidida_en=_now(), decidida_por=por)
        _save(workspace, data)
    return item


def get(workspace: str, cid: str) -> dict[str, Any] | None:
    try:
        return _load(workspace)["items"].get(cid)
    except KeyError:
        return None


def listing(workspace: str | None = None, estado: str | None = ESPERANDO) -> list[dict[str, Any]]:
    """Confirmaciones (por defecto las que esperan al usuario) de un workspace o de todos."""
    from atlasgeo_ai.gateway import workspace as ws_mod

    names = [workspace] if workspace else list(ws_mod.list_workspaces())
    out = []
    for name in names:
        try:
            items = _load(name)["items"].values()
        except KeyError:
            continue
        out += [dict(i) for i in items if estado is None or i.get("estado") == estado]
    return sorted(out, key=lambda i: i.get("creada", ""), reverse=True)


def gate(workspace: str | None, workflow: str) -> dict[str, Any]:
    """Puede relanzarse `workflow`? Con errores=confirmar y la ultima corrida fallida, solo con una propuesta
    APROBADA posterior a ese fallo. Devuelve {"permitido": bool, "confirmacion": id|None, "error": str}."""
    from atlasgeo_ai.tools import workflows

    if not workspace or policy(workspace) != "confirmar":
        return {"permitido": True, "confirmacion": None}
    run = workflows.last_run(workflow) or {}
    if run.get("estado") not in FAILED_STATES:
        return {"permitido": True, "confirmacion": None}
    items = [i for i in listing(workspace, None) if i["workflow"] == workflow and i.get("job_id") == run.get("job_id")]
    approved = next((i for i in items if i["estado"] == APROBADA), None)
    if approved:
        return {"permitido": True, "confirmacion": approved["id"], "reintento": approved.get("reintento") or {}}
    waiting = next((i for i in items if i["estado"] == ESPERANDO), None)
    if waiting:
        return {"permitido": False, "confirmacion": waiting["id"],
                "error": f"La propuesta {waiting['id']} espera la decision del usuario (WebUI > Workspaces > "
                         "Confirmaciones, o en el chat). No relances el workflow hasta que la apruebe."}
    return {"permitido": False, "confirmacion": None,
            "error": (f"El workflow '{workflow}' fallo ({run.get('error') or run.get('estado')}) y este workspace pide "
                      "confirmacion: explica el error, deja tu arreglo con job_confirmation(accion='proponer', ...) y "
                      "espera a que el usuario lo apruebe.")}


def mark_executed(workspace: str, cid: str, job_id: str | None) -> None:
    try:
        path = _path(workspace)
    except KeyError:
        return
    with file_lock(path):
        data = _load(workspace)
        item = data["items"].get(cid)
        if item and item["estado"] == APROBADA:
            item.update(estado=EJECUTADA, ejecutada_en=_now(), job_reintento=job_id)
            _save(workspace, data)


def wait(workspace: str, cid: str, interval: float = 5.0, max_s: float | None = None) -> dict[str, Any]:
    """Espera (sin LLM) a que el usuario decida; devuelve la confirmacion decidida."""
    t0 = time.time()
    while True:
        item = get(workspace, cid)
        if item is None:
            return {"error": f"No hay una confirmacion '{cid}' en el workspace {workspace}."}
        if item["estado"] != ESPERANDO:
            return item
        if max_s is not None and time.time() - t0 > max_s:
            return {**item, "sigue_esperando": True}
        time.sleep(interval)
