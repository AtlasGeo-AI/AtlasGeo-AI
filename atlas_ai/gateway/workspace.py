# ==============================================================================
# SCRIPT_ID: gateway_workspace
# DESCRIPTION: Gestión de workspaces de AtlasAI. Un workspace es una carpeta de
#   proyecto donde el usuario trabaja. Atlas escanea la carpeta recursivamente
#   (SIN LLM, sin tokens) y guarda el catálogo DENTRO de la propia carpeta del
#   usuario en `.atlas/catalog.json` (rastreo portable, viaja con el proyecto).
#   El perfil ~/.atlasai guarda SOLO el registro ligero: nombre, ruta, slugs,
#   conteos por categoría y fecha de escaneo (atlas_config.json). El LLM
#   consulta ese catálogo con workspace_list/workspace_catalog y usa las rutas
#   directamente en las tools de QGIS/SpatiaLite/sandbox.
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

from atlas_ai.paths import repo_root, workspace_dir

BASE_DIR = repo_root()
LEGACY_INDEX_DIR = workspace_dir()  # solo compat: lectura de workspaces viejos

# Rastreo dentro de la propia carpeta del workspace (viaja con el proyecto).
ATLAS_DIR = ".atlas"
CATALOG_FILE = "catalog.json"

# Prioridad: un archivo entra en UNA sola categoría (la primera que coincida).
CATEGORIES: dict[str, set[str]] = {
    "bases_datos_espaciales": {".gpkg", ".sqlite", ".sqlite3", ".db", ".spatialite"},
    "rasters": {".tif", ".tiff", ".img", ".asc", ".vrt", ".jp2", ".j2k", ".dem", ".nc", ".adf", ".ers"},
    "vectores": {".shp", ".dbf", ".geojson", ".geojsonl", ".kml", ".kmz", ".gml", ".tab", ".fgb"},
    "nubes_puntos": {".las", ".laz", ".e57", ".ply", ".xyz", ".pts"},
    "imagenes": {".jpg", ".jpeg", ".png"},
    "proyectos_qgis": {".qgz", ".qgs", ".qml"},
    "scripts": {".py"},
    "documentos": {".pdf", ".docx", ".xlsx", ".csv", ".md", ".txt"},
}

EXCLUDED_DIRS = {".git", ".venv", "node_modules", "__pycache__",
                 ".atlas", "workspace_index", "graphify-out"}

