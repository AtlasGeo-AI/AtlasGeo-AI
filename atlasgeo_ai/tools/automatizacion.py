# ==============================================================================
# SCRIPT_ID: automatizacion
# DESCRIPTION: Configuracion POR WORKSPACE, guardada en `<workspace>/.atlasgeo/settings.json` (viaja con el
#   proyecto). Automatizacion: `errores` = "resolver" (el LLM corrige y retoma solo, max. 3 intentos) o
#   "confirmar" (propone el arreglo y espera al usuario); `vigilante` = true/false (un script vigila los
#   procesos largos y despierta al LLM solo ante un error o al terminar). Por defecto: confirmar y sin vigilante.
#   Fotogrametria: `geoide` (""|EGM2008) y `calibracion_fija`.
# INPUTS: {"workspace": "str nombre", "errores": "resolver|confirmar", "vigilante": "bool",
#          "geoide": "str", "calibracion_fija": "bool"}
# OUTPUTS: {"dict": "configuracion efectiva del workspace"}
# DEPENDENCIES: [gateway.workspace, tools.config_store]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from atlasgeo_ai.paths import workspace_meta_dir
from atlasgeo_ai.tools.config_store import atomic_write_text, file_lock

ERRORES = ("resolver", "confirmar")
DEFAULTS: dict[str, Any] = {"errores": "confirmar", "vigilante": False}
SETTINGS_FILE = "settings.json"

# Fotogrametria del workspace (lo decide el usuario, no se adivina): `geoide` = "" (solo UTM: las alturas quedan
# como vienen en las fotos) o EGM2008 (las fotos traen altura elipsoidal y se convierte a sobre el nivel del mar);
# elegir el geoide ya dice que la altura de las fotos es elipsoidal. Y calibracion fija por defecto.
# Lo pedido en el chat manda.
GEOIDES = ("", "EGM2008")
FOTO_DEFAULTS: dict[str, Any] = {"geoide": "", "calibracion_fija": False}


def _root(workspace: str) -> Path:
    from atlasgeo_ai.gateway import workspace as ws_mod

    entry = ws_mod.list_workspaces().get(workspace)
    if not entry:
        raise KeyError(f"workspace no registrado: {workspace}")
    return Path(entry["path"])


def settings_path(workspace: str) -> Path:
    return workspace_meta_dir(_root(workspace)) / SETTINGS_FILE


def _read(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _fotogrametria(saved: dict[str, Any]) -> dict[str, Any]:
    out = dict(FOTO_DEFAULTS)
    if saved.get("geoide") in GEOIDES:
        out["geoide"] = saved["geoide"]
    if isinstance(saved.get("calibracion_fija"), bool):
        out["calibracion_fija"] = saved["calibracion_fija"]
    return out


def get(workspace: str) -> dict[str, Any]:
    """Configuracion efectiva (lo guardado sobre los valores por defecto)."""
    data = _read(settings_path(workspace))
    saved = data.get("automatizacion") or {}
    out = dict(DEFAULTS)
    if saved.get("errores") in ERRORES:
        out["errores"] = saved["errores"]
    if isinstance(saved.get("vigilante"), bool):
        out["vigilante"] = saved["vigilante"]
    return {"workspace": workspace, **out, "fotogrametria": _fotogrametria(data.get("fotogrametria") or {})}


def set_(workspace: str, errores: str | None = None, vigilante: bool | None = None, geoide: str | None = None,
         calibracion_fija: bool | None = None) -> dict[str, Any]:
    if errores is not None and errores not in ERRORES:
        return {"error": f"errores debe ser uno de {ERRORES}."}
    if geoide is not None:
        geoide = geoide.strip().upper()
        if geoide in ("NO", "NINGUNO", "UTM"):
            geoide = ""
        if geoide not in GEOIDES:
            return {"error": f"geoide debe ser uno de {[g or 'ninguno' for g in GEOIDES]}."}
    try:
        path = settings_path(workspace)
    except KeyError as exc:
        return {"error": str(exc)}
    with file_lock(path):
        data = _read(path)
        auto = {**DEFAULTS, **(data.get("automatizacion") or {})}
        if errores is not None:
            auto["errores"] = errores
        if vigilante is not None:
            auto["vigilante"] = bool(vigilante)
        data["automatizacion"] = auto
        foto = _fotogrametria(data.get("fotogrametria") or {})
        for key, value in (("geoide", geoide),
                           ("calibracion_fija", None if calibracion_fija is None else bool(calibracion_fija))):
            if value is not None:
                foto[key] = value
        data["fotogrametria"] = foto
        atomic_write_text(path, json.dumps(data, ensure_ascii=False, indent=2))
    return get(workspace)


def for_path(path: str | Path) -> dict[str, Any] | None:
    """Configuracion del workspace que contiene `path` (p. ej. la carpeta de un job), o None si no esta en uno."""
    from atlasgeo_ai.gateway.pathguard import workspace_containing

    name = workspace_containing(path)
    return get(name) if name else None
