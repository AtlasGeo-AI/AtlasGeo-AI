# ==============================================================================
# SCRIPT_ID: cli_projects
# DESCRIPTION: Proyectos de AtlasGeo AI = workspaces registrados. Cuando el usuario
#   registra un workspace, AtlasGeo guarda DENTRO de la carpeta del proyecto:
#     - .atlasgeo/catalog.json : catálogo (rastreo portable, viaja con el proyecto).
#     - .atlasgeo/ATLASGEO.md     : mapa legible de los archivos (por categoría).
#   El registro maestro es ÚNICO: ~/.atlasgeo/workspace/workspaces.json
#   (config_store). NO se genera projects.json (duplicado) ni atlasgeo.json:
#   no se duplica estado. Disponible en la vista CLI (atlasgeo project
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

from atlasgeo_ai.paths import human_size, user_home
from atlasgeo_ai.tools.config_store import AtlasConfig

ATLASGEO_DIR = ".atlasgeo"
ATLASGEO_MD = "ATLASGEO.md"
# Legacy: atlasgeo.json se generaba antes como metadatos duplicados. Ya no se
# crea; si quedó de una versión anterior se elimina al registrar/rescanear.
ATLASGEO_JSON = "atlasgeo.json"
# Legacy: registro maestro duplicado (~/.atlasgeo/projects.json). Ya no se
# escribe; si existe se migra una sola vez a workspaces.json y se elimina.
# Perezoso: la ruta se calcula al usarla (no al importar). `LEGACY_PROJECTS_JSON` es solo un
# override opcional (tests); None = ~/.atlasgeo/projects.json del perfil actual.
LEGACY_PROJECTS_JSON: Path | None = None
MAX_FILES_PER_CATEGORY = 200      # tope de lineas por categoria en ATLASGEO.md (el catalogo completo vive en catalog.json)


def legacy_projects_json() -> Path:
    return Path(LEGACY_PROJECTS_JSON) if LEGACY_PROJECTS_JSON else user_home() / "projects.json"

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
    """Migración única: si existe ~/.atlasgeo/projects.json (registro duplicado
    de la versión anterior), se fusiona en workspaces.json y se elimina."""
    old = legacy_projects_json()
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


def atlasgeo_directory(project_path: str | Path) -> Path:
    """Carpeta oculta .atlasgeo/ dentro del proyecto."""
    return Path(project_path).resolve() / ATLASGEO_DIR


def render_atlasgeo_md(name: str, path: str, catalog: dict[str, list[dict[str, Any]]],
                    scanned_at: str = "") -> str:
    """Genera el Markdown legible que mapea los archivos del proyecto."""
    lines = [
        f"# Proyecto: {name}",
        "",
        f"- **Ruta:** `{path}`",
        f"- **Escaneado:** `{scanned_at or _now()}`",
        f"- **AtlasGeo:** `{atlasgeo_directory(path)}`",
    ]
    try:
        from atlasgeo_ai.gateway.workspace import read_workspace_meta

        wm = read_workspace_meta(path)
        if wm.get("utm_zone"):
            lines.append(f"- **Zona UTM de trabajo:** `{wm['utm_zone']}` (EPSG:{wm.get('epsg')}) — usa este CRS para áreas y distancias")
    except Exception:  # noqa: BLE001 - dato opcional
        pass
    lines.append("")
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
        for f in files[:MAX_FILES_PER_CATEGORY]:
            size = int(f.get("size", 0))
            lines.append(f"- `{f.get('path', '')}` ({human_size(size)})")
        if len(files) > MAX_FILES_PER_CATEGORY:
            lines.append(f"- ... y {len(files) - MAX_FILES_PER_CATEGORY} mas (ver .atlasgeo/catalog.json)")
        lines.append("")
    return "\n".join(lines)


def _meta(name: str, entry: dict[str, Any]) -> dict[str, Any]:
    """Ficha del proyecto desde una entrada del registro único de workspaces."""
    path = str(entry.get("path", ""))
    return {
        "name": name,
        "path": path,
        "atlasgeo_dir": str(Path(path).resolve() / ATLASGEO_DIR) if path else "",
        "scanned_at": entry.get("scanned_at", ""),
        "counts": entry.get("counts", {}),
    }


def register(name: str, path: str, catalog: dict[str, list[dict[str, Any]]],
             scanned_at: str = "") -> dict[str, Any]:
    """Escribe .atlasgeo/ATLASGEO.md dentro del proyecto y asegura la ficha en el
    registro único de workspaces (workspaces.json). NO genera atlasgeo.json."""
    _migrate_legacy_projects_register()
    root = Path(path).resolve()
    at_dir = atlasgeo_directory(root)
    at_dir.mkdir(parents=True, exist_ok=True)

    md = render_atlasgeo_md(name, str(root), catalog, scanned_at)
    (at_dir / ATLASGEO_MD).write_text(md + "\n", encoding="utf-8")

    # atlasgeo.json ya no se genera; limpia la copia vieja si quedó.
    (at_dir / ATLASGEO_JSON).unlink(missing_ok=True)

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
    md_path = Path(entry["atlasgeo_dir"]) / ATLASGEO_MD
    markdown = md_path.read_text(encoding="utf-8") if md_path.exists() else ""
    entry["markdown"] = markdown
    entry["md_path"] = str(md_path)
    return entry


def remove(name: str) -> bool:
    _migrate_legacy_projects_register()
    return AtlasConfig().unregister_workspace(name)
