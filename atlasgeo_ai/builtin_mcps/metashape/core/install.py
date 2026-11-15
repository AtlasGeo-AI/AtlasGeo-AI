"""Instalacion de Agisoft Metashape: ejecutable, interprete y carpeta de scripts de arranque.

El modulo `Metashape` solo existe DENTRO de `metashape.exe` (el `python.exe` que trae la instalacion no lo
tiene). Por eso el modo normal es `metashape.exe -r <script>`; `METASHAPE_PYTHON_PATH` solo sirve para un
Python aparte con la rueda oficial `Metashape-*.whl` instalada.
"""

from __future__ import annotations

import glob
import os
import shutil
import subprocess
from pathlib import Path

SETUP_HELP = (
    "No se encontro Agisoft Metashape. Instalalo o define en ~/.atlasgeo/.env METASHAPE_EXE (ruta a metashape.exe) "
    "y ejecuta atlasgeo_reload."
)
PYTHON_HELP = (
    "METASHAPE_PYTHON_PATH apunta a un Python sin el modulo Metashape (el python.exe de la instalacion no lo trae: "
    "solo funciona dentro de metashape.exe). Quita esa variable y usa METASHAPE_EXE, o instala la rueda oficial "
    "Metashape-*.whl en ese Python."
)
EXE_NAMES = ("metashape.exe",) if os.name == "nt" else ("metashape.sh", "metashape")
_PROBE_TIMEOUT_S = 60


def find_exe() -> Path | None:
    """`metashape.exe`: METASHAPE_EXE > Program Files\\Agisoft\\Metashape* (la mas nueva) > PATH."""
    explicit = os.getenv("METASHAPE_EXE", "").strip()
    if explicit and Path(explicit).is_file():
        return Path(explicit)
    patterns = []
    for pf in {os.getenv("PROGRAMFILES", r"C:\Program Files"), os.getenv("PROGRAMFILES(X86)", "")}:
        if pf:
            patterns += [str(Path(pf) / "Agisoft" / "Metashape*" / name) for name in EXE_NAMES]
    patterns += [f"/opt/metashape*/{name}" for name in EXE_NAMES]
    found = sorted({p for pat in patterns for p in glob.glob(pat)}, reverse=True)
    if found:
        return Path(found[0])
    for name in EXE_NAMES:
        hit = shutil.which(name)
        if hit:
            return Path(hit)
    return None


def module_python() -> Path | None:
    """Python aparte con la rueda `Metashape` (METASHAPE_PYTHON_PATH), si esta definido y existe."""
    py = os.getenv("METASHAPE_PYTHON_PATH", "").strip()
    return Path(py) if py and Path(py).is_file() else None


def python_has_module(python: Path) -> bool:
    """Si ese Python importa `Metashape` (el de la instalacion de Agisoft no puede)."""
    try:
        proc = subprocess.run([str(python), "-c", "import Metashape"], capture_output=True,
                              timeout=_PROBE_TIMEOUT_S, check=False,
                              creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
    except (OSError, subprocess.SubprocessError):
        return False
    return proc.returncode == 0


def configured() -> bool:
    """Hay algo con que ejecutar Metashape (para registrar el MCP en el gateway)."""
    return find_exe() is not None or module_python() is not None


def scripts_dir() -> Path:
    """Carpeta de scripts que Metashape ejecuta al arrancar (por usuario, no pide admin).

    `METASHAPE_SCRIPTS_DIR` la fuerza (Metashape > Preferencias puede usar otra)."""
    forced = os.getenv("METASHAPE_SCRIPTS_DIR", "").strip()
    if forced:
        return Path(forced)
    if os.name == "nt":
        base = Path(os.getenv("LOCALAPPDATA", str(Path.home() / "AppData" / "Local")))
        return base / "Agisoft" / "Metashape Pro" / "scripts"
    return Path.home() / ".local" / "share" / "Agisoft" / "Metashape Pro" / "scripts"
