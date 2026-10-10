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

import contextlib
import os
import re
import sqlite3
import sys
from pathlib import Path
from typing import Any

import aiosqlite

from atlas_ai.paths import repo_root

BASE_DIR = repo_root()

# Extensiones de archivo que se tratan como BD espacial.
SUPPORTED_EXTS = (".sqlite", ".sqlite3", ".db", ".gpkg", ".gdb", ".spatialite")

# Techo duro del numero de filas por consulta, independiente de lo que pida
# el llamador (defensa en profundidad; el schema JSON del tool ya limita a
# 500 pero un LLM podria ignorarlo).
MAX_ROW_LIMIT = 500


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


_dll_dirs_added: set[str] = set()


def _ensure_dll_search_path(ext_path: str) -> None:
    """En Windows, mod_spatialite.dll depende de otras DLLs (GEOS, PROJ,
    libsqlite3, iconv, ...) que viven en la MISMA carpeta (OSGeo4W/bin). Sin
    esa carpeta en el PATH del proceso, conn.load_extension() falla con
    OSError "No se puede encontrar el modulo especificado" (WinError 126) --
    y como connect() atrapaba esa excepcion en silencio, spatialite_enabled()
    reportaba disponible (el ARCHIVO existe) aunque nunca cargara de verdad.
    Confirmado en vivo: alcanza con agregar la carpeta al PATH del proceso
    (os.add_dll_directory NO alcanza -- la carga de extensiones de sqlite3
    usa el LoadLibrary estandar del SO, no el mecanismo de busqueda de DLL de
    Python 3.8+)."""
    if sys.platform != "win32":
        return
    dll_dir = str(Path(ext_path).resolve().parent)
    if dll_dir in _dll_dirs_added:
        return
    _dll_dirs_added.add(dll_dir)
    current = os.environ.get("PATH", "")
    if dll_dir not in current.split(os.pathsep):
        os.environ["PATH"] = dll_dir + os.pathsep + current
    with contextlib.suppress(Exception):
        os.add_dll_directory(dll_dir)  # defensa adicional, no hace daño


async def connect(db_path: str) -> aiosqlite.Connection:
    """Abre conexiÃ³n a la BD y carga la extensiÃ³n SpatiaLite si estÃ¡ disponible."""
    conn = await aiosqlite.connect(db_path)
    await conn.enable_load_extension(True)
    ext = _ext_path()
    if ext:
        _ensure_dll_search_path(ext)
        try:
            await conn.load_extension(ext)
        except Exception:  # noqa: BLE001
            pass
    else:
        try:
            await conn.load_extension("mod_spatialite")
        except Exception:  # noqa: BLE001
            pass
    # PRAGMAs de rendimiento (solo de sesion -- no se persisten en el archivo,
    # a diferencia de journal_mode, que por eso NO se toca aqui: cambiarlo
    # reescribiria el formato en disco del archivo del usuario sin que lo pida).
    # Ayudan sobre todo en consultas espaciales/analiticas sobre tablas grandes.
    with contextlib.suppress(Exception):
        await conn.execute("PRAGMA cache_size = -64000")  # ~64 MB de cache de paginas
        await conn.execute("PRAGMA temp_store = MEMORY")  # temporales (ORDER BY/GROUP BY) en RAM
        await conn.execute("PRAGMA mmap_size = 268435456")  # 256 MB de mmap para lecturas
    return conn


_spatialite_load_ok: bool | None = None


def verify_extension_loads(ext_path: str) -> bool:
    """Prueba REAL de carga de un .dll/.so/.dylib de mod_spatialite concreto
    (sin memoizar -- para verificar un candidato puntual, p. ej. durante la
    instalacion, antes de registrarlo como bueno en atlas_config.json)."""
    _ensure_dll_search_path(ext_path)
    try:
        probe = sqlite3.connect(":memory:")
        try:
            probe.enable_load_extension(True)
            probe.load_extension(ext_path)
            probe.execute("SELECT spatialite_version()")
            return True
        finally:
            probe.close()
    except Exception:  # noqa: BLE001
        return False


