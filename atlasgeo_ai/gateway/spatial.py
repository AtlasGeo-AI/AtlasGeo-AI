# ==============================================================================
# SCRIPT_ID: gateway_spatial
# DESCRIPTION: Acceso multi-base a bases de datos espaciales (SpatiaLite,
#   GeoPackage, SQLite) para el gateway. Registra rutas en atlasgeo_config.json
#   (spatial_dbs) y ofrece conexión aiosqlite con carga opcional de la
#   extensión mod_spatialite (la ext habilita funciones ST_*). Todas las tools
#   aceptan como destino un NOMBRE registrado o una RUTA directa al archivo.
#   El orden de coordenadas asumido en geometrías es [Longitud, Latitud].
# INPUTS: {"name|path": "nombre registrado o ruta a la BD", "sql": "consulta"}
# OUTPUTS: {"dict list|str": "filas textuales o mensaje de error"}
# DEPENDENCIES: [aiosqlite, cli.config_store]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import re
import sqlite3
import sys
from collections.abc import Iterable
from pathlib import Path
from typing import Any

import aiosqlite

from atlasgeo_ai.executor.sql_guard import validate_read, validate_write
from atlasgeo_ai.gateway import gdb
from atlasgeo_ai.paths import repo_root

BASE_DIR = repo_root()

log = logging.getLogger(__name__)

# Extensiones de archivo que se tratan como BD espacial.
SUPPORTED_EXTS = (".sqlite", ".sqlite3", ".db", ".gpkg", ".gdb", ".spatialite")

# Techo duro del numero de filas por consulta, independiente de lo que pida
# el llamador (defensa en profundidad; el schema JSON del tool ya limita a
# 500 pero un LLM podria ignorarlo).
MAX_ROW_LIMIT = 500

# Maximo de BDs adjuntas (ATTACH) por consulta y alias que el usuario NO puede tomar.
MAX_ATTACH = 10
_RESERVED_ALIASES = {"main", "temp"}
# Tiempo maximo de una consulta antes de interrumpirla (segundos).
QUERY_TIMEOUT_S = 120.0
_SQLITE_MAGIC = b"SQLite format 3" + bytes(1)
# Topes de memoria de una consulta de LECTURA: por valor (SQLITE_LIMIT_LENGTH: evita zeroblob(1e9)/randomblob/
# printf('%1000000000s') que reventaban la RAM del gateway) y por resultado completo (bytes acumulados).
MAX_VALUE_BYTES = 256 * 1024 * 1024
MAX_RESULT_BYTES = 64 * 1024 * 1024


def _config() -> dict[str, Any]:
    try:
        from atlasgeo_ai.tools.config_store import AtlasConfig

        return AtlasConfig().load()
    except Exception:  # noqa: BLE001
        return {}


def registered_dbs() -> dict[str, dict[str, Any]]:
    return _config().get("spatial_dbs", {})


def validate_db_file(path: str | Path) -> str:
    """Comprueba que ``path`` sea un archivo SQLite real (cabecera "SQLite format 3\0"; vacio = BD nueva).

    Lo usan resolve_db_path y el registro de BDs (CLI/WebUI) para no abrir como BD un archivo cualquiera.
    Devuelve la ruta absoluta; lanza ValueError si no es valida."""
    p = Path(path)
    if gdb.is_gdb(p):                       # Geodatabase de ESRI: carpeta .gdb (se lee directamente con GDAL)
        return gdb.validate_gdb(p)
    if not p.is_file():
        raise ValueError(f"BD no encontrada: {p}")
    if p.suffix.lower() not in SUPPORTED_EXTS:
        raise ValueError(f"extension no soportada para una BD espacial: {p.suffix!r} ({', '.join(SUPPORTED_EXTS)})")
    try:
        with open(p, "rb") as fh:
            head = fh.read(16)
    except OSError as exc:
        raise ValueError(f"no se pudo leer la BD {p}: {exc}") from exc
    if head and head != _SQLITE_MAGIC:
        raise ValueError(f"{p.name} no es un archivo SQLite/GeoPackage (cabecera invalida).")
    return str(p)


def _active_workspace_roots() -> list[Path]:
    """Carpetas de los workspaces ACTIVOS (a las que se confina el acceso por ruta directa)."""
    from atlasgeo_ai.gateway import workspace

    roots: list[Path] = []
    for name in workspace.active_workspaces():
        try:
            roots.append(workspace.workspace_root(name).resolve())
        except Exception:  # noqa: BLE001 - un workspace roto no debe tumbar la resolucion
            continue
    return roots


