# ==============================================================================
# SCRIPT_ID: gateway_workspace
# DESCRIPTION: Gestión de workspaces de AtlasGeo AI. Un workspace es una carpeta de
#   proyecto donde el usuario trabaja. AtlasGeo escanea la carpeta recursivamente
#   (SIN LLM, sin tokens) y guarda el catálogo DENTRO de la propia carpeta del
#   usuario en `.atlasgeo/catalog.json` (rastreo portable, viaja con el proyecto).
#   El perfil ~/.atlasgeo guarda SOLO el registro ligero: nombre, ruta, slugs,
#   conteos por categoría y fecha de escaneo (atlasgeo_config.json). El LLM
#   consulta ese catálogo con workspace_list/workspace_catalog y usa las rutas
#   directamente en las tools de QGIS/SpatiaLite/sandbox.
# INPUTS: {"name": "str nombre del workspace", "path": "str ruta de la carpeta"}
# OUTPUTS: {"dict": "catálogo clasificado {categoría: [{path, size}]}"}
# DEPENDENCIES: [pathlib, cli.config_store]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from atlasgeo_ai.gateway import session as _session
from atlasgeo_ai.paths import WORKSPACE_META_DIR_NAME, repo_root, workspace_dir, workspace_meta_dir

BASE_DIR = repo_root()
LEGACY_INDEX_DIR = workspace_dir()  # solo compat: lectura de workspaces viejos

# Rastreo dentro de la propia carpeta del workspace (viaja con el proyecto).
ATLASGEO_DIR = WORKSPACE_META_DIR_NAME
CATALOG_FILE = "catalog.json"
WORKSPACE_FILE = "workspace.json"   # ajustes del proyecto que viajan con la carpeta (zona UTM, origen...)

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
                 ".atlasgeo", "workspace_index"}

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


slugify = _slugify   # nombre publico para otros registros (Biblioteca global)


def _category_for(ext: str) -> str:
    for cat, exts in CATEGORIES.items():
        if ext in exts:
            return cat
    return "otros"


ENV_SCAN_MAX_FILES = "ATLASGEO_WORKSPACE_SCAN_MAX_FILES"
ENV_SCAN_MAX_DEPTH = "ATLASGEO_WORKSPACE_SCAN_MAX_DEPTH"
DEFAULT_SCAN_MAX_FILES = 200_000
DEFAULT_SCAN_MAX_DEPTH = 32


def _env_int(name: str, default: int) -> int:
    """Entero positivo del env; un valor mal escrito cae al default."""
    try:
        value = int((os.environ.get(name) or "").strip() or default)
    except ValueError:
        return default
    return value if value > 0 else default


def scan_folder_ex(root: Path) -> tuple[dict[str, list[dict[str, Any]]], bool]:
    """Escanea recursivamente la carpeta y clasifica cada archivo encontrado.

    Con tope de archivos (ATLASGEO_WORKSPACE_SCAN_MAX_FILES) y de profundidad
    (ATLASGEO_WORKSPACE_SCAN_MAX_DEPTH). Devuelve (catalogo, truncado)."""
    max_files = _env_int(ENV_SCAN_MAX_FILES, DEFAULT_SCAN_MAX_FILES)
    max_depth = _env_int(ENV_SCAN_MAX_DEPTH, DEFAULT_SCAN_MAX_DEPTH)
    root = root.resolve()
    catalog: dict[str, list[dict[str, Any]]] = {cat: [] for cat in CATEGORY_ORDER}
    total = 0
    truncated = False
    for dirpath, dirnames, filenames in os.walk(root, onerror=lambda _e: None):
        depth = 0 if Path(dirpath) == root else len(Path(dirpath).relative_to(root).parts)
        if depth >= max_depth:
            if dirnames:
                truncated = True
            dirnames[:] = []
        else:
            dirnames[:] = [d for d in dirnames if d not in EXCLUDED_DIRS]
        for fname in filenames:
            if total >= max_files:
                truncated = True
                break
            total += 1
            ext = Path(fname).suffix.lower()
            cat = _category_for(ext)
            fpath = Path(dirpath) / fname
            try:
                size = fpath.stat().st_size
            except OSError:
                size = 0
            rel = str(fpath.relative_to(root))
            catalog[cat].append({"path": rel, "size": size})
        if total >= max_files:
            truncated = truncated or bool(dirnames)
            break
    for cat in catalog:
        catalog[cat].sort(key=lambda f: f["path"])
    return catalog, truncated


def scan_folder(root: Path) -> dict[str, list[dict[str, Any]]]:
    """Escanea la carpeta (ver scan_folder_ex). Bloqueante: desde codigo async
    llamala con `asyncio.to_thread`."""
    return scan_folder_ex(root)[0]


