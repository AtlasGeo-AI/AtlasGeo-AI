# ==============================================================================
# SCRIPT_ID: envi_bridge_build
# DESCRIPTION: Compila la extension AtlasGeo Bridge (atlasgeo_bridge.pro) a dist/atlasgeo_bridge.sav. El ENVI normal
#   corre en modo runtime (idlrt -novm envi_rt.sav) y solo carga extensiones .sav, asi que se compila aqui con el
#   IDL de desarrollo (envi_idl.exe; idl.exe no inicializa en ENVI 5.6). Solo lo necesita quien cambia el .pro;
#   los usuarios reciben el .sav ya hecho. Un .sav de IDL 8.8 no se restaura en IDL mas antiguos: para ENVI < 5.6
#   compila en una maquina con esa version.
# INPUTS: {"argv": "[--exe ruta a envi_idl.exe] [--timeout s]"}
# OUTPUTS: {"files": "dist/atlasgeo_bridge.sav"}
# DEPENDENCIES: [ENVI 5.6+ con licencia de desarrollo IDL]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))   # se ejecuta como script: raiz del repo

from atlasgeo_ai.builtin_mcps.envi.core import install  # noqa: E402
from atlasgeo_ai.builtin_mcps.envi.session.procs import kill_tree  # noqa: E402

HERE = Path(__file__).resolve().parent
SOURCE = HERE / "atlasgeo_bridge.pro"
DIST = HERE / "dist" / "atlasgeo_bridge.sav"


DEFAULT_TIMEOUT_S = 180.0
_POLL_S = 0.5
_SETTLE_S = 1.0   # el .sav se da por escrito cuando lleva este tiempo sin cambiar


def _envi_idl() -> Path:
    found = install.find_idl_tool("envi_idl.exe")
    if found is None:
        raise SystemExit("No se encontro envi_idl.exe (define ENVI_HOME o usa --exe).")
    return found


def routines(src: str) -> list[str]:
    """Nombres de todas las rutinas del .pro: se guardan explicitamente en el .sav (sin rutinas de ENVI ni de IDL)."""
    return re.findall(r"^\s*(?:pro|function)\s+(\w+)", src, re.MULTILINE | re.IGNORECASE)


def build(exe: Path, timeout: float = DEFAULT_TIMEOUT_S) -> Path:
    names = routines(SOURCE.read_text(encoding="utf-8"))
    DIST.parent.mkdir(parents=True, exist_ok=True)
    tmp = DIST.with_suffix(".sav.tmp")
    tmp.unlink(missing_ok=True)
    src_dir = str(HERE).replace("\\", "/")
    out = str(tmp).replace("\\", "/")
    stmt = (f"!path=!path+';{src_dir}' & resolve_routine,'atlasgeo_bridge',/compile_full_file & "
            f"save,/routines,{','.join(repr(n) for n in names)},filename='{out}'")
    # envi_idl.exe abre el IDL Workbench y no termina solo: se espera al .sav y se cierra el arbol de procesos.
    proc = subprocess.Popen([str(exe), "-e", stmt])
    t0 = time.time()
    try:
        while time.time() - t0 < timeout:
            if tmp.is_file() and time.time() - tmp.stat().st_mtime > _SETTLE_S:
                break
            if proc.poll() is not None and not tmp.is_file():
                raise SystemExit("IDL termino sin generar el .sav (¿error de compilacion? abre el .pro en IDL).")
            time.sleep(_POLL_S)
        else:
            raise SystemExit(f"IDL no genero el .sav en {timeout:.0f}s.")
    finally:
        if proc.poll() is None:
            kill_tree(proc)
    os.replace(tmp, DIST)
    return DIST


def main() -> None:
    ap = argparse.ArgumentParser(description="Compila atlasgeo_bridge.pro a dist/atlasgeo_bridge.sav.")
    ap.add_argument("--exe", type=Path, default=None, help="ruta a envi_idl.exe (por defecto se autodetecta)")
    ap.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT_S, help="segundos maximos de compilacion")
    a = ap.parse_args()
    path = build(a.exe or _envi_idl(), a.timeout)
    print(f"OK {path} ({path.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