def workspace_dbs() -> dict[str, str]:
    """BDs espaciales del catalogo de los workspaces activos, por nombre ``<workspace>:<archivo sin ext>``."""
    from atlasgeo_ai.gateway import workspace

    out: dict[str, str] = {}
    for ws_name in workspace.active_workspaces():
        try:
            root = workspace.workspace_root(ws_name)
            root_real = root.resolve()
            entries = list(workspace.get_catalog(ws_name)["catalog"].get("bases_datos_espaciales", []))
        except Exception:  # noqa: BLE001
            continue
        for f in entries:
            # .atlasgeo/catalog.json vive en la carpeta del usuario (puede venir de un tercero o estar corrupto):
            # una entrada mal formada o que se sale del workspace ("../..") se ignora, no tumba el resto.
            try:
                full = (root / f["path"]).resolve()
                if not _is_within(full, root_real):
                    continue
                out[f"{ws_name}:{Path(f['path']).stem}"] = str(full)
            except (KeyError, TypeError, ValueError, OSError):
                continue
    return out


def _is_within(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def is_global_db(path: str | Path) -> bool:
    """True si la BD NO vive dentro de un workspace activo (BD global del sistema: se lee libremente, pero
    escribirla exige la autorizacion explicita del usuario)."""
    try:
        resolved = Path(path).resolve()
    except (OSError, ValueError, RuntimeError):
        return True                                   # ante la duda, tratarla como global (fail-closed)
    return not any(_is_within(resolved, r) for r in _active_workspace_roots())


def resolve_db_path(target: str) -> str:
    """Resuelve un destino a la ruta absoluta de una BD SQLite valida.

    Acepta (en este orden): nombre registrado (``spatial_dbs``), ``<workspace>:<bd>`` de un workspace ACTIVO,
    o una ruta directa que sea una BD registrada o que viva DENTRO de un workspace activo. Cualquier otro
    archivo se rechaza (el LLM no puede abrir BDs arbitrarias del disco). Valida la cabecera SQLite.
    """
    target = (target or "").strip()
    if not target:
        raise ValueError("destino vacio: usa un nombre registrado o una ruta.")

    dbs = registered_dbs()
    if target in dbs:
        return validate_db_file(Path(dbs[target]["path"]))
    ws_dbs = workspace_dbs()
    if target in ws_dbs:
        return validate_db_file(ws_dbs[target])

    candidate = Path(target)
    if not candidate.is_absolute():
        candidate = BASE_DIR / target
    candidate = candidate.resolve()
    if (candidate.is_file() or gdb.is_gdb(candidate)) and candidate.suffix.lower() in SUPPORTED_EXTS:
        registered = {Path(e["path"]).resolve() for e in dbs.values() if e.get("path")}
        registered |= {Path(p).resolve() for p in ws_dbs.values()}
        if candidate in registered or any(_is_within(candidate, r) for r in _active_workspace_roots()):
            return validate_db_file(candidate)
        raise ValueError(
            f"'{target}' esta fuera de las BDs registradas y de los workspaces activos: registrala "
            "(atlasgeo add-spatial ...) o activa el workspace que la contiene."
        )

    known = ", ".join(sorted(set(dbs) | set(ws_dbs))) if (dbs or ws_dbs) else "(ninguna registrada)"
    raise ValueError(
        f"'{target}' no es un nombre registrado ni una ruta de BD valida. "
        f"BDs registradas: {known}"
    )


def binarios_dir() -> Path:
    """Carpeta de binarios descargados del sistema (~/.atlasgeo/binarios/)."""
    from atlasgeo_ai.paths import binarios_dir as _binarios_dir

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


def ext_path() -> str | None:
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
        from atlasgeo_ai.tools.config_store import AtlasConfig

        cfg = AtlasConfig().get_mod_spatialite()
        if cfg:
            resolved = _resolve_mod_spatialite(cfg)
            if resolved:
                return resolved
    except Exception:  # noqa: BLE001
        log.debug("ext_path: fallo no critico ignorado", exc_info=True)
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


def _ro_uri(db_path: str) -> str:
    """URI ``file:...?mode=ro`` (sqlite3 con uri=True) para abrir la BD de SOLO lectura."""
    return Path(db_path).resolve().as_uri() + "?mode=ro"


# ---------------------------------------------------------------- reproyeccion en GeoPackage (ST_Transform)
# Un GeoPackage guarda sus sistemas de coordenadas en `gpkg_spatial_ref_sys`, pero ST_Transform de SpatiaLite busca
# `spatial_ref_sys`: sin ella falla ("unknown SRID") y no se puede pasar a UTM para medir areas/distancias. Ademas, la
# variable global PROJ_LIB suele apuntar al proj.db de otro programa (p. ej. PostgreSQL) y PROJ de mod_spatialite
# dice "no database context". Se resuelve por conexion, sin tocar el archivo ni el entorno del proceso.

_SRID_IN_SQL = re.compile(r"(?<![\w.])(\d{4,6})(?![\w.])")
_SRS_ROWS: dict[int, tuple | None] = {}
_BASE_SRIDS = (4326, 3857)


def srids_in_sql(sql: str) -> list[int]:
    """Numeros de 4 a 6 digitos del SQL (candidatos a codigo EPSG para ST_Transform/SetSRID); los que no sean EPSG se ignoran."""
    return sorted({int(m) for m in _SRID_IN_SQL.findall(sql or "")})


def _srs_row(srid: int) -> tuple | None:
    """Fila de spatial_ref_sys para un EPSG (via pyproj) o None si no existe/no se puede resolver."""
    if srid not in _SRS_ROWS:
        row = None
        try:
            import warnings

            import pyproj

            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                crs = pyproj.CRS.from_epsg(srid)
                row = (srid, "epsg", srid, crs.name, crs.to_proj4() or "", crs.to_wkt())
        except Exception:  # noqa: BLE001 - no es un EPSG valido (o falta pyproj): simplemente no se agrega
            row = None
        _SRS_ROWS[srid] = row
    return _SRS_ROWS[srid]


def _proj_db_for(ext: str) -> str | None:
    """proj.db de la MISMA instalacion que mod_spatialite (<raiz>/share/proj/proj.db)."""
    base = Path(ext).resolve().parent
    for cand in (base.parent / "share" / "proj" / "proj.db", base / "share" / "proj" / "proj.db"):
        if cand.is_file():
            return str(cand)
    return None


async def _prepare_transform(conn: aiosqlite.Connection, ext: str, extra_srids: Iterable[int], *, readonly: bool = True) -> None:
    """Deja funcionando ST_Transform en esta conexion (antes de activar query_only). La tabla temporal solo se crea en
    conexiones de lectura y en las de escritura sobre un GeoPackage (que no tiene `spatial_ref_sys`); en una BD nueva de
    SpatiaLite taparia a la `spatial_ref_sys` real que crea InitSpatialMetaData."""
    proj_db = _proj_db_for(ext)
    if proj_db:
        with contextlib.suppress(Exception):
            await (await conn.execute("SELECT PROJ_SetDatabasePath(?)", (proj_db,))).fetchall()
    names = {r[0] for r in await (await conn.execute(
        "SELECT name FROM sqlite_master WHERE name IN ('spatial_ref_sys', 'gpkg_spatial_ref_sys')")).fetchall()}
    if "spatial_ref_sys" in names:                     # SpatiaLite nativo: ya tiene su tabla
        return
    if not readonly and "gpkg_spatial_ref_sys" not in names:
        return                                         # escritura en una BD NUEVA: InitSpatialMetaData creara la suya
    wanted = set(_BASE_SRIDS) | {int(s) for s in extra_srids}
    with contextlib.suppress(Exception):               # SRIDs que usan las capas del propio GeoPackage
        for (sid,) in await (await conn.execute("SELECT DISTINCT srs_id FROM gpkg_geometry_columns")).fetchall():
            wanted.add(int(sid))
    rows = [r for r in (_srs_row(s) for s in sorted(wanted) if s > 0) if r]
    if not rows:
        return
    await conn.execute("CREATE TEMP TABLE IF NOT EXISTS spatial_ref_sys (srid INTEGER NOT NULL PRIMARY KEY, auth_name TEXT NOT NULL, "
                       "auth_srid INTEGER NOT NULL, ref_sys_name TEXT, proj4text TEXT NOT NULL, srtext TEXT)")
    await conn.executemany("INSERT OR IGNORE INTO temp.spatial_ref_sys VALUES (?,?,?,?,?,?)", rows)
    await conn.commit()                                # sin transaccion abierta (otras funciones de SpatiaLite abren la suya)


async def connect(db_path: str, *, readonly: bool = True, srids: Iterable[int] = ()) -> aiosqlite.Connection:
    """Abre la conexion a la BD y carga la extension SpatiaLite si esta disponible.

    Por defecto es de SOLO LECTURA (``mode=ro`` + ``PRAGMA query_only=ON``): es la barrera dura bajo el
    sql_guard. Las escrituras piden ``readonly=False`` de forma explicita (conexion rw separada).
    mod_spatialite se carga SOLO desde una ruta absoluta resuelta (nunca por nombre: DLL hijacking) y la
    carga de extensiones se desactiva justo despues.

    Si algo falla antes de devolverla se CIERRA (no queda el hilo de aiosqlite ni el archivo abiertos).
    El motivo por el que mod_spatialite no cargo se registra en el log (antes se tragaba en silencio)."""
    if gdb.is_gdb(db_path):                            # se lee con GDAL (ver query y las funciones de esquema)
        raise ValueError(gdb.READ_ONLY_MESSAGE)
    if readonly:
        conn = await aiosqlite.connect(_ro_uri(db_path), uri=True)
    else:
        conn = await aiosqlite.connect(db_path)
    try:
        # temporales (ORDER BY/GROUP BY) en RAM. Va PRIMERO: cambiar temp_store BORRA las tablas temporales ya creadas
        # (la spatial_ref_sys temporal de _prepare_transform).
        with contextlib.suppress(Exception):
            await conn.execute("PRAGMA temp_store = MEMORY")
        ext = ext_path()
        if ext:
            ext = str(Path(ext).resolve())
            _ensure_dll_search_path(ext)
            await conn.enable_load_extension(True)
            try:
                await conn.load_extension(ext)
                # Sin este modo, ST_Area/ST_IsValid/ST_Centroid... devuelven NULL (o -1) sobre las geometrias de un
                # GeoPackage (blob GPB, no el de SpatiaLite). "Amphibious" lee los dos formatos, asi que sirve igual
                # para un .sqlite de SpatiaLite nativo.
                with contextlib.suppress(Exception):  # libspatialite antiguo sin la funcion: queda como antes
                    await (await conn.execute("SELECT EnableGpkgAmphibiousMode()")).fetchall()
                try:  # ST_Transform: proj.db correcto + spatial_ref_sys temporal en GeoPackage
                    await _prepare_transform(conn, ext, srids, readonly=readonly)
                except Exception as exc:  # noqa: BLE001 - sin esto solo falla ST_Transform; el resto de la consulta sigue
                    log.warning("no se pudo preparar ST_Transform en %s: %s", db_path, exc)
            except Exception as exc:  # noqa: BLE001
                log.warning("mod_spatialite no cargo desde %s: %s", ext, exc)
            finally:
                with contextlib.suppress(Exception):
                    await conn.enable_load_extension(False)
        else:
            log.warning("mod_spatialite no esta disponible (sin ruta configurada); define MOD_SPATIALITE.")
        if readonly:
            await conn.execute("PRAGMA query_only = ON")
            with contextlib.suppress(Exception):  # Python < 3.11 no tiene setlimit: sigue el tope de resultado
                await conn._execute(conn._conn.setlimit, sqlite3.SQLITE_LIMIT_LENGTH, MAX_VALUE_BYTES)
        # PRAGMAs de rendimiento (solo de sesion -- no se persisten en el archivo,
        # a diferencia de journal_mode, que por eso NO se toca aqui: cambiarlo
        # reescribiria el formato en disco del archivo del usuario sin que lo pida).
        # Ayudan sobre todo en consultas espaciales/analiticas sobre tablas grandes.
        with contextlib.suppress(Exception):
            await conn.execute("PRAGMA cache_size = -64000")  # ~64 MB de cache de paginas
            await conn.execute("PRAGMA mmap_size = 268435456")  # 256 MB de mmap para lecturas
    except BaseException:
        await conn.close()
        raise
    return conn


_spatialite_load_ok: bool | None = None


def verify_extension_loads(ext_path: str) -> bool:
    """Prueba REAL de carga de un .dll/.so/.dylib de mod_spatialite concreto
    (sin memoizar -- para verificar un candidato puntual, p. ej. durante la
    instalacion, antes de registrarlo como bueno en atlasgeo_config.json)."""
    _ensure_dll_search_path(ext_path)
    try:
        probe = sqlite3.connect(":memory:")
        try:
            probe.enable_load_extension(True)
            probe.load_extension(ext_path)
            probe.enable_load_extension(False)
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
    ext = ext_path()
    if not ext:
        _spatialite_load_ok = False
        return False
    _spatialite_load_ok = verify_extension_loads(ext)
    return _spatialite_load_ok


def quote_ident(name: str) -> str:
    """Cita un identificador SQLite con comillas dobles escapando ``"`` (admite espacios, acentos, reservadas)."""
    if not isinstance(name, str) or not name or "\x00" in name:
        raise ValueError(f"identificador SQL no valido: {name!r}")
    return '"' + name.replace('"', '""') + '"'


def _quote_lit(value: str) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def _safe_alias(alias: str) -> str:
    """Alias de ATTACH: identificador simple, distinto de los reservados main/temp."""
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,63}", alias or ""):
        raise ValueError(f"alias de ATTACH no valido: {alias!r} (solo letras, digitos y _).")
    if alias.lower() in _RESERVED_ALIASES:
        raise ValueError(f"alias de ATTACH reservado: {alias!r} ('main' y 'temp' no se pueden usar).")
    return alias


