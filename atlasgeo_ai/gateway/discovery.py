# ==============================================================================
# SCRIPT_ID: gateway_discovery
# DESCRIPTION: Descubrimiento hibrido de componentes del gateway (Fase 4).
#   Escanea DOS origenes para cada tipo de componente y etiqueta su procedencia:
#     - MCPs  : builtin_mcps/ (fabrica).
#     - Skills: builtin_skills/ (fabrica) + ~/.atlasgeo/skills/ (usuario), desde tools.skills.
#   get_server_registry() y la tool local list_components agregan ambos origenes.
# INPUTS: {"none": "solo escaneo de directorios" }
# OUTPUTS: {"dict": "inventario {mcps, skills} con origen y path"}
# DEPENDENCIES: [atlasgeo_ai.paths, atlasgeo_ai.tools.skills, pathlib]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

from pathlib import Path

from atlasgeo_ai.paths import builtin_mcps_dir
from atlasgeo_ai.tools import skills

def _scan_dir(root: Path) -> list[Path]:
    """Devuelve las subcarpetas directas de un directorio (ordenadas)."""
    if not root.is_dir():
        return []
    return sorted(p for p in root.iterdir() if p.is_dir())


def discover_mcps() -> dict[str, dict]:
    """Inventario de MCPs de fabrica (builtin_mcps/).

    Cada entrada: {"origen": "builtin", "path": str, "entry": str}. Solo carpetas
    con un entry point reconocible (main.py/server.py o src/<algo>/server.py).
    """
    found: dict[str, dict] = {}
    for folder in _scan_dir(builtin_mcps_dir()):
        entry = _detect_entry(folder)
        if entry is None:
            continue
        found[folder.name] = {
            "origen": skills.ORIGIN_BUILTIN,
            "path": str(folder),
            "entry": entry,
        }
    return found


def discover_skills() -> dict[str, dict]:
    """Inventario de skills por carpeta de primer nivel, de ambos origenes (builtin + usuario).

    Cada entrada: {"origen": "builtin"|"user", "path": str,
                   "files": [archivos markdown relativos a la carpeta]}.
    """
    found: dict[str, dict] = {}
    for skill in skills.iter_skills():
        folder, sep, rel = skill.rel_path.partition("/")
        if not sep:
            continue
        entry = found.setdefault(folder, {
            "origen": skill.origin,
            "path": str(skill.path.parents[len(Path(rel).parts) - 1]),
            "files": [],
        })
        entry["files"].append(rel)
    return found


def discover_components() -> dict:
    """Inventario completo de componentes disponibles (Fase 4)."""
    return {
        "mcps": discover_mcps(),
        "skills": discover_skills(),
    }


def _detect_entry(folder: Path) -> str | None:
    """Detecta el entry point real de un MCP (relativo a la carpeta) o None.

    Prioriza la estructura de paquete real (src/<algo>/server.py) sobre los
    stubs main.py de ejemplo que a veces acompañan a los repos. Si la raiz no
    tiene entry directo, busca recursivamente hasta dos niveles de profundidad
    (por si el repo quedo anidado en una subcarpeta tipo .<name>_download).
    """
    direct = _find_entry_direct(folder)
    if direct is not None:
        return direct
    # Búsqueda tolerante: repo anidado (p. ej. <name>/.<name>_download).
    skip = {".git", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache",
            ".mypy_cache", ".ruff_cache", ".tox", ".idea"}
    for sub in sorted(folder.iterdir()):
        if not sub.is_dir() or sub.name in skip:
            continue
        found = _find_entry_direct(sub)
        if found is not None:
            return (sub.name + "/" + found)
    return None


def _find_entry_direct(folder: Path) -> str | None:
    for sub in sorted((folder / "src").glob("*/server.py")) if (folder / "src").is_dir() else []:
        if sub.is_file():
            return sub.relative_to(folder).as_posix()
    candidates = [
        folder / "main.py",
        folder / "server.py",
        folder / "src" / "server.py",
    ]
    for c in candidates:
        if c.is_file():
            return c.relative_to(folder).as_posix()
    for bridge in sorted(folder.glob("*_bridge.py")):
        if bridge.is_file():
            return bridge.relative_to(folder).as_posix()
    return None