"""Skills geoespaciales (.md): descubrimiento, lectura segura y registro como prompts MCP."""

import os
from pathlib import Path

from src.setting.config import PATH_SKILLS, USER_SKILLS_PATH

def get_all_skills():
    """Helper to recursively find all .md files in PATH_SKILLS and USER_SKILLS_PATH."""
    all_skills = []
    seen = set()
    for base_path, origen in ((PATH_SKILLS, "builtin"), (USER_SKILLS_PATH, "user")):
        if not os.path.exists(base_path):
            continue
        for root, _, files in os.walk(base_path):
            for file in files:
                if file.endswith(".md"):
                    full_path = os.path.join(root, file)
                    rel_path = os.path.relpath(full_path, base_path).replace("\\", "/")
                    if rel_path not in seen:
                        seen.add(rel_path)
                        all_skills.append({
                            "name": file[:-3],
                            "rel_path": rel_path,
                            "full_path": full_path,
                            "origen": origen
                        })
    return all_skills


def list_all() -> dict:
    """Todas las skills disponibles (builtin primero, luego las del usuario)."""
    skills = get_all_skills()
    if not skills:
        return {"skills": [], "message": "No skills found."}

    return {
        "skills": [
            {"name": s["name"], "path": s["rel_path"], "origen": s["origen"]} for s in skills
        ]
    }


def read(skill_path: str) -> dict:
    """Instrucciones de una skill por su ruta relativa; solo .md dentro de las carpetas base (sin path traversal)."""
    # Mismo orden que list_skills (builtin primero). Solo .md dentro de la carpeta base (sin path traversal).
    if not str(skill_path).lower().endswith(".md"):
        return {"error": f"Skill at '{skill_path}' no encontrado."}
    for base in (PATH_SKILLS, USER_SKILLS_PATH):
        root = Path(base).resolve()
        try:
            candidate = (root / skill_path).resolve()
            inside = candidate.is_relative_to(root)
        except (OSError, ValueError):
            continue
        if inside and candidate.is_file():
            return {"skill_path": skill_path, "instructions": candidate.read_text(encoding="utf-8")}

    return {"error": f"Skill at '{skill_path}' no encontrado."}


def register_prompts(mcp):
    """Load all .md files in the skills directory and register them as MCP Prompts.

    This allows Claude to discover complex workflows natively without hardcoding
    them inside the server script.
    """
    skills = get_all_skills()

    for skill in skills:
        skill_name = skill["name"]
        filepath = skill["full_path"]

        # Unique name for prompt if nested to avoid collisions
        # e.g. "spectral_analysis_fire_severity"
        prompt_name = skill["rel_path"].replace("/", "_").replace(".md", "").lower()

        # Closure to bind the specific name and path per loop iteration
        def _bind_prompt(name=prompt_name, path=filepath, display_name=skill_name):
            @mcp.prompt(
                name,
                description=f"Ejecuta el Skill geoespacial: {display_name.replace('_', ' ')}",
            )
            def dynamic_prompt() -> str:
                with open(path, encoding="utf-8") as f:
                    return f.read()

        _bind_prompt()