CATEGORY_ORDER = [
    "bases_datos_espaciales",
    "vectores",
    "rasters",
    "nubes_puntos",
    "imagenes",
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
# Ãndice de workspaces (metadatos en atlas_config.json + catÃ¡logo en disco)
# ---------------------------------------------------------------------------


def _config() -> dict[str, Any]:
    try:
        from atlas_ai.tools.config_store import AtlasConfig

        return AtlasConfig().load()
    except Exception:  # noqa: BLE001
        return {}


def _workspace_root(name: str) -> Path:
    """Ruta real de la carpeta del workspace (para el rastreo portable)."""
    from atlas_ai.tools.config_store import AtlasConfig

    entry = AtlasConfig().list_workspaces().get(name)
    if not entry:
        raise KeyError(f"workspace no registrado: {name}")
    root = Path(entry["path"])
    return root if root.is_absolute() else (BASE_DIR / root).resolve()


def catalog_path(name: str) -> Path:
    """Ruta del catálogo DENTRO de la carpeta del workspace (.atlas/catalog.json)."""
    return _workspace_root(name) / ATLAS_DIR / CATALOG_FILE


def legacy_catalog_path(name: str) -> Path:
    """Compat: ruta del catálogo en el perfil (~/.atlasai/workspace/<slug>.json)."""
    return LEGACY_INDEX_DIR / f"{_slugify(name)}.json"


def _counts(catalog: dict[str, list[dict[str, Any]]]) -> dict[str, int]:
    return {cat: len(files) for cat, files in catalog.items()}


def add_workspace(name: str, path: str, *, refresh: bool = True, create: bool = False,
                  origen: str = "") -> dict[str, Any]:
    """Registra un workspace y (por defecto) lo escanea de inmediato.

    El catálogo (mapeo de archivos) se escribe DENTRO de la carpeta del usuario
    en `.atlas/catalog.json`; el perfil ~/.atlasai solo guarda el registro ligero
    (nombre, ruta, conteos, fecha). Si `create=True` y la carpeta no existe,
    Atlas la crea (incluyendo la estructura interna prevista para un proyecto).
    `origen` etiqueta el registro: "creado" (Atlas lo creó) o "mapeado"
    (directorio externo del usuario).
    """
    from atlas_ai.tools.config_store import AtlasConfig

    if not name or not name.strip():
        raise ValueError("nombre de workspace requerido (ej. mi_proyecto)")

    root = Path(path)
    if not root.is_absolute():
        root = (BASE_DIR / root).resolve()
    if create:
        if root.exists() and root.is_dir() and root.name.lower() != name.lower():
            root = root / name
        root.mkdir(parents=True, exist_ok=True)
    if not root.is_dir():
        raise FileNotFoundError(f"carpeta no encontrada: {root}")

    slug = _slugify(name)
    data = {}
    if refresh:
        data = scan_folder(root)
        _write_catalog(name, root, data)

    AtlasConfig().register_workspace(
        name, path=str(root), slug=slug, counts=_counts(data),
        scanned_at=_now() if refresh else "", origen=origen,
    )
    return {"workspace": name, "path": str(root), "counts": _counts(data)}


def _write_catalog(name: str, root: Path, catalog: dict[str, list[dict[str, Any]]]) -> Path:
    """Persiste el catálogo en `.atlas/catalog.json` dentro del workspace."""
    target = (root / ATLAS_DIR / CATALOG_FILE).resolve()
    try:
        target.relative_to(root.resolve())
    except ValueError:
        raise ValueError("ruta de catálogo fuera del workspace") from None
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(
            {"name": name, "path": str(root), "scanned_at": _now(), "catalog": catalog},
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    return target


def refresh_workspace(name: str) -> dict[str, Any]:
    from atlas_ai.tools.config_store import AtlasConfig

    cfg = AtlasConfig()
    entry = cfg.list_workspaces().get(name)
    if not entry:
        raise KeyError(f"workspace no registrado: {name}")
    root = Path(entry["path"])
    if not root.is_absolute():
        root = (BASE_DIR / root).resolve()
    data = scan_folder(root)
    _write_catalog(name, root, data)
    cfg.update_workspace_counts(name, _counts(data), _now())
    return {"workspace": name, "counts": _counts(data)}


def get_catalog(name: str) -> dict[str, Any]:
    """Devuelve el catálogo (guardado en `.atlas/catalog.json` del workspace).

    Compat: si el workspace es viejo y su catálogo aún vive en el perfil
    (~/.atlasai/workspace/<slug>.json), lo lee y lo migra a la carpeta.
    """
    from atlas_ai.tools.config_store import AtlasConfig

    entry = AtlasConfig().list_workspaces().get(name)
    if not entry:
        raise KeyError(f"workspace no registrado: {name}")
    cache = catalog_path(name)
    if cache.is_file():
        data = json.loads(cache.read_text(encoding="utf-8"))
    else:
        legacy = legacy_catalog_path(name)
        if not legacy.is_file():
            raise FileNotFoundError(
                f"workspace '{name}' sin catálogo. Ejecuta 'atlas-ai rescan-workspace {name}'"
            )
        data = json.loads(legacy.read_text(encoding="utf-8"))
        try:
            _write_catalog(name, Path(entry["path"]), data.get("catalog", {}))
        except Exception:  # noqa: BLE001
            pass
    return data


def list_workspaces() -> dict[str, dict[str, Any]]:
    from atlas_ai.tools.config_store import AtlasConfig

    return AtlasConfig().list_workspaces()


def active_workspaces() -> list[str]:
    """Workspaces ACTIVOS del perfil (varios). Foco de trabajo global."""
    from atlas_ai.tools.config_store import AtlasConfig

    return AtlasConfig().get_active_workspaces()


def focus_workspace() -> str:
    """Foco de ESTE proceso/cliente LLM: la env ATLAS_WORKSPACE si está definida
    (aislamiento por cliente), si no el primer workspace activo global (''
    si no hay ninguno)."""
    import os

    env = (os.environ.get("ATLAS_WORKSPACE") or "").strip()
    if env:
        return env
    actives = active_workspaces()
    return actives[0] if actives else ""


def set_active_workspaces(names: list[str]) -> dict[str, Any]:
    """Define la lista de workspaces activos (validando que existan)."""
    from atlas_ai.tools.config_store import AtlasConfig

    return AtlasConfig().set_active_workspaces(names)


def active_workspace() -> str:
    """Compat: foco de este proceso (ATLAS_WORKSPACE o primer activo)."""
    return focus_workspace()


def set_active_workspace(name: str) -> bool:
    """Compat (modo single): activa solo `name` ('' desactiva todos)."""
    from atlas_ai.tools.config_store import AtlasConfig

    return AtlasConfig().set_active_workspace(name)


def remove_workspace(name: str) -> bool:
    import contextlib

    from atlas_ai.tools.config_store import AtlasConfig

    cfg = AtlasConfig()
    entry = cfg.list_workspaces().get(name)
    if not entry:
        return False
    # Quita el rastreo .atlas/catalog.json DENTRO de la carpeta (sin tocar datos).
    with contextlib.suppress(OSError, KeyError):
        catalog_path(name).unlink(missing_ok=True)
    # Compat: limpia el índice viejo del perfil si existiera.
    with contextlib.suppress(OSError):
        legacy_catalog_path(name).unlink(missing_ok=True)
    return cfg.unregister_workspace(name)


def _now() -> str:
    from datetime import datetime

    return datetime.now().isoformat(timespec="seconds")
