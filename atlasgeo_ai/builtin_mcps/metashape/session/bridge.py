"""Puente con Metashape ("AtlasGeo Bridge"): instalacion en la carpeta de scripts y descubrimiento de la sesion.

Se instala copiando el paquete `atlasgeo_metashape` y un cargador `atlasgeo_bridge.py` a la carpeta de scripts
que Metashape ejecuta al arrancar. Al abrir Metashape el puente escribe `bridge.json` y renueva `heartbeat`.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import shutil
import time
from pathlib import Path
from typing import Any

from atlasgeo_ai.builtin_mcps.metashape.atlasgeo_metashape import RUNTIME_VERSION, protocol
from atlasgeo_ai.paths import bridge_dir as profile_bridge_dir
from atlasgeo_ai.paths import publish_layout

BRIDGE_VERSION = RUNTIME_VERSION
PACKAGE_DIR = Path(__file__).resolve().parents[1] / "atlasgeo_metashape"
PACKAGE_NAME = PACKAGE_DIR.name
LOADER = "atlasgeo_bridge.py"
FRESH_S = 15.0
_LOADER_TEXT = '''# AtlasGeo Bridge {version}: lo genera `atlasgeo metashape install-bridge` (no editar a mano).
import os
import sys

_RUNTIME = r"{runtime}"
os.environ.setdefault("{manifest_env}", r"{manifest}")
if _RUNTIME not in sys.path:
    sys.path.insert(0, _RUNTIME)
try:
    from atlasgeo_metashape import bridge_main

    bridge_main.start()
except Exception as exc:  # el arranque de Metashape nunca debe fallar por el puente
    print("AtlasGeo Bridge no arranco:", exc)
'''


def bridge_dir() -> Path:
    return profile_bridge_dir("metashape")


def box_dir() -> Path:
    return bridge_dir() / protocol.BOX


def state() -> dict[str, Any]:
    """{"state": "alive" | "stale" | "none", "age_s", "owner", "bridge_version", "pid"}."""
    d = bridge_dir()
    try:
        info = json.loads((d / protocol.ANNOUNCE).read_text(encoding="utf-8", errors="replace"))
    except (OSError, ValueError):
        return {"state": "none"}
    if not isinstance(info, dict):
        return {"state": "none"}
    try:
        age = max(0.0, time.time() - (d / protocol.HEARTBEAT).stat().st_mtime)
    except OSError:
        age = float("inf")
    out: dict[str, Any] = {"state": "alive" if age < FRESH_S else "stale",
                           "age_s": round(age, 1) if age != float("inf") else None}
    for key in ("owner", "bridge_version", "pid", "metashape_version"):
        if info.get(key) is not None:
            out[key] = info[key]
    return out


def clear_announce() -> None:
    for name in (protocol.ANNOUNCE, protocol.HEARTBEAT):
        with contextlib.suppress(OSError):
            (bridge_dir() / name).unlink()


# ---- instalacion ---------------------------------------------------------------------------------------------
def _package_files(root: Path) -> list[Path]:
    return sorted(p for p in root.glob("*.py") if p.is_file())


def _digest(root: Path) -> str | None:
    files = _package_files(root)
    if not files:
        return None
    h = hashlib.sha256()
    for f in files:
        h.update(f.name.encode())
        h.update(f.read_bytes())
    return h.hexdigest()


def status(scripts: Path) -> dict[str, Any]:
    installed_pkg = scripts / PACKAGE_NAME
    installed = (scripts / LOADER).is_file() and installed_pkg.is_dir()
    info: dict[str, Any] = {"bridge_installed": installed, "scripts_dir": str(scripts)}
    if not installed:
        info["bridge_hint"] = ("Instala el puente (`atlasgeo metashape install-bridge`) y reinicia Metashape para que "
                               "AtlasGeo trabaje en tu ventana abierta.")
        return info
    current = _digest(installed_pkg) == _digest(PACKAGE_DIR)
    info["bridge_current"] = current
    if not current:
        info["bridge_hint"] = "El puente instalado es de otra version: `atlasgeo metashape install-bridge` y reinicia Metashape."
    return info


def install(scripts: Path) -> dict[str, Any]:
    """Copia el paquete y el cargador a la carpeta de scripts (a una carpeta temporal y luego se reemplaza)."""
    target = scripts / PACKAGE_NAME
    staging = scripts / (PACKAGE_NAME + ".tmp")
    try:
        scripts.mkdir(parents=True, exist_ok=True)
        box_dir().mkdir(parents=True, exist_ok=True)
        shutil.rmtree(staging, ignore_errors=True)
        staging.mkdir()
        for f in _package_files(PACKAGE_DIR):
            shutil.copy2(f, staging / f.name)
        shutil.rmtree(target, ignore_errors=True)
        os.replace(staging, target)
        loader_tmp = scripts / (LOADER + ".tmp")
        loader_tmp.write_text(_LOADER_TEXT.format(version=BRIDGE_VERSION, runtime=str(scripts),
                                                   manifest_env=protocol.ENV_PATHS_MANIFEST, manifest=str(publish_layout())), encoding="utf-8")
        os.replace(loader_tmp, scripts / LOADER)
    except OSError as exc:
        shutil.rmtree(staging, ignore_errors=True)
        return {"ok": False, "error": f"No se pudo instalar el puente en {scripts}: {exc}"}
    return {"ok": True, "installed_to": str(scripts), "bridge_dir": str(bridge_dir()), "bridge_version": BRIDGE_VERSION,
            "note": "Reinicia Metashape: veras el menu 'AtlasGeo-AI' (con tus tools en Tools) y AtlasGeo trabajara en tu ventana."}


def uninstall(scripts: Path) -> dict[str, Any]:
    removed = []
    try:
        if (scripts / LOADER).is_file():
            (scripts / LOADER).unlink()
            removed.append(str(scripts / LOADER))
        if (scripts / PACKAGE_NAME).is_dir():
            shutil.rmtree(scripts / PACKAGE_NAME)
            removed.append(str(scripts / PACKAGE_NAME))
    except OSError as exc:
        return {"ok": False, "error": f"No se pudo quitar el puente de {scripts}: {exc} (¿Metashape abierto?)."}
    if not removed:
        return {"ok": True, "removed": False, "note": "El puente no estaba instalado."}
    return {"ok": True, "removed": True, "paths": removed, "note": "Reinicia Metashape para que deje de cargarlo."}
