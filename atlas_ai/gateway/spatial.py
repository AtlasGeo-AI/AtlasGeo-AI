# ==============================================================================
# SCRIPT_ID: gateway_spatial
# DESCRIPTION: Acceso multi-base a bases de datos espaciales (SpatiaLite,
#   GeoPackage, SQLite) para el gateway. Registra rutas en atlas_config.json
#   (spatial_dbs) y ofrece conexiÃ³n aiosqlite con carga opcional de la
#   extensiÃ³n mod_spatialite (la ext habilita funciones ST_*). Todas las tools
#   aceptan como destino un NOMBRE registrado o una RUTA directa al archivo.
#   El orden de coordenadas asumido en geometrÃ­as es [Longitud, Latitud].
# INPUTS: {"name|path": "nombre registrado o ruta a la BD", "sql": "consulta"}
# OUTPUTS: {"dict list|str": "filas textuales o mensaje de error"}
# DEPENDENCIES: [aiosqlite, cli.config_store]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

import os
import re
import sys
from pathlib import Path
from typing import Any

import aiosqlite

from atlas_ai.paths import repo_root

BASE_DIR = repo_root()

# Extensiones de archivo que se tratan como BD espacial.
SUPPORTED_EXTS = (".sqlite", ".sqlite3", ".db", ".gpkg", ".gdb", ".spatialite")


def _config() -> dict[str, Any]:
    try:
        from atlas_ai.tools.config_store import AtlasConfig

        return AtlasConfig().load()
    except Exception:  # noqa: BLE001
        return {}


def registered_dbs() -> dict[str, dict[str, Any]]:
    return _config().get("spatial_dbs", {})


def resolve_db_path(target: str) -> str:
    """Resuelve un destino (nombre registrado o ruta) a la ruta absoluta de la BD."""
    target = (target or "").strip()
    if not target:
        raise ValueError("destino vacÃ­o: usa un nombre registrado o una ruta.")

    dbs = registered_dbs()
    if target in dbs:
        return str(Path(dbs[target]["path"]))

    candidate = Path(target)
    if not candidate.is_absolute():
        candidate = BASE_DIR / target
    candidate = candidate.resolve()
    if candidate.is_file() and candidate.suffix.lower() in SUPPORTED_EXTS:
        return str(candidate)

    known = ", ".join(sorted(dbs)) if dbs else "(ninguna registrada)"
    raise ValueError(
        f"'{target}' no es un nombre registrado ni una ruta de BD valida. "
        f"BDs registradas: {known}"
    )


def binarios_dir() -> Path:
    """Carpeta de binarios descargados del sistema (~/.atlasai/binarios/)."""
    from atlas_ai.paths import binarios_dir as _binarios_dir

    return _binarios_dir()


def _resolve_mod_spatialite(value: str) -> str | None:
    """Resuelve un valor de mod_spatialite a la ruta del binario real.

    Acepta tanto el archivo directo (mod_spatialite.dll/.so/.dylib) como la
    CARPETA que lo contiene (estilo de instalación registrada en el config).
    """
    p = Path(value)
    if p.is_file():
        return str(p)
    if p.is_dir():
        for candidate in p.iterdir():
            if candidate.is_file() and candidate.name.lower().startswith("mod_spatialite"):
                return str(candidate)
    return None


def _ext_path() -> str | None:
    """Ruta de mod_spatialite (env MOD_SPATIALITE -> config -> fallbacks comunes).

    Multiplataforma: rutas típicas de Windows (OSGeo4W), macOS (Homebrew) y
    Linux (/usr/lib con arquitectura). La extensión se carga con
    conn.load_extension() de forma transparente.
    """
    env = os.getenv("MOD_SPATIALITE", "").strip()
    if env:
        resolved = _resolve_mod_spatialite(env)
        if resolved:
            return resolved
    try:
        from atlas_ai.tools.config_store import AtlasConfig

        cfg = AtlasConfig().get_mod_spatialite()
        if cfg:
            resolved = _resolve_mod_spatialite(cfg)
            if resolved:
                return resolved
    except Exception:  # noqa: BLE001
        pass
    if sys.platform == "win32":
        candidates = (
            Path("C:/OSGeo4W/bin/mod_spatialite.dll"),
            Path("C:/OSGeo4W/bin/mod_spatialite"),
        )
    elif sys.platform == "darwin":
        candidates = (
            Path("/opt/homebrew/lib/mod_spatialite.dylib"),
            Path("/usr/local/lib/mod_spatialite.dylib"),
            Path("/opt/homebrew/opt/libspatialite/lib/mod_spatialite.dylib"),
        )
    else:  # Linux / *BSD
        candidates = (
            Path("/usr/lib/mod_spatialite.so"),
            Path("/usr/lib/x86_64-linux-gnu/mod_spatialite.so"),
            Path("/usr/lib/aarch64-linux-gnu/mod_spatialite.so"),
            Path("/usr/local/lib/mod_spatialite.so"),
            Path("/usr/lib64/mod_spatialite.so"),
        )
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    return None