async def _query_gdb(db_path: str, sql: str, params: tuple, is_select: bool, limit: int,
                     attach: dict[str, str] | None) -> dict[str, Any]:
    """Lectura de una Geodatabase con GDAL (dialecto SQLite de GDAL, con las funciones de SpatiaLite)."""
    if not is_select:
        raise ValueError(gdb.READ_ONLY_MESSAGE)
    if attach:
        raise ValueError(f"una Geodatabase no admite 'attach'. {gdb.READ_ONLY_MESSAGE}")
    sql = validate_read(sql, "sqlite")
    safe_limit = max(1, min(int(limit), MAX_ROW_LIMIT))
    try:
        return await asyncio.wait_for(asyncio.to_thread(gdb.query, db_path, sql, tuple(params), safe_limit),
                                      timeout=QUERY_TIMEOUT_S)
    except asyncio.TimeoutError:
        raise TimeoutError(f"la consulta supero {QUERY_TIMEOUT_S:.0f} s: acota con WHERE/LIMIT.") from None


async def resolve_object(db_path: str, name: str) -> str:
    """Nombre REAL (tabla o vista) en sqlite_master: exige que EXISTA y devuelve su grafia exacta.

    Reemplaza la antigua lista blanca de caracteres: acepta "Red Vial", acentos y palabras reservadas
    (se citan despues con quote_ident) pero rechaza cualquier cosa que no sea un objeto de la BD."""
    if not isinstance(name, str) or not name.strip():
        raise ValueError(f"identificador SQL no valido: {name!r}")
    if gdb.is_gdb(db_path):
        return await asyncio.to_thread(gdb.resolve_layer, db_path, name)
    res = await query(
        db_path,
        "SELECT name FROM sqlite_master WHERE type IN ('table','view') AND (name = ? OR lower(name) = lower(?)) "
        "ORDER BY (name = ?) DESC LIMIT 1",
        params=(name, name, name),
        is_select=True,
        limit=1,
    )
    if not res["rows"]:
        raise ValueError(f"la tabla o vista {name!r} no existe en la BD.")
    return res["rows"][0][0]


