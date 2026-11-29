# ==============================================================================
# SCRIPT_ID: workflow_live
# DESCRIPTION: Sesion compartida de edicion MCP/WebUI para mostrar recetas de AtlasGeo mientras el LLM las arma.
# INPUTS: {"name": "str alias de receta", "recipe": "dict snapshot de receta"}
# OUTPUTS: {"session": "snapshot versionado visible para la WebUI"}
# DEPENDENCIES: [tools.workflows, tools.config_store]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import json
import time
import uuid
from pathlib import Path
from typing import Any

from atlasgeo_ai.paths import workflows_dir
from atlasgeo_ai.tools.config_store import atomic_write_text, file_lock
from atlasgeo_ai.tools import workflows


def _path() -> Path:
    return workflows_dir() / "editor_live.json"


def _read_unlocked(path: Path) -> dict[str, Any] | None:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def current() -> dict[str, Any] | None:
    path = _path()
    if not path.parent.is_dir():
        return None
    with file_lock(path):
        return _read_unlocked(path)


def begin(name: str, recipe: dict[str, Any] | None = None) -> dict[str, Any]:
    name = (name or "").strip()
    if not name:
        return {"error": "Indica el nombre del workflow para abrir la sesion visual."}
    if workflows.folder() is None:
        return {"error": workflows.NO_FOLDER}
    path = _path()
    if not path.parent.is_dir():
        return {"error": "No existe la carpeta runtime de workflows; configúrala desde AtlasGeo antes de editar."}
    state = {"session_id": uuid.uuid4().hex[:16], "name": name, "recipe": recipe or {"steps": []},
             "revision": 1, "status": "editing", "updated_at": time.time()}
    with file_lock(path):
        atomic_write_text(path, json.dumps(state, ensure_ascii=False))
    return state


def update(session_id: str, recipe: dict[str, Any], problems: list[str] | None = None) -> dict[str, Any]:
    path = _path()
    if not path.parent.is_dir():
        return {"error": "No existe la carpeta runtime de workflows."}
    if not isinstance(recipe, dict):
        return {"error": "recipe debe ser un objeto."}
    with file_lock(path):
        state = _read_unlocked(path)
        if not state or state.get("session_id") != session_id:
            return {"error": "La sesión visual no existe o ya fue reemplazada; inicia otra con action=begin."}
        if state.get("status") != "editing":
            return {"error": "La sesión visual ya terminó; inicia otra con action=begin."}
        state = {**state, "recipe": recipe, "problems": problems or [], "revision": int(state.get("revision", 0)) + 1,
                 "updated_at": time.time()}
        atomic_write_text(path, json.dumps(state, ensure_ascii=False))
    return state


def set_status(session_id: str, status: str, result: dict[str, Any] | None = None) -> dict[str, Any]:
    path = _path()
    if not path.parent.is_dir():
        return {"error": "No existe la carpeta runtime de workflows."}
    with file_lock(path):
        state = _read_unlocked(path)
        if not state or state.get("session_id") != session_id:
            return {"error": "La sesión visual no existe o ya fue reemplazada."}
        state = {**state, "status": status, "revision": int(state.get("revision", 0)) + 1,
                 "updated_at": time.time()}
        if result is not None:
            state["result"] = result
        atomic_write_text(path, json.dumps(state, ensure_ascii=False))
    return state


def finish_for(name: str) -> dict[str, Any] | None:
    """Cierra la sesion visual de la receta `name` (el usuario la guardo desde el editor): su borrador ya no vuelve
    a cargarse ni el LLM puede seguir actualizandolo."""
    state = current()
    if not state or state.get("name") != name or state.get("status") == "finished":
        return None
    return set_status(state["session_id"], "finished")


# ------------------------------------------------------------------ lo que el editor tiene abierto
EDITOR_STALE_S = 30            # el editor lo publica cada pocos segundos: si no, esta cerrado


def _editor_path() -> Path:
    return workflows_dir() / "editor_open.json"


def publish_editor(name: str, recipe: dict[str, Any], dirty: bool, stamp: str = "") -> dict[str, Any]:
    """El editor publica la receta abierta (con sus cambios sin guardar) para que el LLM la edite en vivo."""
    path = _editor_path()
    if not path.parent.is_dir():
        return {"error": "No existe la carpeta runtime de workflows."}
    state = {"name": name, "recipe": recipe if isinstance(recipe, dict) else {}, "dirty": bool(dirty),
             "stamp": stamp, "updated_at": time.time()}
    with file_lock(path):
        atomic_write_text(path, json.dumps(state, ensure_ascii=False))
    return state


def editor_open() -> dict[str, Any] | None:
    """Receta abierta en el editor (None si no hay editor abierto)."""
    path = _editor_path()
    if not path.parent.is_dir():
        return None
    with file_lock(path):
        state = _read_unlocked(path)
    if not state or time.time() - float(state.get("updated_at") or 0) > EDITOR_STALE_S:
        return None
    return state
