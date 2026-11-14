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
import glob
import os
import re
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
SOURCE = HERE / "atlasgeo_bridge.pro"
DIST = HERE / "dist" / "atlasgeo_bridge.sav"


def _envi_idl() -> Path:
    for pat in (r"C:\Program Files\*\ENVI*\IDL*\bin\bin.x86_64\envi_idl.exe",):
        found = sorted(glob.glob(pat), reverse=True)
        if found:
            return Path(found[0])
    raise SystemExit("No se encontro envi_idl.exe; usa --exe.")


def routines(src: str) -> list[str]:
    return re.findall(r"^\s*(?:pro|function)\s+(\w+)", src, re.MULTILINE | re.IGNORECASE)


def build(exe: Path, timeout: float = 180.0) -> Path:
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
            if tmp.is_file() and time.time() - tmp.stat().st_mtime > 1.0:
                break
            if proc.poll() is not None and not tmp.is_file():
                raise SystemExit("IDL termino sin generar el .sav (¿error de compilacion? abre el .pro en IDL).")
            time.sleep(0.5)
        else:
            raise SystemExit(f"IDL no genero el .sav en {timeout:.0f}s.")
    finally:
        if proc.poll() is None:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True)
    os.replace(tmp, DIST)
    return DIST


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--exe", type=Path, default=None)
    ap.add_argument("--timeout", type=float, default=180.0)
    a = ap.parse_args()
    path = build(a.exe or _envi_idl(), a.timeout)
    print(f"OK {path} ({path.stat().st_size} bytes)")


if __name__ == "__main__":
    sys.exit(main())
