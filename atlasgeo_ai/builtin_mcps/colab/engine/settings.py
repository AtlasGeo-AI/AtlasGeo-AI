# ==============================================================================
# SCRIPT_ID: colab_settings
# DESCRIPTION: Rutas y ajustes de Colab: los ajustes (proyecto de cuota, minutos de inactividad antes de apagar la VM,
#   si el LLM puede pedir GPU/TPU) en la seccion colab de atlasgeo_config.json; la sesion y las ejecuciones en
#   paths.colab_runtime_dir(); en la maquina la carpeta de trabajo; en el workspace los productos bajados.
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
from atlasgeo_ai.paths import DRIVE_COLAB_FOLDER, DRIVE_ROOT_FOLDER, colab_runtime_dir
from atlasgeo_ai.tools import gee_auth
from atlasgeo_ai.tools.config_store import atomic_write_text

CONFIG_SECTION = "colab"        # seccion de atlasgeo_config.json con los ajustes de Colab
DEFAULT_IDLE_MINUTES = 30
IDLE_MINUTES_RANGE = (5, 720)
DEFAULTS: dict[str, Any] = {
    "quota_project": "",            # vacio: el proyecto de Earth Engine del usuario
    "idle_minutes": DEFAULT_IDLE_MINUTES,
    "llm_accelerators": False,      # el LLM solo usa CPU salvo que el usuario lo permita
    "drive_autosave": False,        # guardar en Drive la carpeta de trabajo antes de apagar la maquina
    "geo_checks": True,             # avisos geoespaciales al terminar cada celda (CRS, grados, geometrias invalidas)
    "drive_hidden": [],             # carpetas de Drive que el usuario oculta en AtlasGeo (en Drive no cambia nada)
}
EDITABLE = ("quota_project", "idle_minutes", "llm_accelerators", "drive_autosave", "geo_checks")
BOOLEAN_SETTINGS = ("llm_accelerators", "drive_autosave", "geo_checks")

REMOTE_ROOT = "/content"                        # raiz de archivos de una maquina de Colab
WORKDIR = f"{REMOTE_ROOT}/atlasgeo"             # carpeta de trabajo del kernel (entradas y productos)
DOWNLOAD_SUBDIR = ("outputs", "colab")          # destino en el workspace de lo que se baja de la maquina
DEFAULT_NOTEBOOK_NAME = "colab"
DRIVE_FOLDER = (DRIVE_ROOT_FOLDER, DRIVE_COLAB_FOLDER)     # carpeta de Mi unidad donde se guardan los archivos de la maquina


def state_path() -> Path:
    """Sesion compartida (VM, kernel, ultima actividad). Lleva el token de la VM: archivo privado."""
    return colab_runtime_dir() / "session.json"


def lock_path() -> Path:
    return colab_runtime_dir() / "session.lock"


def executions_dir() -> Path:
    return colab_runtime_dir() / "executions"


def read_json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def write_json(path: Path, data: dict[str, Any], *, private: bool = False) -> None:
    atomic_write_text(path, json.dumps(data, indent=2, ensure_ascii=False, default=str), private=private)


def read_settings() -> dict[str, Any]:
    from atlasgeo_ai.tools.config_store import AtlasConfig, ConfigCorruptError

    try:
        saved = AtlasConfig().get_section(CONFIG_SECTION)
    except (ConfigCorruptError, OSError):
        saved = {}
    return {**DEFAULTS, **saved}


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
    for key in BOOLEAN_SETTINGS:
        if key in out:
            out[key] = bool(out[key])
    if "drive_hidden" in out:
        out["drive_hidden"] = sorted({str(p).strip("/") for p in out["drive_hidden"] or [] if str(p).strip("/")})
    return out


def update_settings(**changes: Any) -> dict[str, Any]:
    """Lee-modifica-escribe los ajustes (valida los editables). Devuelve los ajustes resultantes."""
    from atlasgeo_ai.tools.config_store import AtlasConfig

    return {**DEFAULTS, **AtlasConfig().update_section(CONFIG_SECTION, _validated(changes))}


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

