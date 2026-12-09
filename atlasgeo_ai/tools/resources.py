# ==============================================================================
# SCRIPT_ID: cli_resources
# DESCRIPTION: Gestion de skills del usuario (listar y quitar: se agregan desde
#   Documentos), BDs espaciales, conexiones PostGIS y workspaces (Fases 4 y 5).
# INPUTS: {"nombre": "str", "path": "str?"}
# OUTPUTS: {"dict": "reporte de la operacion"}
# DEPENDENCIES: [shutil, cli.config_store]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Any

from atlasgeo_ai.tools.config_store import (
    PG_DEFAULT_DBNAME,
    PG_DEFAULT_HOST,
    PG_DEFAULT_PORT,
    PG_DEFAULT_USER,
    AtlasConfig,
    REPO_ROOT,
    sanitize_name,
)
from atlasgeo_ai.paths import user_skills_dir

SKILLS_PATH = user_skills_dir()


def list_skills(config: AtlasConfig) -> dict[str, Any]:
    return config.list_skills()


def is_safe_skill_name(name: str) -> bool:
    """Un nombre de skill es un solo segmento: sin separadores, `..`, ni rutas absolutas."""
    n = (name or "").strip()
    return bool(n) and n not in (".", "..") and ".." not in n and not any(c in n for c in ("/", "\\", ":", "\x00"))


def remove_skill(name: str) -> dict[str, Any]:
    """Quita una skill del usuario: la desregistra, borra su carpeta del perfil y su nodo del cerebro.

    Solo borra dentro de ~/.atlasgeo/skills (una entrada que apunte fuera solo se desregistra).
    La confirmacion es responsabilidad del llamador (CLI: --yes / prompt; WebUI: dialogo)."""
    if not is_safe_skill_name(name):
        return {"skill": name, "estado": "nombre_invalido",
                "detalle": "el nombre no puede contener separadores de ruta ni '..'"}
    config = AtlasConfig()
    entry = config.list_skills().get(name)
    if entry is None or not config.unregister_skill(name):
        return {"skill": name, "estado": "no_registrado"}
    base = SKILLS_PATH.resolve()
    folder = Path(entry.get("path") or SKILLS_PATH / name).resolve()
    if folder != base and folder.is_relative_to(base) and folder.is_dir():
        shutil.rmtree(folder, ignore_errors=True)
    from atlasgeo_ai.brain.hooks import forget_installed

    forget_installed("skill", name)
    return {"skill": name, "estado": "eliminada"}


def add_spatial_db(name: str, path: str) -> dict[str, Any]:
    """Registra una BD espacial tras validar que es un SQLite/GeoPackage real (cabecera)."""
    from atlasgeo_ai.gateway.spatial import validate_db_file

    from atlasgeo_ai.gateway import gdb

    target = Path(path)
    if not target.is_absolute():
        target = (REPO_ROOT / target).resolve()
    es_gdb = gdb.is_gdb(target)
    if not (target.is_file() or es_gdb):
        return {"db": name, "estado": "no_encontrado", "path": str(target)}
    try:
        validate_db_file(target)
    except ValueError as exc:
        return {"db": name, "estado": "invalida", "path": str(target), "detalle": str(exc)}
    capas = None
    if es_gdb:                                  # Geodatabase: se lee directamente con GDAL (solo lectura, sin copias)
        try:
            capas = gdb.list_tables(target)
        except ValueError as exc:
            return {"db": name, "estado": "invalida", "path": str(target), "detalle": str(exc)}
    config = AtlasConfig()
    config.add_spatial_db(sanitize_name(name), path=str(target))
    rep = {"db": name, "estado": "registrada", "path": str(target)}
    if capas is not None:
        rep["tipo"] = "geodatabase"
        rep["capas"] = capas
    return rep


def list_spatial_dbs(config: AtlasConfig) -> dict[str, Any]:
    return config.list_spatial_dbs()