async def resolve_column(db_path: str, table: str, column: str) -> str:
    """Nombre REAL de una columna de ``table`` (ya resuelta); exige que exista."""
    if gdb.is_gdb(db_path):
        return await asyncio.to_thread(gdb.resolve_column, db_path, table, column)
    res = await query(db_path, f"PRAGMA table_xinfo({quote_ident(table)})", is_select=True, limit=MAX_ROW_LIMIT)
    names = [r[1] for r in res["rows"]]
    if column in names:
        return column
    for n in names:
        if isinstance(column, str) and n.lower() == column.lower():
            return n
    raise ValueError(f"la columna {column!r} no existe en '{table}' (columnas: {', '.join(names[:30])}).")


async def _fetch_capped(cursor: Any, max_rows: int) -> tuple[list[Any], bool]:
    """Lee hasta ``max_rows`` filas sin pasar de MAX_RESULT_BYTES acumulados (devuelve (filas, recortado))."""
    rows: list[Any] = []
    total = 0
    while len(rows) < max_rows:
        batch = await cursor.fetchmany(min(64, max_rows - len(rows)))
        if not batch:
            break
        for row in batch:
            rows.append(row)
            total += sum(len(v) if isinstance(v, (str, bytes, bytearray)) else 8 for v in row)
            if total > MAX_RESULT_BYTES:
                return rows, True
    return rows, False


