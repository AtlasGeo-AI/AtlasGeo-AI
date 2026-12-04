"""Puente con ENVI (extension "AtlasGeo Bridge"): instalacion de la extension y descubrimiento de la sesion.

La extension (dist/atlasgeo_bridge.sav, compilada de atlasgeo_bridge.pro con build.py) escribe en el buzon
`bridge.json` al arrancar ENVI y renueva `heartbeat` cada ~5 s. Latido reciente = hay un ENVI atendiendo `box/`.
Sin latido pero con `bridge.json` = ENVI ocupado (IDL tiene un solo hilo) o cerrado.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import time
from pathlib import Path
from typing import Any

from atlasgeo_ai.paths import bridge_dir as profile_bridge_dir

BRIDGE_VERSION = "2.1.0"         # = atlasgeo_bridge_version() del .pro
SOURCE = Path(__file__).resolve().parents[1] / "bridge" / "atlasgeo_bridge.pro"
SAV = Path(__file__).resolve().parents[1] / "bridge" / "dist" / "atlasgeo_bridge.sav"
EXTENSION_FILE = "atlasgeo_bridge.sav"
_LEGACY = ("atlasgeo_bridge.pro",)   # version 1 (.pro): el ENVI runtime no puede compilarla
FRESH_S = 15.0                    # latido mas viejo que esto = ENVI no esta atendiendo

# Variables de entorno que lee la extension (los mismos nombres estan en atlasgeo_bridge.pro).
ENV_BRIDGE_DIR = "ATLASGEO_ENVI_BRIDGE_DIR"   # buzon (por defecto paths.bridge_dir("envi"))
ENV_OWNER = "ATLASGEO_ENVI_OWNER"             # "atlasgeo" si lo abrio AtlasGeo; si falta, "extension"
ENV_REQUEST = "ATLASGEO_ENVI_REQUEST"         # modo headless: ruta del pedido .txt
OWNER_ATLASGEO = "atlasgeo"


def bridge_dir() -> Path:
    forced = os.getenv(ENV_BRIDGE_DIR, "").strip()
    return Path(forced) if forced else profile_bridge_dir("envi")


def box_dir() -> Path:
    return bridge_dir() / "box"


def state() -> dict[str, Any]:
    """{"state": "alive" | "stale" | "none", "age_s", "owner", "bridge_version"} segun bridge.json y el latido."""
    d = bridge_dir()
    try:
        info = json.loads((d / "bridge.json").read_text(encoding="utf-8", errors="replace"))
    except (OSError, ValueError):
        return {"state": "none"}
    if not isinstance(info, dict):
        return {"state": "none"}
    try:
        age = max(0.0, time.time() - (d / "heartbeat").stat().st_mtime)
    except OSError:
        age = float("inf")
    out: dict[str, Any] = {"state": "alive" if age < FRESH_S else "stale",
                           "age_s": round(age, 1) if age != float("inf") else None}
    for key in ("owner", "bridge_version"):
        if isinstance(info.get(key), str):
            out[key] = info[key]
    return out


def clear_announce() -> None:
    """Olvida el anuncio de una sesion que ya no existe (p. ej. tras cerrar el ENVI que abrio AtlasGeo)."""
    for name in ("bridge.json", "heartbeat"):
        with contextlib.suppress(OSError):
            (bridge_dir() / name).unlink()


# ---- extension instalada ---------------------------------------------------------------------------------
def _digest(path: Path) -> str | None:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None


def extension_status(ext_dir: Path | None) -> dict[str, Any]:
    """Si la extension esta instalada en `ext_dir` y si es la misma que la del repo (compara el contenido)."""
    target = ext_dir / EXTENSION_FILE if ext_dir else None
    installed = bool(target and target.is_file())
    info: dict[str, Any] = {"extension_installed": installed, "extension_path": str(target) if target else None}
    if not installed:
        info["extension_hint"] = ("Instala la extension (`atlasgeo envi install-extension`) y reinicia ENVI para que "
                                  "AtlasGeo trabaje en tu ventana abierta.")
        return info
    current = _digest(target) == _digest(SAV) if target else False
    info["extension_current"] = current
    if not current:
        info["extension_hint"] = "La extension instalada es de otra version: `atlasgeo envi install-extension` y reinicia ENVI."
    return info


def install_extension(ext_dir: Path) -> dict[str, Any]:
    """Copia el .sav a la carpeta de extensiones de ENVI (temporal + reemplazo) y quita la version .pro antigua."""
    if not SAV.is_file():
        return {"ok": False, "error": f"Falta {SAV} (compilalo con: python {SAV.parents[1] / 'build.py'})."}
    target = ext_dir / EXTENSION_FILE
    tmp = target.with_name(target.name + ".tmp")
    try:
        ext_dir.mkdir(parents=True, exist_ok=True)
        box_dir().mkdir(parents=True, exist_ok=True)
        tmp.write_bytes(SAV.read_bytes())
        tmp.replace(target)
        for old in _LEGACY:
            (ext_dir / old).unlink(missing_ok=True)
    except OSError as exc:
        with contextlib.suppress(OSError):
            tmp.unlink(missing_ok=True)
        return {"ok": False, "error": f"No se pudo instalar la extension en {target}: {exc} (¿ENVI abierto? cierralo y reintenta)."}
    return {"ok": True, "installed_to": str(target), "bridge_dir": str(bridge_dir()), "bridge_version": BRIDGE_VERSION}


def uninstall_extension(ext_dir: Path) -> dict[str, Any]:
    """Quita la extension (y la version .pro antigua si quedo) de la carpeta de extensiones de ENVI."""
    removed = []
    for name in (EXTENSION_FILE, *_LEGACY):
        f = ext_dir / name
        if f.is_file():
            try:
                f.unlink()
            except OSError as exc:
                return {"ok": False, "error": f"No se pudo quitar {f}: {exc} (¿ENVI abierto? cierralo y reintenta)."}
            removed.append(str(f))
    if not removed:
        return {"ok": True, "removed": False, "note": "La extension no estaba instalada."}
    return {"ok": True, "removed": True, "paths": removed, "note": "Reinicia ENVI para que deje de cargarla."}