def remove_spatial_db(name: str) -> dict[str, Any]:
    if not AtlasConfig().remove_spatial_db(name):
        return {"db": name, "estado": "no_registrada"}
    return {"db": name, "estado": "eliminada"}


def add_postgis_conn(
    name: str,
    *,
    host: str = PG_DEFAULT_HOST,
    port: int = PG_DEFAULT_PORT,
    user: str = PG_DEFAULT_USER,
    password: str = "",
    dbname: str = PG_DEFAULT_DBNAME,
) -> dict[str, Any]:
    config = AtlasConfig()
    slug = sanitize_name(name)
    config.add_postgis_conn(
        slug,
        host=host or PG_DEFAULT_HOST,
        port=int(port or PG_DEFAULT_PORT),
        user=user or PG_DEFAULT_USER,
        password=password or "",
        dbname=dbname or PG_DEFAULT_DBNAME,
    )
    return {
        "conn": slug,
        "estado": "registrada",
        "host": host or PG_DEFAULT_HOST,
        "port": int(port or PG_DEFAULT_PORT),
        "user": user or PG_DEFAULT_USER,
        "dbname": dbname or PG_DEFAULT_DBNAME,
        "password_set": bool(password),
    }


def list_postgis_conns(config: AtlasConfig) -> dict[str, Any]:
    return config.list_postgis_conns()


def remove_postgis_conn(name: str) -> dict[str, Any]:
    config = AtlasConfig()
    if not config.remove_postgis_conn(name):
        return {"conn": name, "estado": "no_registrada"}
    return {"conn": name, "estado": "eliminada"}


def add_workspace(name: str, path: str, *, create: bool = False,
                  origen: str | None = None, utm_zone: str = "", require_utm: bool = False) -> dict[str, Any]:
    from atlasgeo_ai.tools import projects
    from atlasgeo_ai.gateway.workspace import UtmRequired, add_workspace as _add, get_catalog

    if origen is None:
        origen = "creado" if create else "mapeado"
    try:
        rep = _add(name, path, create=create, origen=origen, utm_zone=utm_zone, require_utm=require_utm)
    except FileNotFoundError as exc:
        return {"workspace": name, "estado": "no_encontrado", "ruta": str(exc)}
    except UtmRequired as exc:
        return {"workspace": name, "estado": "utm_requerida", "detalle": str(exc)}
    except ValueError as exc:
        return {"workspace": name, "estado": "sin_nombre", "detalle": str(exc)}
    try:
        catalog = get_catalog(name).get("catalog", {})
        proj = projects.register(name, rep["path"], catalog, scanned_at=rep.get("scanned_at", ""))
        rep["project"] = proj
    except Exception as exc:  # noqa: BLE001
        rep["project_error"] = str(exc)
    return rep


def set_workspace_utm(name: str, utm_zone: str) -> dict[str, Any]:
    """Define (o con '' quita) la zona UTM de trabajo de un workspace."""
    from atlasgeo_ai.gateway.workspace import set_workspace_utm as _set

    try:
        return _set(name, utm_zone)
    except KeyError as exc:
        return {"workspace": name, "estado": "no_registrado", "detalle": str(exc)}
    except ValueError as exc:
        return {"workspace": name, "estado": "utm_invalida", "detalle": str(exc)}


def rescan_workspace(name: str) -> dict[str, Any]:
    from atlasgeo_ai.tools import projects
    from atlasgeo_ai.gateway.workspace import get_catalog, refresh_workspace

    try:
        rep = refresh_workspace(name)
    except KeyError as exc:
        return {"workspace": name, "estado": "no_registrado", "detalle": str(exc)}
    try:
        entry = get_catalog(name)
        proj = projects.register(name, entry.get("path", rep.get("path", "")),
                                 entry.get("catalog", {}), scanned_at=entry.get("scanned_at", ""))
        rep["project"] = proj
    except Exception as exc:  # noqa: BLE001
        rep["project_error"] = str(exc)
    return rep