async def query(
    db_path: str,
    sql: str,
    params: tuple = (),
    is_select: bool = False,
    limit: int = 20,
    attach: dict[str, str] | None = None,
    confirm_destructive: bool = False,
) -> Any:
    """Ejecuta una consulta contra la BD y devuelve columnas/filas/truncado.

    Toda sentencia pasa por ``sql_guard`` (validate_read / validate_write): una sola sentencia, solo
    SELECT/WITH o PRAGMA de introspeccion en lectura, sin funciones peligrosas. La lectura usa una conexion
    ``mode=ro`` con ``query_only``; la escritura (``is_select=False``) exige validate_write y abre una
    conexion rw separada (``confirm_destructive`` para DROP TABLE/TRUNCATE/DELETE-UPDATE sin WHERE).

    Para SELECT/WITH el limite se empuja AL SQL (subquery + LIMIT), nunca se
    trae la tabla entera a memoria de Python antes de truncar -- critico para
    tablas de millones de filas (mismo patron que gateway/postgis.py:query).
    PRAGMA se ejecuta tal cual y se trunca del lado Python (sus resultados
    son metadatos, siempre chicos, nunca una tabla de datos).

    ``attach``: {alias: nombre_registrado_o_ruta} (max 10) para hacer JOIN entre varias
    BDs en una sola consulta (ATTACH DATABASE de solo lectura bajo un alias saneado; se hace
    DETACH siempre al terminar, incluso si la consulta falla).
    """
    if gdb.is_gdb(db_path):
        return await _query_gdb(db_path, sql, params, is_select, limit, attach)
    if not Path(db_path).is_file():
        raise FileNotFoundError(f"BD no encontrada: {db_path}")

    if is_select:
        sql = validate_read(sql, "sqlite")
    else:
        sql = validate_write(sql, "sqlite", confirm_destructive=confirm_destructive)
    is_pragma = sql[:6].upper() == "PRAGMA"
    safe_limit = max(1, min(int(limit), MAX_ROW_LIMIT))
    if attach and len(attach) > MAX_ATTACH:
        raise ValueError(f"demasiadas BDs adjuntas ({len(attach)}); el maximo es {MAX_ATTACH}.")
    attach_targets: list[tuple[str, str]] = []
    for alias, target in (attach or {}).items():
        target_path = resolve_db_path(target)
        if gdb.is_gdb(target_path):
            raise ValueError(f"'{target}' es una Geodatabase: no se puede adjuntar (ATTACH). {gdb.READ_ONLY_MESSAGE}")
        attach_targets.append((_safe_alias(alias), target_path))

    conn = await connect(db_path, readonly=is_select, srids=srids_in_sql(sql))
    attached: list[str] = []

    async def _run() -> Any:
        for safe_alias, target_path in attach_targets:
            uri = _ro_uri(target_path) if is_select else Path(target_path).resolve().as_uri()
            await conn.execute(f"ATTACH DATABASE ? AS {safe_alias}", (uri,))
            attached.append(safe_alias)

        if is_select and not is_pragma:
            # PRAGMA no se puede envolver en un subquery; SELECT/WITH si.
            # Se pide limit+1: si llega esa fila extra hay mas datos (truncated exacto; con `>= limit`
            # una tabla de justo `limit` filas se marcaba truncada).
            wrapped = f"SELECT * FROM ({sql}) AS _atlasgeo_sub LIMIT {safe_limit + 1}"
            async with conn.execute(wrapped, params) as cursor:
                rows, capped = await _fetch_capped(cursor, safe_limit + 1)
                cols = [d[0] for d in cursor.description] if cursor.description else []
            return {"columns": cols, "rows": rows[:safe_limit], "truncated": capped or len(rows) > safe_limit}
        if is_pragma:
            async with conn.execute(sql, params) as cursor:
                rows, capped = await _fetch_capped(cursor, safe_limit + 1)
                cols = [d[0] for d in cursor.description] if cursor.description else []
            truncated = capped or len(rows) > safe_limit
            return {"columns": cols, "rows": rows[:safe_limit], "truncated": truncated}
        async with conn.execute(sql, params) as cursor:
            await conn.commit()
            return {"affected": cursor.rowcount}

    try:
        try:
            return await asyncio.wait_for(_run(), timeout=QUERY_TIMEOUT_S)
        except asyncio.TimeoutError:
            with contextlib.suppress(Exception):
                conn.interrupt()
            raise TimeoutError(
                f"la consulta supero {QUERY_TIMEOUT_S:.0f} s y se interrumpio: acota con WHERE/LIMIT o crea un indice."
            ) from None
    finally:
        for alias in reversed(attached):
            with contextlib.suppress(Exception):
                await conn.execute(f"DETACH DATABASE {alias}")
        await conn.close()