# ---------------------------------------------------------------------------
# Ãndice de workspaces (metadatos en atlasgeo_config.json + catÃ¡logo en disco)
# ---------------------------------------------------------------------------


class UtmRequired(ValueError):
    """Crear o registrar un workspace exige indicar su zona UTM de trabajo."""


UTM_REQUIRED_MSG = ("La zona UTM de trabajo es obligatoria: indícala como número de zona (1-60) y hemisferio "
                    "(ej. 18S Lima, 50N Pekín, 30N Madrid) o como EPSG (32718, 32650).")


def parse_utm(value: Any) -> dict[str, Any]:
    """Normaliza la zona UTM (WGS84) que el usuario escribe. Acepta '18S', '18 sur', 'zona 19 norte',
    '32718' o 'EPSG:32718'. En 'NN' + letra la letra es el HEMISFERIO (S = sur, N = norte), como se
    usa en Peru. Devuelve {} si esta vacio; ValueError si no se entiende."""
    raw = str(value or "").strip()
    if not raw:
        return {}
    t = re.sub(r"\s+", "", raw.lower().replace("epsg:", "").replace("zona", "").replace("utm", ""))
    m = re.fullmatch(r"(32[67])(\d{2})", t)
    if m:
        hemi, zone = ("N" if m.group(1) == "326" else "S"), int(m.group(2))
    else:
        m = re.fullmatch(r"(\d{1,2})(s|sur|south|n|norte|north)", t)
        if not m:
            raise ValueError(
                f"zona UTM no reconocida: '{raw}'. Usa por ejemplo 18S (sur), 50N (norte) o un EPSG como 32718 / 32650."
            )
        zone, hemi = int(m.group(1)), ("S" if m.group(2).startswith("s") else "N")
    if not 1 <= zone <= 60:
        raise ValueError(f"la zona UTM debe estar entre 1 y 60 (recibido {zone})")
    epsg = (32600 if hemi == "N" else 32700) + zone
    return {"utm_zone": f"{zone}{hemi}", "epsg": epsg, "hemisphere": hemi, "zone": zone,
            "crs": f"WGS 84 / UTM zone {zone}{hemi}"}


def _atomic_write(path: Path, text: str) -> None:
    """Escritura atomica (tmp + replace) reutilizando el helper de config_store."""
    from atlasgeo_ai.tools.config_store import atomic_write_text

    atomic_write_text(path, text)