async def connect(db_path: str) -> aiosqlite.Connection:
    """Abre conexiÃ³n a la BD y carga la extensiÃ³n SpatiaLite si estÃ¡ disponible."""
    conn = await aiosqlite.connect(db_path)
    await conn.enable_load_extension(True)
    ext = _ext_path()
    if ext:
        try:
            await conn.load_extension(ext)
        except Exception:  # noqa: BLE001
            pass
    else:
        try:
            await conn.load_extension("mod_spatialite")
        except Exception:  # noqa: BLE001
            pass
    return conn


def spatialite_enabled() -> bool:
    return _ext_path() is not None


def _safe_identifier(name: str) -> str:
    """Blinda un nombre de tabla/columna ante inyecciÃ³n SQL."""
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name or ""):
        raise ValueError(f"identificador SQL no valido: {name!r}")
    return name


async def query(
    db_path: str,
    sql: str,
    params: tuple = (),
    is_select: bool = False,
    limit: int = 20,
) -> Any:
    """Ejecuta una consulta contra la BD y devuelve (rows, ext_ok)."""
    if not Path(db_path).is_file():
        raise FileNotFoundError(f"BD no encontrada: {db_path}")

    conn = await connect(db_path)
    try:
        _sel = sql.strip().upper().startswith(("SELECT", "WITH", "PRAGMA"))
        if is_select and not _sel:
            raise ValueError("Esta herramienta solo admite consultas de lectura.")

        async with conn.execute(sql, params) as cursor:
            if is_select:
                rows = await cursor.fetchall()
                if len(rows) > limit:
                    rows = rows[:limit]
                    truncated = True
                else:
                    truncated = False
                cols = [d[0] for d in cursor.description] if cursor.description else []
                return {"columns": cols, "rows": rows, "truncated": truncated}
            await conn.commit()
            return {"affected": cursor.rowcount}
    finally:
        await conn.close()


async def list_tables(db_path: str) -> list[str]:
    sql = (
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' "
        "AND name NOT LIKE 'gpkg_%' AND name NOT LIKE 'rtree_%' ORDER BY name;"
    )
    res = await query(db_path, sql, is_select=True, limit=1000)
    return [r[0] for r in res["rows"]]


async def list_layers(db_path: str) -> list[dict[str, Any]]:
    """Capas vectoriales (GeoPackage o SpatiaLite) con su columna y SRID."""
    res = await query(
        db_path,
        "SELECT table_name, column_name, geometry_type_name, srs_id FROM gpkg_geometry_columns;",
        is_select=True,
        limit=1000,
    )
    if isinstance(res, dict) and res["rows"]:
        return [
            {"table": r[0], "geometry_column": r[1], "type": r[2], "srid": r[3]}
            for r in res["rows"]
        ]
    res = await query(
        db_path,
        "SELECT f_table_name, f_geometry_column, geometry_type, srid FROM geometry_columns;",
        is_select=True,
        limit=1000,
    )
    return [
        {"table": r[0], "geometry_column": r[1], "type": r[2], "srid": r[3]}
        for r in res["rows"]
    ]


async def table_schema(db_path: str, table: str) -> list[dict[str, Any]]:
    safe = _safe_identifier(table)
    res = await query(db_path, f"PRAGMA table_info({safe});", is_select=True, limit=500)
    return [
        {"cid": r[0], "name": r[1], "type": r[2], "notnull": r[3], "pk": r[5]}
        for r in res["rows"]
    ]