# Metadatos de SpatiaLite/GeoPackage que no son datos del usuario.
_META_TABLE_RE = re.compile(
    r"^(sqlite_.*|gpkg_.*|rtree_.*|idx_.*|geometry_columns.*|spatial_ref_sys.*|spatialindex|views_.*|virts_.*|"
    r"knn.*|spatialite_history|sql_statements_log|elementarygeometries|geom_cols_ref_sys|data_licenses|"
    r"vector_layers.*|raster_coverages.*|vector_coverages.*|se_.*)$",
    re.IGNORECASE,
)


async def list_tables(db_path: str) -> list[str]:
    """Tablas y vistas de DATOS (sin metadatos de SpatiaLite/GeoPackage ni indices R-Tree)."""
    if gdb.is_gdb(db_path):
        return await asyncio.to_thread(gdb.list_tables, db_path)
    sql = "SELECT name FROM sqlite_master WHERE type IN ('table','view') ORDER BY name;"
    res = await query(db_path, sql, is_select=True, limit=MAX_ROW_LIMIT)
    return [r[0] for r in res["rows"] if not _META_TABLE_RE.match(r[0] or "")]


async def object_exists(db_path: str, name: str) -> bool:
    if gdb.is_gdb(db_path):
        return name in await asyncio.to_thread(gdb.list_tables, db_path)
    res = await query(
        db_path, "SELECT 1 FROM sqlite_master WHERE name = ? LIMIT 1", params=(name,), is_select=True, limit=1
    )
    return bool(res["rows"])