def put_files(
    workspace: str, paths: list[str], *, force: bool = False, ingest: bool = True
) -> dict[str, Any]:
    """Copia archivos/carpetas DENTRO de un workspace (nunca fuera), re-cataloga y, si
    hay documentos (Word/PDF/...), los convierte a Markdown sin LLM. Lo usa la CLI
    (`atlasgeo workspace put`); la WebUI hace lo mismo desde /api/upload."""
    from atlasgeo_ai.gateway.workspace import EXCLUDED_DIRS

    ws = AtlasConfig().list_workspaces().get(workspace)
    if ws is None:
        return {"workspace": workspace, "estado": "no_registrado"}
    root = Path(ws["path"]).resolve()

    copied: list[Path] = []
    skipped: list[str] = []
    for raw in paths:
        src = Path(raw).expanduser()
        if src.is_dir():
            items = [
                (f, Path(src.name) / f.relative_to(src))
                for f in sorted(src.rglob("*"))
                if f.is_file() and not (set(f.relative_to(src).parts[:-1]) & EXCLUDED_DIRS)
            ]
        elif src.is_file():
            items = [(src, Path(src.name))]
        else:
            skipped.append(f"{raw} (no existe)")
            continue
        for f, rel in items:
            dest = (root / rel).resolve()
            try:
                dest.relative_to(root)
            except ValueError:
                skipped.append(f"{rel} (fuera del workspace)")
                continue
            if dest.exists() and not force:
                skipped.append(str(rel))
                continue
            try:
                if dest.exists() and os.path.samefile(f, dest):
                    skipped.append(f"{rel} (es el mismo archivo)")
                    continue
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(f, dest)
            except shutil.SameFileError:
                skipped.append(f"{rel} (es el mismo archivo)")
                continue
            except OSError as exc:          # un archivo bloqueado/sin permiso no aborta el resto
                skipped.append(f"{rel} (error: {exc})")
                continue
            copied.append(dest)

    rescan = rescan_workspace(workspace)
    ingested: list[dict[str, Any]] = []
    if ingest:
        from atlasgeo_ai.tools.ingest import ingest_many, is_ingestible

        docs = [p for p in copied if is_ingestible(p)]
        if docs:
            ingested = ingest_many(docs)
    return {
        "workspace": workspace, "estado": "ok", "copiados": len(copied), "omitidos": skipped,
        "archivos": [str(p) for p in copied], "ingested": ingested,
        "counts": rescan.get("counts", {}),
    }


def list_workspaces(config: AtlasConfig) -> dict[str, Any]:
    return config.list_workspaces()


def rename_workspace(old: str, new: str) -> dict[str, Any]:
    """Renombra un workspace en el registro único y actualiza el encabezado de
    .atlasgeo/ATLASGEO.md si existe (mantiene el catálogo)."""
    from atlasgeo_ai.tools import projects

    config = AtlasConfig()
    if not config.rename_workspace(old, new):
        return {"workspace": old, "estado": "no_registrado"}
    entry = config.list_workspaces().get(new) or {}
    path = entry.get("path", "")
    if path:
        md = projects.atlasgeo_directory(path) / projects.ATLASGEO_MD
        if md.exists():
            try:
                text = md.read_text(encoding="utf-8")
                lines = text.splitlines()
                if lines and lines[0].startswith("# Proyecto:"):
                    lines[0] = f"# Proyecto: {new}"
                    md.write_text("\n".join(lines) + "\n", encoding="utf-8")
            except OSError:
                pass
    return {"workspace": old, "estado": "renombrado", "nuevo": new, "path": path}


def remove_workspace(name: str) -> dict[str, Any]:
    from atlasgeo_ai.tools import projects
    from atlasgeo_ai.gateway.workspace import remove_workspace as _remove

    if not _remove(name):
        return {"workspace": name, "estado": "no_registrado"}
    projects.remove(name)
    return {"workspace": name, "estado": "eliminado"}