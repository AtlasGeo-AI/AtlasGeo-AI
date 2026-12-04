# ==============================================================================
# SCRIPT_ID: colab_settings
# DESCRIPTION: Rutas y ajustes de Colab: en el perfil del usuario (~/.atlasgeo/colab/) el proyecto de cuota, los
#   minutos de inactividad antes de apagar la VM y si el LLM puede pedir GPU/TPU (escritura atomica); en la maquina la
#   carpeta de trabajo; en el workspace donde caen los productos bajados y los cuadernos.
# INPUTS: {"changes": "quota_project | idle_minutes | llm_accelerators | account | login_started"}
# OUTPUTS: {"dict": "ajustes con sus valores por defecto"}
# DEPENDENCIES: [stdlib]
# EPSG_TARGET: n/a
# ==============================================================================
"""Ajustes de Colab y carpetas de trabajo (estado de la sesion, ejecuciones)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from atlasgeo_ai.builtin_mcps.colab.engine.errors import ColabError
from atlasgeo_ai.paths import user_home
from atlasgeo_ai.tools import gee_auth
from atlasgeo_ai.tools.config_store import atomic_write_text

DEFAULT_IDLE_MINUTES = 30
IDLE_MINUTES_RANGE = (5, 720)
DEFAULTS: dict[str, Any] = {
    "quota_project": "",            # vacio: el proyecto de Earth Engine del usuario
    "idle_minutes": DEFAULT_IDLE_MINUTES,
    "llm_accelerators": False,      # el LLM solo usa CPU salvo que el usuario lo permita
}
EDITABLE = ("quota_project", "idle_minutes", "llm_accelerators")

REMOTE_ROOT = "/content"                        # raiz de archivos de una maquina de Colab
WORKDIR = f"{REMOTE_ROOT}/atlasgeo"             # carpeta de trabajo del kernel (entradas y productos)
DOWNLOAD_SUBDIR = ("outputs", "colab")          # destino en el workspace de lo que se baja de la maquina
NOTEBOOK_SUBDIR = ("notebooks",)                # destino en el workspace de los cuadernos .ipynb
DEFAULT_NOTEBOOK_NAME = "colab"


def colab_dir() -> Path:
    return user_home() / "colab"


def settings_path() -> Path:
    return colab_dir() / "settings.json"


def state_path() -> Path:
    """Sesion compartida (VM, kernel, ultima actividad). Lleva el token de la VM: archivo privado."""
    return colab_dir() / "session.json"


def lock_path() -> Path:
    return colab_dir() / "session.lock"


def executions_dir() -> Path:
    return colab_dir() / "executions"


def read_json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def write_json(path: Path, data: dict[str, Any], *, private: bool = False) -> None:
    atomic_write_text(path, json.dumps(data, indent=2, ensure_ascii=False, default=str), private=private)


def read_settings() -> dict[str, Any]:
    return {**DEFAULTS, **read_json(settings_path())}


def _validated(changes: dict[str, Any]) -> dict[str, Any]:
    out = dict(changes)
    if "quota_project" in out:
        project = str(out["quota_project"] or "").strip()
        if project and not gee_auth.is_valid_project_id(project):
            raise ColabError("ID de proyecto no valido: 6-30 caracteres, minusculas, digitos y guiones.")
        out["quota_project"] = project
    if "idle_minutes" in out:
        low, high = IDLE_MINUTES_RANGE
        try:
            minutes = int(out["idle_minutes"])
        except (TypeError, ValueError) as exc:
            raise ColabError("idle_minutes debe ser un numero entero de minutos.") from exc
        if not low <= minutes <= high:
            raise ColabError(f"idle_minutes debe estar entre {low} y {high}.")
        out["idle_minutes"] = minutes
    if "llm_accelerators" in out:
        out["llm_accelerators"] = bool(out["llm_accelerators"])
    return out


def update_settings(**changes: Any) -> dict[str, Any]:
    """Lee-modifica-escribe los ajustes (valida los editables). Devuelve los ajustes resultantes."""
    current = read_json(settings_path())
    current.update(_validated(changes))
    write_json(settings_path(), current)
    return {**DEFAULTS, **current}


# ---------------------------------------------------------------------- destinos en el workspace

def workspace_root(roots: dict[str, Path], name: str) -> Path:
    """Raiz del workspace `name` entre `roots` (los que puede usar quien llama: el gateway, la WebUI o la CLI)."""
    name = str(name or "").strip()
    if not name:
        raise ColabError("Elige el workspace de destino.")
    root = roots.get(name)
    if root is None:
        raise ColabError(f"Workspace no registrado o inactivo: {name!r} (`atlasgeo workspace list`).")
    return root


def download_dest(root: Path, remote: str) -> Path:
    """Donde cae en el workspace un archivo bajado de la maquina: <workspace>/outputs/colab/<nombre>."""
    return root.joinpath(*DOWNLOAD_SUBDIR, Path(str(remote).replace("\\", "/")).name)


def notebook_dest(root: Path, name: str) -> Path:
    """Donde se guarda en el workspace un cuaderno: <workspace>/notebooks/<nombre>."""
    return root.joinpath(*NOTEBOOK_SUBDIR, Path(str(name or "").strip() or DEFAULT_NOTEBOOK_NAME).name)
