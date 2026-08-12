# ==============================================================================
# SCRIPT_ID: gateway_workspace
# DESCRIPTION: Gestión de workspaces de AtlasAI. Un workspace es una carpeta de
#   proyecto donde el usuario trabaja: Atlas escanea la carpeta recursivamente
#   (SIN LLM, sin tokens) y guarda un catálogo en disco (workspace_index/)
#   clasificado por categoría: bases de datos espaciales, vectores, rasters,
#   proyectos QGIS, scripts y documentos. El LLM consulta ese catálogo con
#   workspace_list/workspace_catalog y usa las rutas directamente en las tools
#   de QGIS/SpatiaLite/sandbox.
# INPUTS: {"name": "str nombre del workspace", "path": "str ruta de la carpeta"}
# OUTPUTS: {"dict": "catálogo clasificado {categoría: [{path, size}]}"}
# DEPENDENCIES: [pathlib, cli.config_store]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from atlas_ai.paths import workspace_dir

INDEX_DIR = workspace_dir()

# Prioridad: un archivo entra en UNA sola categoría (la primera que coincida).
CATEGORIES: dict[str, set[str]] = {
    "bases_datos_espaciales": {".gpkg", ".sqlite", ".sqlite3", ".db", ".spatialite"},
    "rasters": {".tif", ".tiff", ".img", ".asc", ".vrt", ".jp2", ".j2k", ".dem", ".nc", ".adf", ".ers"},
    "vectores": {".shp", ".dbf", ".geojson", ".geojsonl", ".kml", ".kmz", ".gml", ".tab", ".fgb"},
    "proyectos_qgis": {".qgz", ".qgs", ".qml"},
    "scripts": {".py"},
    "documentos": {".pdf", ".docx", ".xlsx", ".csv", ".md", ".txt"},
}

EXCLUDED_DIRS = {".git", ".venv", "node_modules", "__pycache__", "workspace_index", "graphify-out"}

CATEGORY_ORDER = [
    "bases_datos_espaciales",
    "vectores",
    "rasters",
    "proyectos_qgis",
    "scripts",
    "documentos",
    "otros",
]


def _slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9_]+", "_", name.strip().lower()).strip("_") or "workspace"


def _category_for(ext: str) -> str:
    for cat, exts in CATEGORIES.items():
        if ext in exts:
            return cat
    return "otros"


def scan_folder(root: Path) -> dict[str, list[dict[str, Any]]]:
    """Escanea recursivamente la carpeta y clasifica cada archivo encontrado."""
    import os

    root = root.resolve()
    catalog: dict[str, list[dict[str, Any]]] = {cat: [] for cat in CATEGORY_ORDER}
    for dirpath, dirnames, filenames in os.walk(root, onerror=lambda _e: None):
        dirnames[:] = [d for d in dirnames if d not in EXCLUDED_DIRS]
        for fname in filenames:
            ext = Path(fname).suffix.lower()
            cat = _category_for(ext)
            fpath = Path(dirpath) / fname
            try:
                size = fpath.stat().st_size
            except OSError:
                size = 0
            rel = str(fpath.relative_to(root))
            catalog[cat].append({"path": rel, "size": size})
    for cat in catalog:
        catalog[cat].sort(key=lambda f: f["path"])
    return catalog


# ---------------------------------------------------------------------------
# Índice de workspaces (metadatos en atlas_config.json + catálogo en disco)
# ---------------------------------------------------------------------------


def _config() -> dict[str, Any]:
    try:
        from atlas_ai.cli.config_store import AtlasConfig

        return AtlasConfig().load()
    except Exception:  # noqa: BLE001
        return {}


def catalog_path(name: str) -> Path:
    return INDEX_DIR / f"{_slugify(name)}.json"


def _counts(catalog: dict[str, list[dict[str, Any]]]) -> dict[str, int]:
    return {cat: len(files) for cat, files in catalog.items()}


def add_workspace(name: str, path: str, *, refresh: bool = True) -> dict[str, Any]:
    """Registra un workspace y (por defecto) lo escanea de inmediato."""
    from atlas_ai.cli.config_store import AtlasConfig

    if not name or not name.strip():
        raise ValueError("nombre de workspace requerido (ej. mi_proyecto)")

    root = Path(path)
    if not root.is_absolute():
        root = (BASE_DIR / root).resolve()
    if not root.is_dir():
        raise FileNotFoundError(f"carpeta no encontrada: {root}")

    slug = _slugify(name)
    data = {}
    if refresh:
        data = scan_folder(root)
        INDEX_DIR.mkdir(parents=True, exist_ok=True)
        (INDEX_DIR / f"{slug}.json").write_text(
            json.dumps(
                {"name": name, "path": str(root), "scanned_at": _now(), "catalog": data},
                indent=2,
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
    AtlasConfig().register_workspace(
        name, path=str(root), slug=slug, counts=_counts(data), scanned_at=_now() if refresh else ""
    )
    return {"workspace": name, "path": str(root), "counts": _counts(data)}


def refresh_workspace(name: str) -> dict[str, Any]:
    from atlas_ai.cli.config_store import AtlasConfig

    cfg = AtlasConfig()
    entry = cfg.list_workspaces().get(name)
    if not entry:
        raise KeyError(f"workspace no registrado: {name}")
    data = scan_folder(Path(entry["path"]))
    INDEX_DIR.mkdir(parents=True, exist_ok=True)
    (INDEX_DIR / f"{entry['slug']}.json").write_text(
        json.dumps(
            {"name": name, "path": entry["path"], "scanned_at": _now(), "catalog": data},
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    cfg.update_workspace_counts(name, _counts(data), _now())
    return {"workspace": name, "counts": _counts(data)}


def get_catalog(name: str) -> dict[str, Any]:
    """Devuelve el catálogo cacheado (ruta relativa + tamaño por categoría)."""
    from atlas_ai.cli.config_store import AtlasConfig

    entry = AtlasConfig().list_workspaces().get(name)
    if not entry:
        raise KeyError(f"workspace no registrado: {name}")
    cache = catalog_path(name)
    if not cache.is_file():
        raise FileNotFoundError(
            f"workspace '{name}' sin catálogo (escaneado). Ejecuta 'atlas-ai rescan-workspace {name}'"
        )
    data = json.loads(cache.read_text(encoding="utf-8"))
    return data


def list_workspaces() -> dict[str, dict[str, Any]]:
    from atlas_ai.cli.config_store import AtlasConfig

    return AtlasConfig().list_workspaces()


def remove_workspace(name: str) -> bool:
    import contextlib

    from atlas_ai.cli.config_store import AtlasConfig

    cfg = AtlasConfig()
    entry = cfg.list_workspaces().get(name)
    if not entry:
        return False
    cache = catalog_path(entry.get("slug", name))
    with contextlib.suppress(OSError):
        cache.unlink(missing_ok=True)
    return cfg.unregister_workspace(name)


def _now() -> str:
    from datetime import datetime

    return datetime.now().isoformat(timespec="seconds")