def reset_spatialite_check_cache() -> None:
    """Invalida la memoizacion de spatialite_enabled() -- llamar despues de
    instalar/registrar una extension nueva en un proceso que sigue vivo
    (p. ej. el instalador corriendo dentro del gateway)."""
    global _spatialite_load_ok
    _spatialite_load_ok = None


def spatialite_enabled() -> bool:
    """True solo si mod_spatialite no solo EXISTE sino que carga y responde
    de verdad (antes solo verificaba el archivo -- daba falsos positivos,
    ver _ensure_dll_search_path). Memoizado: la carga no cambia durante la
    vida del proceso, y probarla abre una conexion sqlite3 real."""
    global _spatialite_load_ok
    if _spatialite_load_ok is not None:
        return _spatialite_load_ok
    ext = _ext_path()
    if not ext:
        _spatialite_load_ok = False
        return False
    _spatialite_load_ok = verify_extension_loads(ext)
    return _spatialite_load_ok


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
    attach: dict[str, str] | None = None,
) -> Any:
    """Ejecuta una consulta contra la BD y devuelve columnas/filas/truncado.

    Para SELECT/WITH el limite se empuja AL SQL (subquery + LIMIT), nunca se
    trae la tabla entera a memoria de Python antes de truncar -- critico para
    tablas de millones de filas (mismo patron que gateway/postgis.py:query).
    PRAGMA se ejecuta tal cual y se trunca del lado Python (sus resultados
    son metadatos, siempre chicos, nunca una tabla de datos).

    ``attach``: {alias: nombre_registrado_o_ruta} para hacer JOIN entre varias
    BDs en una sola consulta (ATTACH DATABASE bajo un alias saneado; se hace
    DETACH siempre al terminar, incluso si la consulta falla).
    """
    if not Path(db_path).is_file():
        raise FileNotFoundError(f"BD no encontrada: {db_path}")

    sql = sql.strip().rstrip(";").strip()
    sql_upper = sql.upper()
    _sel = sql_upper.startswith(("SELECT", "WITH", "PRAGMA"))
    if is_select and not _sel:
        raise ValueError("Esta herramienta solo admite consultas de lectura.")
    is_pragma = sql_upper.startswith("PRAGMA")
    safe_limit = max(1, min(int(limit), MAX_ROW_LIMIT))

    conn = await connect(db_path)
    attached: list[str] = []
    try:
        for alias, target in (attach or {}).items():
            safe_alias = _safe_identifier(alias)
            target_path = resolve_db_path(target)
            await conn.execute(f"ATTACH DATABASE ? AS {safe_alias}", (target_path,))
            attached.append(safe_alias)

        if is_select and not is_pragma:
            # PRAGMA no se puede envolver en un subquery; SELECT/WITH si.
            wrapped = f"SELECT * FROM ({sql}) AS _atlas_sub LIMIT {safe_limit}"
            async with conn.execute(wrapped, params) as cursor:
                rows = await cursor.fetchall()
                cols = [d[0] for d in cursor.description] if cursor.description else []
            # Con LIMIT ya aplicado en SQL no sabemos el total real sin un
            # COUNT(*) aparte; "truncated" solo indica que se alcanzo el tope.
            return {"columns": cols, "rows": rows, "truncated": len(rows) >= safe_limit}
        if is_pragma:
            async with conn.execute(sql, params) as cursor:
                rows = await cursor.fetchall()
                cols = [d[0] for d in cursor.description] if cursor.description else []
            truncated = len(rows) > safe_limit
            return {"columns": cols, "rows": rows[:safe_limit], "truncated": truncated}
        async with conn.execute(sql, params) as cursor:
            await conn.commit()
            return {"affected": cursor.rowcount}
    finally:
        for alias in reversed(attached):
            with contextlib.suppress(Exception):
                await conn.execute(f"DETACH DATABASE {alias}")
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


