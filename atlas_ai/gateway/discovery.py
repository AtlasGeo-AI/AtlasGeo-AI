# ==============================================================================
# SCRIPT_ID: gateway_discovery
# DESCRIPTION: Descubrimiento hibrido de componentes del gateway (Fase 4).
#   Escanea DOS origenes para cada tipo de componente y etiqueta su procedencia:
#     - MCPs  : builtin_mcps/ (fabrica) + ~/.atlasai/mcps/ (usuario).
#     - Skills: builtin_skills/ (fabrica) + ~/.atlasai/skills/ (usuario).
#   get_server_registry() y la tool local list_components agregan ambos origenes.
# INPUTS: {"none": "solo escaneo de directorios" }
# OUTPUTS: {"dict": "inventario {mcps, skills} con origen y path"}
# DEPENDENCIES: [atlas_ai.paths, pathlib]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

import shutil
from pathlib import Path

from atlas_ai.paths import (
    builtin_mcps_dir,
    builtin_skills_dir,
    user_mcps_dir,
    user_skills_dir,
)

ORIGEN_FABRICA = "builtin"
ORIGEN_USUARIO = "user"

# Carpetas que nunca son el repo real de un MCP (runtime o de terceros).
_NON_REPO_DIRS = {"logs", "log", "node_modules", ".venv", "venv", "__pycache__",
                  ".git", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".tox", ".idea"}


def _looks_like_repo(folder: Path) -> bool:
    """True si la carpeta parece el repo real de un MCP (entry o manifest)."""
    if (folder / "main.py").is_file() or (folder / "server.py").is_file():
        return True
    if (folder / "pyproject.toml").is_file() or (folder / "requirements.txt").is_file():
        return True
    if (folder / "src").is_dir():
        return any((folder / "src").glob("*/server.py"))
    return False


def _find_nested_repo(folder: Path) -> Path | None:
    """Busca un subdirectorio que sea el repo real (p. ej. .X_download)."""
    for sub in sorted(folder.iterdir()):
        if not sub.is_dir() or sub.name in _NON_REPO_DIRS:
            continue
        if _looks_like_repo(sub):
            return sub
    return None


def _flatten_nested_clone(root: Path) -> None:
    """Aplana clones anidados ('.X_download' o similar) dentro de root.

    Si root ya es el repo, no toca nada. Si root solo contiene un subdirectorio
    que es el repo, sube su contenido a la raiz. Idempotente.

    MUTA el disco (mueve y borra): lo usa SOLO la instalacion (tools/mcp_mgr);
    discover_mcps() es de solo lectura y NO lo invoca.
    """
    if not root.is_dir() or _looks_like_repo(root):
        return
    repo = _find_nested_repo(root)
    if repo is None:
        return
    for item in list(repo.iterdir()):
        dest = root / item.name
        if dest.exists():
            if dest.is_dir():
                shutil.rmtree(dest, ignore_errors=True)
            else:
                dest.unlink(missing_ok=True)
        shutil.move(str(item), str(dest))
    shutil.rmtree(repo, ignore_errors=True)


def _scan_dir(root: Path) -> list[Path]:
    """Devuelve las subcarpetas directas de un directorio (ordenadas)."""
    if not root.is_dir():
        return []
    return sorted(p for p in root.iterdir() if p.is_dir())


def discover_mcps() -> dict[str, dict]:
    """Inventario de MCPs de ambos origenes (builtin + usuario).

    Cada entrada: {"origen": "builtin"|"user", "path": str}. Solo carpetas con
    un entry point reconocible (main.py/server.py o src/<algo>/server.py).
    """
    found: dict[str, dict] = {}
    for root, origen in (
        (builtin_mcps_dir(), ORIGEN_FABRICA),
        (user_mcps_dir(), ORIGEN_USUARIO),
    ):
        for folder in _scan_dir(root):
            # Solo lectura: aplanar clones anidados (mueve/borra archivos) es
            # trabajo de la instalacion (tools/mcp_mgr), no del descubrimiento.
            entry = _detect_entry(folder)
            if entry is None:
                continue
            found[folder.name] = {
                "origen": origen,
                "path": str(folder),
                "entry": entry,
            }
    return found


def discover_skills() -> dict[str, dict]:
    """Inventario de skills de ambos origenes (builtin + usuario).

    Cada entrada: {"origen": "builtin"|"user", "path": str,
                   "files": [archivos markdown relativos]}.
    """
    found: dict[str, dict] = {}
    for root, origen in (
        (builtin_skills_dir(), ORIGEN_FABRICA),
        (user_skills_dir(), ORIGEN_USUARIO),
    ):
        for folder in _scan_dir(root):
            files = sorted(
                str(p.relative_to(folder)).replace("\\", "/")
                for p in folder.rglob("*.md")
            )
            if not files:
                continue
            found[folder.name] = {
                "origen": origen,
                "path": str(folder),
                "files": files,
            }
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