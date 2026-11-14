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

from atlasgeo_ai.builtin_mcps.envi.idl.codegen import request_text
from atlasgeo_ai.builtin_mcps.envi.session import bridge
from atlasgeo_ai.builtin_mcps.envi.session.procs import RUN_LOCK, kill_tree


def run(exe: Path, pro_name: str, body: list[str], timeout: float) -> dict[str, Any]:
    if not bridge.SAV.is_file():
        return {"error": f"Falta {bridge.SAV}: compila la extension con build.py."}
    workdir = Path(tempfile.mkdtemp(prefix="atlasgeo_envi_"))
    req = workdir / f"{pro_name}.txt"
    out = workdir / f"{pro_name}.out"
    try:
        req.write_text(request_text(body), encoding="utf-8")
        env = {**os.environ, "ATLASGEO_ENVI_REQUEST": str(req)}
        t0 = time.time()
        with RUN_LOCK:
            proc = subprocess.Popen([str(exe), "-novm", str(bridge.SAV)], env=env, stdin=subprocess.DEVNULL,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                    creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
            try:
                proc.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                kill_tree(proc)
                return {"error": f"ENVI excedio el timeout de {timeout:.0f}s y se cancelo (sube `timeout` si la tarea es pesada)."}
        elapsed = round(time.time() - t0, 1)
        if not out.is_file():
            return {"error": "ENVI no produjo resultado (¿licencia, o hay un ENVI abierto ocupando la licencia?).",
                    "elapsed_s": elapsed}
        return {"lines": out.read_text(encoding="utf-8", errors="replace").splitlines(), "elapsed_s": elapsed, "stderr": ""}
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