async def list_layers(db_path: str) -> list[dict[str, Any]]:
    """Capas vectoriales (GeoPackage o SpatiaLite) con su columna y SRID.

    Comprueba antes que tabla de metadatos existe: en SpatiaLite puro no hay `gpkg_geometry_columns`
    (y consultarla lanzaba OperationalError); en un GeoPackage sin SpatiaLite no hay `geometry_columns`."""
    if gdb.is_gdb(db_path):
        return await asyncio.to_thread(gdb.list_layers, db_path)
    if await object_exists(db_path, "gpkg_geometry_columns"):
        res = await query(
            db_path,
            "SELECT table_name, column_name, geometry_type_name, srs_id FROM gpkg_geometry_columns;",
            is_select=True,
            limit=1000,
        )
        if res["rows"]:
            return [
                {"table": r[0], "geometry_column": r[1], "type": r[2], "srid": r[3]}
                for r in res["rows"]
            ]
    if await object_exists(db_path, "geometry_columns"):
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
    return []


async def table_schema(db_path: str, table: str) -> list[dict[str, Any]]:
    if gdb.is_gdb(db_path):
        return await asyncio.to_thread(gdb.table_schema, db_path, table)
    real = await resolve_object(db_path, table)
    res = await query(db_path, f"PRAGMA table_info({quote_ident(real)})", is_select=True, limit=500)
    return [
        {"cid": r[0], "name": r[1], "type": r[2], "notnull": r[3], "pk": r[5]}
        for r in res["rows"]
    ]


def is_gpkg_path(db_path: str) -> bool:
    return Path(db_path).suffix.lower() == ".gpkg"


