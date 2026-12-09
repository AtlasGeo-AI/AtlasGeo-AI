# ==============================================================================
# SCRIPT_ID: tools_skills
# DESCRIPTION: Skills .md de AtlasGeo (de fabrica en builtin_skills/ y del usuario en ~/.atlasgeo/skills/): las
#   encuentra, las lista y lee una de forma segura (solo .md dentro de sus carpetas). Lo usan las tools
#   list_skills/read_skill del gateway, para cualquier servidor, y el inventario de componentes.
# INPUTS: {"skill": "str ruta relativa (<carpeta>/<archivo>.md) o name del frontmatter"}
# OUTPUTS: {"dict": "lista de skills con su origen, o las instrucciones de una"}
# DEPENDENCIES: [atlasgeo_ai.paths, atlasgeo_ai.tools.skill_kb]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from atlasgeo_ai.paths import builtin_skills_dir, user_skills_dir
from atlasgeo_ai.tools import skill_kb

ORIGIN_BUILTIN = "builtin"
ORIGIN_USER = "user"


@dataclass(frozen=True)
class SkillFile:
    name: str           # `name` del frontmatter o, sin el, el nombre del archivo
    rel_path: str       # relativa a la carpeta de su origen, con "/"
    origin: str
    path: Path


def roots() -> tuple[tuple[Path, str], ...]:
    """Carpetas de skills en orden de prioridad: las de fabrica antes que las del usuario."""
    return (builtin_skills_dir(), ORIGIN_BUILTIN), (user_skills_dir(), ORIGIN_USER)


def _name(path: Path) -> str:
    try:
        meta = skill_kb.frontmatter(path.read_text(encoding="utf-8-sig", errors="replace"))
    except OSError:
        meta = {}
    return str(meta.get("name") or path.stem)


def iter_skills() -> Iterator[SkillFile]:
    """Cada skill una sola vez: si una ruta relativa existe en los dos origenes, gana la de fabrica."""
    seen: set[str] = set()
    for root, origin in roots():
        if not root.is_dir():
            continue
        for path in sorted(root.rglob("*.md")):
            if path.name.upper() in skill_kb.NON_SKILL_FILES:
                continue
            rel = path.relative_to(root).as_posix()
            if rel in seen:
                continue
            seen.add(rel)
            yield SkillFile(_name(path), rel, origin, path)


def list_all() -> dict[str, Any]:
    found = [{"name": s.name, "path": s.rel_path, "origen": s.origin} for s in iter_skills()]
    if not found:
        return {"skills": [], "message": "No hay skills instaladas."}
    return {"skills": found}


def _inside(root: Path, rel: str) -> Path | None:
    """Archivo `rel` dentro de `root`, o None si no existe o se sale de la carpeta (path traversal)."""
    try:
        base = root.resolve()
        candidate = (base / rel).resolve()
    except (OSError, ValueError):
        return None
    return candidate if candidate.is_relative_to(base) and candidate.is_file() else None


def resolve(skill: str) -> Path | None:
    """Archivo de una skill por su ruta relativa (.md) o por su `name`."""
    skill = str(skill or "").strip()
    if skill.lower().endswith(".md"):
        return next((p for root, _ in roots() if (p := _inside(root, skill))), None)
    return next((s.path for s in iter_skills() if s.name == skill), None)


def read(skill: str) -> dict[str, Any]:
    path = resolve(skill)
    if path is None:
        return {"error": f"Skill '{skill}' no encontrada: usa una ruta o un name de list_skills."}
    return {"skill_path": skill, "instructions": path.read_text(encoding="utf-8-sig")}
