# ==============================================================================
# SCRIPT_ID: cli_resources
# DESCRIPTION: Gestion de skills, BDs espaciales, conexiones PostGIS y
#   workspaces (Fases 4 y 5).
#   - add-skill <nombre|ruta>: registra/copia un skill en skills/<nombre>/SKILL.md.
# INPUTS: {"nombre": "str", "path": "str?", "yes": "bool"}
# OUTPUTS: {"dict": "reporte de la operacion"}
# DEPENDENCIES: [shutil, cli.config_store]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

import shutil
import sys
from pathlib import Path
from typing import Any

from atlas_ai.tools.config_store import AtlasConfig, REPO_ROOT, sanitize_name
from atlas_ai.paths import user_skills_dir

SKILLS_PATH = user_skills_dir()


def add_skill(name_or_path: str, yes: bool = False) -> dict[str, Any]:
    src = Path(name_or_path)
    config = AtlasConfig()
    if src.is_dir() and (src / "SKILL.md").exists():
        safe = sanitize_name(src.name)
        dest = SKILLS_PATH / safe
        if dest.exists():
            shutil.rmtree(dest, ignore_errors=True)
        shutil.copytree(src, dest)
        config.register_skill(safe, path=str(dest))
        return {"skill": safe, "origen": str(src), "path": str(dest), "estado": "copiado"}
    if src.is_file() and src.name in ("SKILL.md",):
        safe = sanitize_name(src.parent.name)
        dest = SKILLS_PATH / safe / "SKILL.md"
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)
        config.register_skill(safe, path=str(dest.parent))
        return {"skill": safe, "origen": str(src), "path": str(dest), "estado": "copiado"}
    existing = SKILLS_PATH / sanitize_name(name_or_path) / "SKILL.md"
    if existing.exists():
        config.register_skill(sanitize_name(name_or_path), path=str(existing.parent))
        return {"skill": sanitize_name(name_or_path), "path": str(existing.parent), "estado": "registrado"}
    return {"error": "ruta o skill no encontrado", "sugerencia": f"busca en {SKILLS_PATH}"}


def list_skills(config: AtlasConfig) -> dict[str, Any]:
    return config.list_skills()


def remove_skill(name: str, yes: bool = False) -> dict[str, Any]:
    config = AtlasConfig()
    if not config.unregister_skill(name):
        return {"skill": name, "estado": "no_registrado"}
    return {"skill": name, "estado": "desregistrado"}


def add_spatial_db(name: str, path: str) -> dict[str, Any]:
    target = Path(path)
    if not target.is_absolute():
        target = (REPO_ROOT / target).resolve()
    if not target.is_file():
        return {"db": name, "estado": "no_encontrado", "path": str(target)}
    config = AtlasConfig()
    config.add_spatial_db(sanitize_name(name), path=str(target))
    return {"db": name, "estado": "registrada", "path": str(target)}


def list_spatial_dbs(config: AtlasConfig) -> dict[str, Any]:
    return config.list_spatial_dbs()


def remove_spatial_db(name: str) -> dict[str, Any]:
    config = AtlasConfig()
    if not config.remove_spatial_db(name):
        return {"db": name, "estado": "no_registrada"}
    return {"db": name, "estado": "eliminada"}


def add_postgis_conn(
    name: str,
    *,
    host: str = "localhost",
    port: int = 5432,
    user: str = "postgres",
    password: str = "",
    dbname: str = "postgis_db",
) -> dict[str, Any]:
    config = AtlasConfig()
    slug = sanitize_name(name)
    config.add_postgis_conn(
        slug,
        host=host or "localhost",
        port=int(port or 5432),
        user=user or "postgres",
        password=password or "",
        dbname=dbname or "postgis_db",
    )
    return {
        "conn": slug,
        "estado": "registrada",
        "host": host or "localhost",
        "port": int(port or 5432),
        "user": user or "postgres",
        "dbname": dbname or "postgis_db",
        "password_set": bool(password),
    }


def list_postgis_conns(config: AtlasConfig) -> dict[str, Any]:
    return config.list_postgis_conns()


def remove_postgis_conn(name: str) -> dict[str, Any]:
    config = AtlasConfig()
    if not config.remove_postgis_conn(name):
        return {"conn": name, "estado": "no_registrada"}
    return {"conn": name, "estado": "eliminada"}


def add_workspace(name: str, path: str, *, create: bool = False) -> dict[str, Any]:
    from atlas_ai.tools import projects
    from atlas_ai.gateway.workspace import add_workspace as _add, get_catalog

    try:
        rep = _add(name, path, create=create)
    except FileNotFoundError as exc:
        return {"workspace": name, "estado": "no_encontrado", "ruta": str(exc)}
    except ValueError as exc:
        return {"workspace": name, "estado": "sin_nombre", "detalle": str(exc)}
    try:
        catalog = get_catalog(name).get("catalog", {})
        proj = projects.register(name, rep["path"], catalog, scanned_at=rep.get("scanned_at", ""))
        rep["project"] = proj
    except Exception as exc:  # noqa: BLE001
        rep["project_error"] = str(exc)
    return rep


def rescan_workspace(name: str) -> dict[str, Any]:
    from atlas_ai.tools import projects
    from atlas_ai.gateway.workspace import get_catalog, refresh_workspace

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


def list_workspaces(config: AtlasConfig) -> dict[str, Any]:
    return config.list_workspaces()


def remove_workspace(name: str) -> dict[str, Any]:
    from atlas_ai.tools import projects
    from atlas_ai.gateway.workspace import remove_workspace as _remove

    if not _remove(name):
        return {"workspace": name, "estado": "no_registrado"}
    projects.remove(name)
    return {"workspace": name, "estado": "eliminado"}