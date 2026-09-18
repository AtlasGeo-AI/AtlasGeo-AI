# ==============================================================================
# SCRIPT_ID: cli_projects
# DESCRIPTION: Proyectos de AtlasAI = workspaces registrados. Cuando el usuario
#   registra un workspace, Atlas guarda DENTRO de la carpeta del proyecto:
#     - .atlas/catalog.json : catálogo (rastreo portable, viaja con el proyecto).
#     - .atlas/ATLAS.md     : mapa legible de los archivos (por categoría).
#   El registro maestro es ÚNICO: ~/.atlasai/workspace/workspaces.json
#   (config_store). NO se genera projects.json (duplicado) ni atlas.json:
#   no se duplica estado. Disponible en la vista CLI (atlas-ai project
#   list/resume) y en la WebUI (pestaña Proyectos). Sin LLM.
# INPUTS: {"name": "str nombre del proyecto", "path": "str ruta absoluta"}
# OUTPUTS: {"dict": "ficha del proyecto registrado/consultado"}
# DEPENDENCIES: [pathlib, json, tools.config_store]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from atlas_ai.paths import user_home
from atlas_ai.tools.config_store import AtlasConfig

ATLAS_DIR = ".atlas"
ATLAS_MD = "ATLAS.md"
# Legacy: atlas.json se generaba antes como metadatos duplicados. Ya no se
# crea; si quedó de una versión anterior se elimina al registrar/rescanear.
ATLAS_JSON = "atlas.json"
# Legacy: registro maestro duplicado (~/.atlasai/projects.json). Ya no se
# escribe; si existe se migra una sola vez a workspaces.json y se elimina.
LEGACY_PROJECTS_JSON = user_home() / "projects.json"

CATEGORY_LABELS = {
    "bases_datos_espaciales": "Bases de datos espaciales",
    "vectores": "Vectores",
    "rasters": "Rasters",
    "nubes_puntos": "Nubes de puntos (LiDAR)",
    "imagenes": "Imágenes",
    "proyectos_qgis": "Proyectos QGIS",
    "scripts": "Scripts",
    "documentos": "Documentos",
    "otros": "Otros",
}


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9_]+", "_", name.strip().lower()).strip("_") or "workspace"


def _migrate_legacy_projects_register() -> None:
    """Migración única: si existe ~/.atlasai/projects.json (registro duplicado
    de la versión anterior), se fusiona en workspaces.json y se elimina."""
    old = LEGACY_PROJECTS_JSON
    if not old.exists():
        return
    try:
        data = json.loads(old.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return
    entries = data.get("projects", {}) if isinstance(data, dict) else {}
    if not isinstance(entries, dict):
        return
    cfg = AtlasConfig()
    existing = cfg.list_workspaces()
    for name, entry in entries.items():
        if name in existing or not isinstance(entry, dict):
            continue
        path = entry.get("path", "")
        if not path:
            continue
        counts = {
            str(k): int(v) for k, v in (entry.get("counts") or {}).items()
            if isinstance(v, (int, float))
        }
        cfg.register_workspace(
            name,
            path=str(path),
            slug=_slugify(name),
            counts=counts,
            scanned_at=entry.get("scanned_at", ""),
        )
    try:
        old.unlink(missing_ok=True)
    except OSError:
        pass


def atlas_directory(project_path: str | Path) -> Path:
    """Carpeta oculta .atlas/ dentro del proyecto."""
    return Path(project_path).resolve() / ATLAS_DIR


def render_atlas_md(name: str, path: str, catalog: dict[str, list[dict[str, Any]]],
                    scanned_at: str = "") -> str:
    """Genera el Markdown legible que mapea los archivos del proyecto."""
    lines = [
        f"# Proyecto: {name}",
        "",
        f"- **Ruta:** `{path}`",
        f"- **Escaneado:** `{scanned_at or _now()}`",
        f"- **Atlas:** `{atlas_directory(path)}`",
        "",
    ]
    total = 0
    for cat, files in catalog.items():
        if files:
            total += len(files)
    lines.append(f"**Total de archivos mapeados:** {total}")
    lines.append("")
    lines.append("## Resumen por categoría")
    lines.append("")
    lines.append("| Categoría | Archivos |")
    lines.append("|-----------|----------|")
    for cat, files in catalog.items():
        if files:
            lines.append(f"| {CATEGORY_LABELS.get(cat, cat)} | {len(files)} |")
    lines.append("")
    for cat, files in catalog.items():
        if not files:
            continue
        lines.append(f"## {CATEGORY_LABELS.get(cat, cat)}")
        lines.append("")
        for f in files:
            size = int(f.get("size", 0))
            size_str = _human(size)
            lines.append(f"- `{f.get('path', '')}` ({size_str})")
        lines.append("")
    return "\n".join(lines)


def _human(size: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return str(size)


def _meta(name: str, entry: dict[str, Any]) -> dict[str, Any]:
    """Ficha del proyecto desde una entrada del registro único de workspaces."""
    path = str(entry.get("path", ""))
    return {
        "name": name,
        "path": path,
        "atlas_dir": str(Path(path).resolve() / ATLAS_DIR) if path else "",
        "scanned_at": entry.get("scanned_at", ""),
        "counts": entry.get("counts", {}),
    }


def register(name: str, path: str, catalog: dict[str, list[dict[str, Any]]],
             scanned_at: str = "") -> dict[str, Any]:
    """Escribe .atlas/ATLAS.md dentro del proyecto y asegura la ficha en el
    registro único de workspaces (workspaces.json). NO genera atlas.json."""
    _migrate_legacy_projects_register()
    root = Path(path).resolve()
    at_dir = atlas_directory(root)
    at_dir.mkdir(parents=True, exist_ok=True)

    md = render_atlas_md(name, str(root), catalog, scanned_at)
    (at_dir / ATLAS_MD).write_text(md + "\n", encoding="utf-8")

    # atlas.json ya no se genera; limpia la copia vieja si quedó.
    (at_dir / ATLAS_JSON).unlink(missing_ok=True)

    counts = {cat: len(files) for cat, files in catalog.items()}
    cfg = AtlasConfig()
    prev = cfg.list_workspaces().get(name) or {}
    cfg.register_workspace(
        name,
        path=str(root),
        slug=prev.get("slug") or _slugify(name),
        counts=counts,
        scanned_at=scanned_at or prev.get("scanned_at") or _now(),
        origen=prev.get("origen", ""),
    )
    return _meta(name, cfg.list_workspaces()[name])


def list() -> list[dict[str, Any]]:
    """Lista todos los proyectos registrados (para retomar sin recargar)."""
    _migrate_legacy_projects_register()
    reg = AtlasConfig().list_workspaces()
    return [_meta(k, v) for k, v in sorted(reg.items())]


def get(name: str) -> dict[str, Any] | None:
    _migrate_legacy_projects_register()
    entry = AtlasConfig().list_workspaces().get(name)
    if entry is None:
        return None
    return _meta(name, entry)


def resume(name: str) -> dict[str, Any]:
    """Devuelve la ficha + el contenido Markdown del mapa del proyecto."""
    entry = get(name)
    if entry is None:
        return {"project": name, "estado": "no_registrado"}
    md_path = Path(entry["atlas_dir"]) / ATLAS_MD
    markdown = md_path.read_text(encoding="utf-8") if md_path.exists() else ""
    entry["markdown"] = markdown
    entry["md_path"] = str(md_path)
    return entry


def remove(name: str) -> bool:
    _migrate_legacy_projects_register()
    return AtlasConfig().unregister_workspace(name)
