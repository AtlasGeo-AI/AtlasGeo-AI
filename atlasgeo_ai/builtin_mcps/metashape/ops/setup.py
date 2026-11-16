"""Instalacion, sesion y fotos: metashape_check, open/close session, list_photos."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from atlasgeo_ai.builtin_mcps.metashape.core import install
from atlasgeo_ai.builtin_mcps.metashape.ops.common import TIMEOUT_CORTO_S
from atlasgeo_ai.builtin_mcps.metashape.session import bridge, manager

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".dng"}


def check_impl() -> dict[str, Any]:
    exe = install.find_exe()
    py = install.module_python()
    info: dict[str, Any] = {"exe": str(exe) if exe else None, "session_mode": manager.SESSION.mode(),
                            "bridge": bridge.state(), **bridge.status(install.scripts_dir())}
    if os.getenv("METASHAPE_PYTHON_PATH", "").strip() and (py is None or not install.python_has_module(py)):
        info["warning"] = install.PYTHON_HELP
        if exe is None:
            return {**info, "available": False, "error": install.PYTHON_HELP}
    if exe is None and py is None:
        return {**info, "available": False, "error": install.SETUP_HELP}
    res = manager.call("check", target="live" if info["session_mode"] != manager.MODE_NONE else "headless",
                       timeout=TIMEOUT_CORTO_S)
    if "error" in res:
        return {**info, "available": False, "error": res["error"]}
    return {**info, **res}


def open_session_impl() -> dict[str, Any]:
    with manager.RUN_LOCK:
        err = manager.SESSION.ensure(launch=True)
    if err:
        return {"error": err}
    out: dict[str, Any] = {"session_mode": manager.SESSION.mode(), "bridge": bridge.state()}
    if manager.SESSION.notice:
        out["notice"], manager.SESSION.notice = manager.SESSION.notice, None
    return out


def close_session_impl() -> dict[str, Any]:
    if manager.SESSION.mode() == manager.MODE_CONNECTED:
        return {"closed": False, "note": "Tu Metashape (conectado) no se cierra desde AtlasGeo: usa su menu "
                                         "'AtlasGeo > Desconectar' o cierralo tu."}
    return {"closed": manager.SESSION.stop()}


def list_photos_impl(photos_dir: str) -> dict[str, Any]:
    d = Path(photos_dir)
    if not d.is_dir():
        return {"error": f"No existe la carpeta: {photos_dir}"}
    files = [p for p in d.iterdir() if p.suffix.lower() in IMAGE_EXTS and p.is_file()]
    total = 0
    for p in files:
        try:
            total += p.stat().st_size
        except OSError:  # foto borrada entre iterdir() y stat()
            pass
    res: dict[str, Any] = {"photos_dir": photos_dir, "count": len(files), "total_mb": round(total / 1024 / 1024, 1),
                           "extensions": sorted({p.suffix.lower() for p in files})}
    if len(files) < 3:
        res["warning"] = "Se necesitan al menos 3 fotos con solape (recomendado >= 20) para reconstruir."
    return res