def _read_json_dict(path: Path) -> dict[str, Any] | None:
    """JSON dict de `path`, o None si falta, esta cortado o no es un objeto."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def workspace_file(root: Path | str) -> Path:
    return workspace_meta_dir(root) / WORKSPACE_FILE


def read_workspace_meta(root: Path | str) -> dict[str, Any]:
    return _read_json_dict(workspace_file(root)) or {}


def workspace_info(name: str | None) -> dict[str, Any] | None:
    """{name, path, epsg} de un workspace registrado (None si no existe): lo que usan las recetas y las tools que
    guardan en un workspace."""
    from atlasgeo_ai.gateway.pathguard import workspace_roots

    root = workspace_roots().get(name) if name else None
    if root is None:
        return None
    epsg = read_workspace_meta(root).get("epsg")
    return {"name": name, "path": str(root), "epsg": int(epsg) if str(epsg or "").isdigit() else None}


def write_workspace_meta(root: Path | str, **fields: Any) -> dict[str, Any]:
    """Mezcla `fields` en `.atlasgeo/workspace.json` del workspace (lo crea si falta)."""
    meta = read_workspace_meta(root)
    meta.update({k: v for k, v in fields.items() if v is not None})
    target = workspace_file(root)
    _atomic_write(target, json.dumps(meta, indent=2, ensure_ascii=False) + "\n")
    return meta


def set_workspace_utm(name: str, utm_zone: str) -> dict[str, Any]:
    """Cambia (o con '' quita) la zona UTM de un workspace: archivo del proyecto + registro del perfil."""
    from atlasgeo_ai.tools.config_store import AtlasConfig

    info = parse_utm(utm_zone)
    root = _workspace_root(name)
    meta = write_workspace_meta(root, utm_zone=info.get("utm_zone", ""), epsg=info.get("epsg", ""),
                                hemisphere=info.get("hemisphere", ""))
    AtlasConfig().update_workspace_fields(name, utm_zone=info.get("utm_zone", ""), epsg=info.get("epsg", ""))
    return {"workspace": name, **info, "file": str(workspace_file(root)), "meta": meta}


def _workspace_root(name: str) -> Path:
    """Ruta real de la carpeta del workspace (para el rastreo portable)."""
    from atlasgeo_ai.tools.config_store import AtlasConfig

    entry = AtlasConfig().list_workspaces().get(name)
    if not entry:
        raise KeyError(f"workspace no registrado: {name}")
    root = Path(entry["path"])
    return root if root.is_absolute() else (BASE_DIR / root).resolve()


def catalog_path(name: str) -> Path:
    """Ruta del catálogo DENTRO de la carpeta del workspace (.atlasgeo/catalog.json)."""
    return workspace_meta_dir(_workspace_root(name)) / CATALOG_FILE


def legacy_catalog_path(name: str) -> Path:
    """Compat: ruta del catálogo en el perfil (~/.atlasgeo/workspace/<slug>.json)."""
    return LEGACY_INDEX_DIR / f"{_slugify(name)}.json"


def _counts(catalog: dict[str, list[dict[str, Any]]]) -> dict[str, int]:
    return {cat: len(files) for cat, files in catalog.items()}


def add_workspace(name: str, path: str, *, refresh: bool = True, create: bool = False,
                  origen: str = "", utm_zone: str = "", require_utm: bool = False) -> dict[str, Any]:
    """Registra un workspace y (por defecto) lo escanea de inmediato.

    El catálogo (mapeo de archivos) se escribe DENTRO de la carpeta del usuario
    en `.atlasgeo/catalog.json`; el perfil ~/.atlasgeo solo guarda el registro ligero
    (nombre, ruta, conteos, fecha). Si `create=True` y la carpeta no existe,
    AtlasGeo la crea (incluyendo la estructura interna prevista para un proyecto).
    `origen` etiqueta el registro: "creado" (AtlasGeo lo creó) o "mapeado"
    (directorio externo del usuario).
    """
    from atlasgeo_ai.tools.config_store import AtlasConfig

    if not name or not name.strip():
        raise ValueError("nombre de workspace requerido (ej. mi_proyecto)")

    root = Path(path)
    if not root.is_absolute():
        root = (BASE_DIR / root).resolve()
    if require_utm and not parse_utm(utm_zone):          # antes de crear nada en disco
        final = root / name if (create and root.is_dir() and root.name.lower() != name.lower()) else root
        if not read_workspace_meta(final).get("utm_zone"):
            raise UtmRequired(UTM_REQUIRED_MSG)
    if create:
        # `name` se une a la ruta: sin separadores ni '..' (si no, "../../x" creaba carpetas fuera de `path`).
        if name.strip() in (".", "..") or any(c in name for c in "/\\:\x00"):
            raise ValueError(f"nombre de workspace no valido para crear carpeta: {name!r}")
        if root.exists() and root.is_dir() and root.name.lower() != name.lower():
            root = root / name
        if root.exists() and origen == "creado":
            # La carpeta ya existia (datos del usuario): no la marques como creada por AtlasGeo,
            # porque "creado" habilita borrarla al quitar el workspace.
            origen = "mapeado"
        root.mkdir(parents=True, exist_ok=True)
    if not root.is_dir():
        raise FileNotFoundError(f"carpeta no encontrada: {root}")

    # Zona UTM: la elegida ahora > la que ya trae la carpeta (.atlasgeo/workspace.json) > sin definir.
    utm = parse_utm(utm_zone)
    previous = read_workspace_meta(root)
    if not utm and previous.get("utm_zone"):
        utm = parse_utm(previous["utm_zone"])
    if require_utm and not utm:
        raise UtmRequired(UTM_REQUIRED_MSG)
    meta = write_workspace_meta(
        root, name=name, origen=origen or previous.get("origen", ""),
        created=previous.get("created") or _now(),
        utm_zone=utm.get("utm_zone", previous.get("utm_zone", "")), epsg=utm.get("epsg", previous.get("epsg", "")),
        hemisphere=utm.get("hemisphere", previous.get("hemisphere", "")),
    )

    slug = _slugify(name)
    data = {}
    truncated = False
    if refresh:
        data, truncated = scan_folder_ex(root)
        _write_catalog(name, root, data, truncated=truncated)

    AtlasConfig().register_workspace(
        name, path=str(root), slug=slug, counts=_counts(data),
        scanned_at=_now() if refresh else "", origen=origen,
        utm_zone=meta.get("utm_zone", ""), epsg=meta.get("epsg", ""),
    )
    return {"workspace": name, "path": str(root), "counts": _counts(data),
            "utm_zone": meta.get("utm_zone", ""), "epsg": meta.get("epsg", ""),
            "truncated": truncated}


def _write_catalog(name: str, root: Path, catalog: dict[str, list[dict[str, Any]]],
                   truncated: bool = False) -> Path:
    """Persiste el catálogo en `.atlasgeo/catalog.json` dentro del workspace."""
    target = (workspace_meta_dir(root) / CATALOG_FILE).resolve()
    try:
        target.relative_to(root.resolve())
    except ValueError:
        raise ValueError("ruta de catálogo fuera del workspace") from None
    payload: dict[str, Any] = {"name": name, "path": str(root), "scanned_at": _now(), "catalog": catalog}
    if truncated:
        payload["truncated"] = True
    _atomic_write(target, json.dumps(payload, indent=2, ensure_ascii=False))
    return target


def refresh_workspace(name: str) -> dict[str, Any]:
    from atlasgeo_ai.tools.config_store import AtlasConfig

    cfg = AtlasConfig()
    entry = cfg.list_workspaces().get(name)
    if not entry:
        raise KeyError(f"workspace no registrado: {name}")
    root = Path(entry["path"])
    if not root.is_absolute():
        root = (BASE_DIR / root).resolve()
    data, truncated = scan_folder_ex(root)
    _write_catalog(name, root, data, truncated=truncated)
    cfg.update_workspace_counts(name, _counts(data), _now())
    return {"workspace": name, "counts": _counts(data), "truncated": truncated}


def get_catalog(name: str) -> dict[str, Any]:
    """Devuelve el catálogo (guardado en `.atlasgeo/catalog.json` del workspace).

    Compat: si el workspace es viejo y su catálogo aún vive en el perfil
    (~/.atlasgeo/workspace/<slug>.json), lo lee y lo migra a la carpeta.
    """
    from atlasgeo_ai.tools.config_store import AtlasConfig

    entry = AtlasConfig().list_workspaces().get(name)
    if not entry:
        raise KeyError(f"workspace no registrado: {name}")
    data = _read_json_dict(catalog_path(name))  # cortado/corrupto => se trata como ausente
    if data is None:
        data = _read_json_dict(legacy_catalog_path(name))
        if data is None:
            raise FileNotFoundError(
                f"workspace '{name}' sin catálogo (o ilegible). Ejecuta 'atlasgeo rescan-workspace {name}'"
            )
        try:
            _write_catalog(name, Path(entry["path"]), data.get("catalog", {}))
        except Exception:  # noqa: BLE001
            pass
    return data


def list_workspaces() -> dict[str, dict[str, Any]]:
    from atlasgeo_ai.tools.config_store import AtlasConfig

    return AtlasConfig().list_workspaces()


def active_workspaces() -> list[str]:
    """Workspaces ACTIVOS del perfil (varios). Foco de trabajo global."""
    from atlasgeo_ai.tools.config_store import AtlasConfig

    return AtlasConfig().get_active_workspaces()


def _session_focus() -> tuple[bool, str]:
    """(hay sesion del daemon, workspace de esa sesion)."""
    sess = _session.current()
    return (sess is not None, sess.workspace if sess is not None else "")


def focus_is_isolated() -> bool:
    """True si ESTE cliente definió su propio foco (ATLASGEO_WORKSPACE del relay en
    el handshake, o del entorno del proceso fuera del daemon): solo ve ese workspace."""
    in_session, ws = _session_focus()
    if in_session:
        return bool(ws)
    return bool((os.environ.get("ATLASGEO_WORKSPACE") or "").strip())


def focus_workspace() -> str:
    """Foco de ESTE cliente LLM. Dentro del daemon es el ATLASGEO_WORKSPACE que la
    ventana mandó en su handshake (POR SESION; el daemon no hereda el de la
    primera ventana). Fuera de él, la env ATLASGEO_WORKSPACE del proceso. Si no hay,
    el primer workspace activo global ('' si no hay ninguno)."""
    in_session, ws = _session_focus()
    env = ws if in_session else (os.environ.get("ATLASGEO_WORKSPACE") or "").strip()
    if env:
        return env
    actives = active_workspaces()
    return actives[0] if actives else ""


def set_active_workspaces(names: list[str]) -> dict[str, Any]:
    """Define la lista de workspaces activos (validando que existan)."""
    from atlasgeo_ai.tools.config_store import AtlasConfig

    return AtlasConfig().set_active_workspaces(names)


def remove_workspace(name: str) -> bool:
    import contextlib

    from atlasgeo_ai.tools.config_store import AtlasConfig

    cfg = AtlasConfig()
    entry = cfg.list_workspaces().get(name)
    if not entry:
        return False
    # Quita el rastreo .atlasgeo/catalog.json DENTRO de la carpeta (sin tocar datos).
    with contextlib.suppress(OSError, KeyError):
        catalog_path(name).unlink(missing_ok=True)
    # Compat: limpia el índice viejo del perfil si existiera.
    with contextlib.suppress(OSError):
        legacy_catalog_path(name).unlink(missing_ok=True)
    return cfg.unregister_workspace(name)


def _now() -> str:
    from datetime import datetime

    return datetime.now().isoformat(timespec="seconds")