def _is_geopackage(db_path: str) -> bool:
    return Path(db_path).suffix.lower() == ".gpkg"


async def create_index(db_path: str, table: str, column: str) -> dict[str, Any]:
    """Crea (o confirma, IF NOT EXISTS) un indice B-Tree estandar sobre una
    columna alfanumerica. Operacion segura: no toca datos, siempre reversible
    con DROP INDEX -- por eso no pasa por el sandbox de validate_script."""
    safe_table = _safe_identifier(table)
    safe_col = _safe_identifier(column)
    index_name = f"idx_{safe_table}_{safe_col}"
    conn = await connect(db_path)
    try:
        await conn.execute(f"CREATE INDEX IF NOT EXISTS {index_name} ON {safe_table}({safe_col})")
        await conn.commit()
    finally:
        await conn.close()
    return {"index": index_name, "table": safe_table, "column": safe_col, "type": "btree"}


async def create_spatial_index(
    db_path: str, table: str, geom_column: str = "geom", is_geopackage: bool | None = None
) -> dict[str, Any]:
    """Crea un indice espacial R-Tree sobre una columna de geometria. Critico
    para el rendimiento de ST_Intersects/ST_Contains/etc. en tablas de miles o
    millones de registros -- sin esto, cualquier predicado espacial hace un
    escaneo completo de la tabla."""
    safe_table = _safe_identifier(table)
    safe_col = _safe_identifier(geom_column)
    if is_geopackage is None:
        is_geopackage = _is_geopackage(db_path)
    conn = await connect(db_path)
    try:
        if is_geopackage:
            await conn.execute(f"SELECT gpkgAddSpatialIndex('{safe_table}', '{safe_col}')")
        else:
            await conn.execute(f"SELECT CreateSpatialIndex('{safe_table}', '{safe_col}')")
        await conn.commit()
    finally:
        await conn.close()
    return {
        "table": safe_table,
        "geometry_column": safe_col,
        "type": "rtree",
        "geopackage": is_geopackage,
    }


async def layer_extent(db_path: str, table: str, geom_column: str = "geom") -> dict[str, Any]:
    """Bounding box (extent) de una capa: WKT + [minx, miny, maxx, maxy].

    OJO: en SpatiaLite (a diferencia de PostGIS) la funcion agregada se llama
    ``Extent()``, SIN el prefijo ``ST_``. Se calcula una sola vez en un CTE
    (no 4 veces, una por cada Mbr*) para no recorrer la tabla 4 veces."""
    safe_table = _safe_identifier(table)
    safe_col = _safe_identifier(geom_column)
    try:
        res = await query(
            db_path,
            f"WITH e AS (SELECT Extent({safe_col}) AS ext FROM {safe_table}) "
            f"SELECT ST_AsText(ext), MbrMinX(ext), MbrMinY(ext), MbrMaxX(ext), MbrMaxY(ext) FROM e",
            is_select=True,
            limit=1,
        )
    except sqlite3.OperationalError as exc:  # sin mod_spatialite: "no such function: Extent"
        raise ValueError(
            f"No se pudo calcular el extent de '{table}.{geom_column}': {exc} "
            "(mod_spatialite no disponible o columna inexistente)."
        ) from exc
    rows = res.get("rows") or []
    if not rows or rows[0][0] is None:
        raise ValueError(
            f"No se pudo calcular el extent de '{table}.{geom_column}' "
            "(tabla vacia, columna sin geometrias, o mod_spatialite no disponible)."
        )
    wkt, minx, miny, maxx, maxy = rows[0]
    return {
        "table": safe_table,
        "geometry_column": safe_col,
        "wkt": wkt,
        "bbox": [minx, miny, maxx, maxy],
    }