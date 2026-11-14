"""Instalacion de ENVI: ejecutables de IDL, carpeta de ENVI, version y carpeta de extensiones del usuario.

El ENVI normal es `idlrt.exe -novm <IDL>/lib/hook/envi_rt.sav` (modo runtime: no compila .pro). AtlasGeo lo
lanza igual, sin `envi_idl.exe` (es el IDL Workbench: abria una segunda ventana de codigo) ni `idl.exe` (no
inicializa en ENVI 5.6: "Failed to initialize IDL instance").
"""

from __future__ import annotations

import glob
import os
import re
from pathlib import Path
from typing import Any

SETUP_HELP = (
    "No se encontro ENVI. Define en .env ENVI_HOME (carpeta de instalacion, p. ej. "
    "C:\\Program Files\\Harris\\ENVI56) o ENVI_IDL_EXE (cualquier ejecutable de IDL88\\bin\\bin.x86_64) "
    "y ejecuta atlasgeo_reload."
)

RUNNER = "idlrt.exe" if os.name == "nt" else "idlrt"


def find_idl_tool(name: str) -> Path | None:
    """Un ejecutable de IDL88/bin/bin.x86_64 de ENVI (`ENVI_IDL_EXE` > `ENVI_HOME` > Program Files; la mas nueva)."""
    explicit = os.getenv("ENVI_IDL_EXE", "").strip()
    if explicit and Path(explicit).is_file():
        candidate = Path(explicit).with_name(name)
        if candidate.is_file():
            return candidate
    home = os.getenv("ENVI_HOME", "").strip()
    patterns = [str(Path(home) / "IDL*" / "bin" / "bin.x86_64" / name)] if home else []
    for pf in {os.getenv("PROGRAMFILES", r"C:\Program Files"), os.getenv("PROGRAMFILES(X86)", "")}:
        if pf:
            patterns.append(str(Path(pf) / "*" / "ENVI*" / "IDL*" / "bin" / "bin.x86_64" / name))
    found = sorted({p for pat in patterns for p in glob.glob(pat)}, reverse=True)
    return Path(found[0]) if found else None


def find_exe() -> Path | None:
    """`idlrt.exe` de la instalacion de ENVI. Si ENVI_IDL_EXE apunta a otro exe sin idlrt al lado, se usa ese."""
    found = find_idl_tool(RUNNER)
    if found:
        return found
    explicit = os.getenv("ENVI_IDL_EXE", "").strip()
    return Path(explicit) if explicit and Path(explicit).is_file() else None


def envi_home(exe: Path) -> Path:
    """Carpeta de ENVI (p. ej. ENVI56): ENVI_HOME o, si no, la que contiene IDL88/bin/bin.x86_64."""
    home = os.getenv("ENVI_HOME", "").strip()
    return Path(home) if home else exe.parents[3]


def envi_rt_sav(exe: Path) -> Path:
    """El programa de ENVI que abre el acceso directo normal: <IDL>/lib/hook/envi_rt.sav."""
    return exe.parents[2] / "lib" / "hook" / "envi_rt.sav"


def need_exe() -> tuple[Path | None, dict[str, Any] | None]:
    exe = find_exe()
    if exe is None:
        return None, {"error": SETUP_HELP}
    return exe, None


def version_from_home(home: Path) -> str | None:
    m = re.search(r"ENVI(\d)(\d+)", home.name, re.IGNORECASE)
    return f"{m.group(1)}.{m.group(2)}" if m else None


def user_extensions_dir(home: Path) -> Path | None:
    """Carpeta de extensiones del usuario que ENVI carga al arrancar: ~/.idl/envi/extensions5_6 (no pide admin).
    `ENVI_USER_EXTENSIONS_DIR` la fuerza si tu ENVI usa otra (Preferencias > Directories)."""
    forced = os.getenv("ENVI_USER_EXTENSIONS_DIR", "").strip()
    if forced:
        return Path(forced)
    version = version_from_home(home)
    if not version:
        return None
    return Path.home() / ".idl" / "envi" / f"extensions{version.replace('.', '_')}"
