"""Carpetas de instalacion de QGIS / OSGeo4W en este equipo (variables OSGEO4W_ROOT y QGIS_PREFIX_PATH,
C:\\OSGeo4W*, Program Files\\QGIS*). Las usan los servidores que buscan ejecutables de esas instalaciones:
LiDAR (pdal) y QGIS (python-qgis para procesar sin la ventana). Solo busca: no ejecuta nada."""

from __future__ import annotations

import os
from pathlib import Path

_PATTERNS = ("QGIS*", "OSGeo4W*")


def install_roots() -> list[Path]:
    """Raices de QGIS/OSGeo4W: primero las de las variables de entorno, luego las encontradas en el disco."""
    roots: list[Path] = []
    for value in (os.getenv("OSGEO4W_ROOT"), os.getenv("QGIS_PREFIX_PATH")):
        if value:
            root = Path(value.strip().strip('"'))
            # QGIS_PREFIX_PATH suele ser <raiz>/apps/qgis: la raiz de la instalacion esta dos niveles arriba.
            roots.append(root.parents[1] if root.name.lower().startswith("qgis") and root.parent.name == "apps" else root)
    bases = [os.getenv("ProgramFiles"), os.getenv("ProgramFiles(x86)"), "C:\\", os.getenv("SystemDrive", "C:") + "\\"]
    for base in dict.fromkeys(b for b in bases if b):
        folder = Path(base)
        if not folder.is_dir():
            continue
        for pattern in _PATTERNS:
            try:
                roots += sorted(p for p in folder.glob(pattern) if p.is_dir())
            except OSError:
                continue
    return [r for r in dict.fromkeys(roots) if r.is_dir()]


def bin_dirs() -> list[str]:
    """Carpetas `bin` de esas instalaciones (la general y la de la app de QGIS)."""
    return list(dict.fromkeys(str(d) for r in install_roots() for d in (r / "bin", r / "apps" / "qgis" / "bin")))


def find_executable(*names: str) -> str | None:
    """El primer ejecutable con alguno de esos nombres en las carpetas `bin` de las instalaciones (None si no hay)."""
    for folder in bin_dirs():
        for name in names:
            candidate = Path(folder) / name
            if candidate.is_file():
                return str(candidate)
    return None