async def create_index(db_path: str, table: str, column: str) -> dict[str, Any]:
    """Crea (o confirma, IF NOT EXISTS) un indice B-Tree estandar sobre una
    columna alfanumerica. Operacion segura: no toca datos, siempre reversible
    con DROP INDEX -- por eso no pasa por el sandbox de validate_script."""
    safe_table = await resolve_object(db_path, table)
    safe_col = await resolve_column(db_path, safe_table, column)
    index_name = f"idx_{safe_table}_{safe_col}"
    conn = await connect(db_path, readonly=False)   # escritura: conexion rw separada de la de lectura
    try:
        await conn.execute(
            f"CREATE INDEX IF NOT EXISTS {quote_ident(index_name)} "
            f"ON {quote_ident(safe_table)}({quote_ident(safe_col)})"
        )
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
    safe_table = await resolve_object(db_path, table)
    safe_col = await resolve_column(db_path, safe_table, geom_column)
    if is_geopackage is None:
        is_geopackage = is_gpkg_path(db_path)
    index_table = f"rtree_{safe_table}_{safe_col}" if is_geopackage else f"idx_{safe_table}_{safe_col}"
    out = {
        "table": safe_table,
        "geometry_column": safe_col,
        "type": "rtree",
        "geopackage": is_geopackage,
    }
    if await object_exists(db_path, index_table):
        return {**out, "already_existed": True}
    conn = await connect(db_path, readonly=False)   # escritura: conexion rw separada
    try:
        fn = "gpkgAddSpatialIndex" if is_geopackage else "CreateSpatialIndex"
        try:
            async with conn.execute(f"SELECT {fn}({_quote_lit(safe_table)}, {_quote_lit(safe_col)})") as cur:
                row = await cur.fetchone()
        except sqlite3.OperationalError as exc:  # sin mod_spatialite: "no such function"
            raise ValueError(
                f"No se pudo crear el indice espacial en '{table}.{geom_column}': {exc} "
                "(mod_spatialite no disponible o tabla/columna inexistente)."
            ) from exc
        if not row or row[0] != 1:
            raise ValueError(
                f"{fn}('{table}', '{geom_column}') no creo el indice (devolvio {row[0] if row else None!r}): "
                "revisa que la tabla y la columna de geometria existan y esten registradas."
            )
        await conn.commit()
    finally:
        await conn.close()
    return out


async def _gpkg_extent(db_path: str, table: str, column: str) -> dict[str, Any] | None:
    """Extent de una capa GeoPackage sin mod_spatialite: las geometrias son blobs GPB (Extent()/Mbr*() de
    SpatiaLite no las entienden). Usa `gpkg_contents` (min_x..max_y) y, si vienen vacios, el indice R-Tree."""
    res = await query(
        db_path,
        "SELECT min_x, min_y, max_x, max_y FROM gpkg_contents WHERE table_name = ?",
        params=(table,),
        is_select=True,
        limit=1,
    )
    box = None
    if res["rows"] and all(v is not None for v in res["rows"][0]):
        box = [float(v) for v in res["rows"][0]]
    if box is None:
        rt = f"rtree_{table}_{column}"
        if await object_exists(db_path, rt):
            r = await query(
                db_path,
                f"SELECT MIN(minx), MIN(miny), MAX(maxx), MAX(maxy) FROM {quote_ident(rt)}",
                is_select=True,
                limit=1,
            )
            if r["rows"] and all(v is not None for v in r["rows"][0]):
                box = [float(v) for v in r["rows"][0]]
    if box is None:
        if not res["rows"]:
            return None          # la tabla no esta en gpkg_contents: probar el camino SpatiaLite
        raise ValueError(
            f"El extent de '{table}' no esta en gpkg_contents ni hay indice R-Tree: la capa esta vacia o "
            "sin estadisticas (recalcula con ogr2ogr/QGIS)."
        )
    minx, miny, maxx, maxy = box
    wkt = (f"POLYGON(({minx} {miny}, {maxx} {miny}, {maxx} {maxy}, {minx} {maxy}, {minx} {miny}))")
    return {"table": table, "geometry_column": column, "wkt": wkt, "bbox": box, "source": "gpkg_contents"}


async def layer_extent(db_path: str, table: str, geom_column: str = "geom") -> dict[str, Any]:
    """Bounding box (extent) de una capa: WKT + [minx, miny, maxx, maxy].

    OJO: en SpatiaLite (a diferencia de PostGIS) la funcion agregada se llama
    ``Extent()``, SIN el prefijo ``ST_``. Se calcula una sola vez en un CTE
    (no 4 veces, una por cada Mbr*) para no recorrer la tabla 4 veces."""
    if gdb.is_gdb(db_path):
        return await asyncio.to_thread(gdb.layer_extent, db_path, table)
    safe_table = await resolve_object(db_path, table)
    safe_col = await resolve_column(db_path, safe_table, geom_column)
    if await object_exists(db_path, "gpkg_contents"):
        gp = await _gpkg_extent(db_path, safe_table, safe_col)
        if gp is not None:
            return gp
    try:
        res = await query(
            db_path,
            f"WITH e AS (SELECT Extent({quote_ident(safe_col)}) AS ext FROM {quote_ident(safe_table)}) "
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