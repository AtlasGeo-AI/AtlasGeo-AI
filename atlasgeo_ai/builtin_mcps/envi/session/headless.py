"""Modo headless (ENVI_PERSISTENT=0): un ENVI sin ventana por llamada (`idlrt -novm atlasgeo_bridge.sav` con el
pedido en ATLASGEO_ENVI_REQUEST), que ejecuta el pedido igual que la extension y termina."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

from atlasgeo_ai.builtin_mcps.envi.session import bridge
from atlasgeo_ai.builtin_mcps.envi.session.procs import RUN_LOCK
from atlasgeo_ai.core.procs import NO_WINDOW, kill_popen


def run(exe: Path, name: str, text: str, timeout: float) -> dict[str, Any]:
    """Ejecuta el pedido `text` (sentencias de una linea) y devuelve {"lines", "elapsed_s"} o {"error"}."""
    if not bridge.SAV.is_file():
        return {"error": f"Falta {bridge.SAV}: compila la extension con build.py."}
    workdir = Path(tempfile.mkdtemp(prefix="atlasgeo_envi_"))
    req = workdir / f"{name}.txt"
    out = workdir / f"{name}.out"
    try:
        req.write_text(text, encoding="utf-8")
        env = {**os.environ, bridge.ENV_REQUEST: str(req)}
        t0 = time.time()
        with RUN_LOCK:
            proc = subprocess.Popen([str(exe), "-novm", str(bridge.SAV)], env=env, stdin=subprocess.DEVNULL,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=NO_WINDOW)
            try:
                proc.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                kill_popen(proc)
                return {"error": f"ENVI excedio el timeout de {timeout:.0f}s y se cancelo (sube `timeout` si la tarea es pesada)."}
        elapsed = round(time.time() - t0, 1)
        if not out.is_file():
            return {"error": "ENVI no produjo resultado (¿licencia, o hay un ENVI abierto ocupando la licencia?).",
                    "elapsed_s": elapsed}
        return {"lines": out.read_text(encoding="utf-8", errors="replace").splitlines(), "elapsed_s": elapsed}
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
