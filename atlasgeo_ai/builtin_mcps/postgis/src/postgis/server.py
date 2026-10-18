import asyncio
import json
import re
from typing import Any, Dict, List, Literal, Optional

import asyncpg
from mcp.server.fastmcp import FastMCP

from atlasgeo_ai.executor.sql_guard import (
    SQLConfirmationRequired,
    SQLGuardError,
    validate_read,
    validate_write,
)
from src.setting.config import (
    COMMAND_TIMEOUT_S,
    DB_HOST,
    DB_NAME,
    DB_PASSWORD,
    DB_PORT,
    DB_USER,
    STATEMENT_TIMEOUT_MS,
    require_password,
)
from src.setting.logger import get_logger

# Logging centralizado en ~/.atlasgeo/logs/postgis.log
log = get_logger("postgis-mcp")

# Inicializar servidor MCP
mcp = FastMCP("PostGIS-Async-Server")

pool: Optional[asyncpg.Pool] = None
_pool_key: Optional[tuple] = None
_pool_lock: Optional[asyncio.Lock] = None

MAX_ROW_LIMIT = 500
# Las escrituras/DDL (CREATE INDEX, ALTER TABLE sobre tablas grandes) pueden tardar mas que una lectura.
WRITE_STATEMENT_TIMEOUT_MS = 600_000
# Longitud maxima de un identificador PostgreSQL (NAMEDATALEN - 1).
_MAX_IDENT = 63


class PgError(RuntimeError):
    """Error de PostgreSQL: se PROPAGA (antes pg_execute devolvia "Error SQL: ..." como un str y los
    llamadores lo trataban como resultado: "Se repararon exitosamente Error SQL...")."""


class IdentifierError(PgError):
    """Un nombre de esquema/tabla/columna no es valido o no existe."""


def _clamp_limit(limit: Any, default: int = 50) -> int:
    try:
        n = int(limit)
    except (TypeError, ValueError):
        return default
    return max(1, min(n, MAX_ROW_LIMIT))


# ------------------------------------------------------------------ identificadores

def ident(name: Any) -> str:
    """Cita un identificador SQL con comillas dobles escapando ``"`` (``a"b`` -> ``"a""b"``).

    Es la UNICA forma de interpolar un nombre de esquema/tabla/columna en SQL de este servidor."""
    if not isinstance(name, str) or not name or "\x00" in name:
        raise IdentifierError(f"identificador SQL no valido: {name!r}")
    if len(name.encode("utf-8")) > _MAX_IDENT:
        raise IdentifierError(f"identificador demasiado largo (> {_MAX_IDENT} bytes): {name[:40]!r}...")
    return '"' + name.replace('"', '""') + '"'


def _qualified(schema: str, table: str) -> str:
    return f"{ident(schema)}.{ident(table)}"


def _derived_name(prefix: str, *parts: str) -> str:
    """Nombre derivado (indices) recortado a 63 bytes para que coincida con lo que guarda PostgreSQL."""
    raw = "_".join((prefix, *parts))
    return raw.encode("utf-8")[:_MAX_IDENT].decode("utf-8", "ignore")


async def _require_table(schema: str, table: str) -> None:
    """Exige que ``schema.table`` exista (tabla/vista/vista materializada/foreign table)."""
    ok = await pg_execute(
        "SELECT 1 FROM information_schema.tables WHERE table_schema = $1 AND table_name = $2 LIMIT 1",
        (schema, table),
        fetch_mode="val",
    )
    if not ok:
        raise IdentifierError(f"la tabla {schema}.{table} no existe (o no tienes permisos para verla).")


async def _require_columns(schema: str, table: str, *columns: str) -> None:
    """Exige que ``schema.table`` exista y tenga TODAS las columnas dadas."""
    wanted = sorted(set(columns))
    rows = await pg_execute(
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_schema = $1 AND table_name = $2 AND column_name = ANY($3::text[])",
        (schema, table, wanted),
        fetch_mode="all",
    )
    found = {r["column_name"] for r in rows if isinstance(r, dict) and "column_name" in r}
    missing = [c for c in wanted if c not in found]
    if missing:
        raise IdentifierError(
            f"{schema}.{table} no existe, no tienes permisos, o le faltan las columnas: {', '.join(missing)}."
        )


# ------------------------------------------------------------------ logs sin literales

_STR_LITERAL = re.compile(r"(?:\b[eE])?'(?:[^']|'')*'")
_DOLLAR_LITERAL = re.compile(r"\$\$.*?\$\$|\$([A-Za-z_]\w*)\$.*?\$\1\$", re.DOTALL)


def redact_sql(sql: Any, max_len: int = 200) -> str:
    """SQL apto para logs: literales ('...' y $$...$$) sustituidos por '?', espacios colapsados, <= 200 chars."""
    text = _DOLLAR_LITERAL.sub("'?'", str(sql))
    text = _STR_LITERAL.sub("'?'", text)
    text = " ".join(text.split())
    return text if len(text) <= max_len else text[:max_len] + "..."


# ------------------------------------------------------------------ pool

def _creds() -> tuple:
    return (DB_USER, DB_PASSWORD, DB_HOST, str(DB_PORT), DB_NAME)


async def _close_pool() -> None:
    global pool, _pool_key
    old, pool, _pool_key = pool, None, None
    if old is not None:
        try:
            await old.close()
        except Exception as exc:  # noqa: BLE001 - cerrar es best-effort
            log.warning(f"[postgis] error cerrando el pool: {exc}")


async def get_pool() -> asyncpg.Pool:
    """Pool de conexiones asincronas. Se recrea si cambian las credenciales; la creacion es atomica."""
    global pool, _pool_key, _pool_lock
    if _pool_lock is None:
        _pool_lock = asyncio.Lock()
    async with _pool_lock:
        if pool is not None and _pool_key != _creds():
            await _close_pool()
        if pool is None:
            password = require_password(DB_PASSWORD)   # sin contraseña por defecto: error claro
            log.info(
                f"[postgis] creando pool -> {DB_USER}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
            )
            pool = await asyncpg.create_pool(
                user=DB_USER,
                password=password,
                host=DB_HOST,
                port=int(DB_PORT),
                database=DB_NAME,
                min_size=1,
                max_size=10,
                command_timeout=COMMAND_TIMEOUT_S,
                server_settings={
                    "statement_timeout": str(STATEMENT_TIMEOUT_MS),
                    "idle_in_transaction_session_timeout": str(STATEMENT_TIMEOUT_MS),
                    "application_name": "atlasgeo-postgis-mcp",
                },
            )
            _pool_key = _creds()
        return pool


async def pg_execute(
    query: str, params: tuple = (), fetch_mode: Literal["all", "val", "status"] = "all"
) -> Any:
    """
    Función centralizada para ejecutar cualquier consulta en PostGIS.
    - fetch_mode='all': Devuelve lista de diccionarios (SELECT).
    - fetch_mode='val': Devuelve un único valor (COUNT, ST_Extent, etc.).
    - fetch_mode='status': Para comandos de escritura (INSERT, UPDATE, DELETE, CREATE).
    'all' y 'val' corren SIEMPRE en una transaccion ``readonly=True`` (defensa en profundidad bajo
    sql_guard); 'status' usa un statement_timeout mas amplio (DDL sobre tablas grandes).
    Ante un error SQL lanza `PgError` (no devuelve texto).
    """
    db = await get_pool()
    async with db.acquire() as conn:
        try:
            if fetch_mode in ("all", "val"):
                async with conn.transaction(readonly=True):
                    if fetch_mode == "all":
                        records = await conn.fetch(query, *params)
                        return [dict(r) for r in records]
                    return await conn.fetchval(query, *params)
            elif fetch_mode == "status":
                await conn.execute(f"SET statement_timeout = {int(WRITE_STATEMENT_TIMEOUT_MS)}")
                try:
                    return await conn.execute(query, *params)
                finally:
                    await conn.execute(f"SET statement_timeout = {int(STATEMENT_TIMEOUT_MS)}")
            raise ValueError(f"fetch_mode no valido: {fetch_mode!r}")
        except ValueError:
            raise
        except Exception as e:
            # Sin literales en el log: el SQL se reduce a su forma y el mensaje se trunca.
            log.error(f"[postgis] error en consulta SQL: {str(e)[:200]} | Query: {redact_sql(query)}")
            raise PgError(str(e)) from e


# ==============================================================================
# 1. HERRAMIENTAS LIBRES PARA QUE EL AGENTE ESCRIBA Y EJECUTE CONSULTAS
# ==============================================================================


@mcp.tool()
async def execute_read_query(query: str, limit: int = 50) -> str:
    """
    Permite al agente ejecutar cualquier consulta SQL de LECTURA (SELECT, WITH/CTE).
    Una sola sentencia; se rechazan DML/DDL dentro del WITH, SELECT INTO y funciones de archivos/red/sistema.

    CONSEJO ESPACIAL: Transforma geometrías a GeoJSON o WKT en el SELECT:
    Ejemplo: SELECT id, ST_AsGeoJSON(geom) as geom FROM mi_tabla;
    """
    try:
        normalized = validate_read(query, "postgres")
    except SQLGuardError as exc:
        return f"Error: {exc.reason}"

    safe_query = f"SELECT * FROM ({normalized}) AS subquery LIMIT $1"
    try:
        res = await pg_execute(safe_query, (_clamp_limit(limit),), fetch_mode="all")
    except PgError as exc:
        return f"Error SQL: {exc}"
    return json.dumps(res, default=str, ensure_ascii=False)


@mcp.tool()
async def execute_write_query(query: str, confirm_destructive: bool = False) -> str:
    """
    Permite al agente ejecutar UNA sentencia de ESCRITURA o DDL
    (INSERT, UPDATE, DELETE, CREATE TABLE, ALTER TABLE, DROP TABLE).

    Requieren `confirm_destructive=true` (y que el USUARIO lo haya confirmado antes en el chat):
    DROP TABLE, TRUNCATE y DELETE/UPDATE sin WHERE.
    Estan BLOQUEADAS siempre: COPY, DO, CREATE/ALTER/DROP EXTENSION, ALTER SYSTEM, ROLE/USER, GRANT/REVOKE,
    DROP DATABASE/SCHEMA y TRUNCATE ... CASCADE.
    """
    try:
        normalized = validate_write(query, "postgres", confirm_destructive=bool(confirm_destructive))
    except SQLConfirmationRequired as exc:
        return (f"Error: operacion destructiva ({exc.operation}). Pidele confirmacion explicita al usuario y "
                "repite la llamada con confirm_destructive=true.")
    except SQLGuardError as exc:
        return f"Error: {exc.reason}"

    try:
        res = await pg_execute(normalized, fetch_mode="status")
    except PgError as exc:
        return f"Error SQL: {exc}"
    return f"Resultado de ejecución: {res}"


# ==============================================================================
# 2. INSPECCIÓN Y EXPLORACIÓN AUTÓNOMA DEL ESQUEMA
# ==============================================================================


@mcp.tool()
async def list_tables(schema: str = "public") -> List[str]:
    """Retorna la lista de todas las tablas en un esquema específico."""
    query = """
        SELECT table_name
        FROM information_schema.tables
        WHERE table_schema = $1 AND table_type = 'BASE TABLE' AND table_name != 'spatial_ref_sys';
    """
    res = await pg_execute(query, (schema,), fetch_mode="all")   # un error SQL se propaga (no es "[]")
    return [r["table_name"] for r in res]


@mcp.tool()
async def list_spatial_layers(schema: str = "public") -> List[Dict[str, Any]]:
    """Retorna las capas espaciales registradas en PostGIS con su SRID y tipo geométrico."""
    query = """
        SELECT f_table_name AS "table", f_geometry_column AS geometry_column, type, srid, coord_dimension
        FROM geometry_columns
        WHERE f_table_schema = $1;
    """
    return await pg_execute(query, (schema,), fetch_mode="all")


@mcp.tool()
async def get_table_schema(
    table_name: str, schema: str = "public"
) -> List[Dict[str, Any]]:
    """Obtiene los nombres de columna, tipos de datos y restricciones de una tabla."""
    query = """
        SELECT column_name, data_type, is_nullable, column_default
        FROM information_schema.columns
        WHERE table_schema = $1 AND table_name = $2
        ORDER BY ordinal_position;
    """
    return await pg_execute(query, (schema, table_name), fetch_mode="all")


@mcp.tool()
async def get_layer_extent(
    table_name: str, geom_column: str = "geom", schema: str = "public"
) -> str:
    """Calcula la caja delimitadora (Bounding Box / BBOX) en formato WKT."""
    await _require_columns(schema, table_name, geom_column)
    query = f"SELECT ST_AsText(ST_Extent({ident(geom_column)})) FROM {_qualified(schema, table_name)};"
    res = await pg_execute(query, fetch_mode="val")
    return (
        f"Extent para '{table_name}': {res}"
        if res
        else f"No se pudo obtener el extent para '{table_name}'."
    )


# ==============================================================================
# 3. INDEXACIÓN Y OPTIMIZACIÓN
# ==============================================================================


@mcp.tool()
async def create_standard_index(
    table_name: str, column_name: str, schema: str = "public"
) -> str:
    """Crea un índice B-Tree para columnas alfanuméricas."""
    await _require_columns(schema, table_name, column_name)
    index = ident(_derived_name("idx", table_name, column_name))
    query = (f"CREATE INDEX IF NOT EXISTS {index} ON {_qualified(schema, table_name)} "
             f"({ident(column_name)});")
    res = await pg_execute(query, fetch_mode="status")
    return f"Índice B-Tree creado en {table_name}({column_name}): {res}"


@mcp.tool()
async def create_spatial_index(
    table_name: str, geom_column: str = "geom", schema: str = "public"
) -> str:
    """Crea un índice espacial GiST en PostGIS. Esencial para acelerar consultas de proximidad/cruce."""
    await _require_columns(schema, table_name, geom_column)
    index = ident(_derived_name("sidx", table_name, geom_column))
    query = (f"CREATE INDEX IF NOT EXISTS {index} ON {_qualified(schema, table_name)} "
             f"USING GIST ({ident(geom_column)});")
    res = await pg_execute(query, fetch_mode="status")
    return f"Índice espacial GiST creado en {table_name}.{geom_column}: {res}"


# ==============================================================================
# 4. ANÁLISIS ESPACIAL Y OPERACIONES AVANZADAS
# ==============================================================================


@mcp.tool()
async def get_geojson_layer(
    table_name: str, geom_column: str = "geom", limit: int = 100, schema: str = "public"
) -> str:
    """Genera una FeatureCollection GeoJSON completa desde la base de datos."""
    await _require_columns(schema, table_name, geom_column)
    query = f"""
        SELECT jsonb_build_object(
            'type',     'FeatureCollection',
            'features', coalesce(jsonb_agg(features.feature), '[]'::jsonb)
        )::text
        FROM (
            SELECT jsonb_build_object(
                'type',       'Feature',
                'geometry',   ST_AsGeoJSON({ident(geom_column)})::jsonb,
                'properties', to_jsonb(inputs) - $2::text
            ) AS feature
            FROM (SELECT * FROM {_qualified(schema, table_name)} LIMIT $1) inputs
        ) features;
    """
    res = await pg_execute(query, (_clamp_limit(limit, 100), geom_column), fetch_mode="val")
    return str(res)


@mcp.tool()
async def spatial_buffer_search(
    table_name: str,
    lon: float,
    lat: float,
    radius_meters: float,
    geom_column: str = "geom",
    schema: str = "public",
    limit: int = 100,
) -> str:
    """Busca registros dentro de un radio en metros desde una coordenada WGS84 (maximo `limit` filas)."""
    await _require_columns(schema, table_name, geom_column)
    g = ident(geom_column)
    query = f"""
        SELECT *, ST_Distance({g}::geography, ST_SetSRID(ST_MakePoint($1, $2), 4326)::geography) as distance_meters
        FROM {_qualified(schema, table_name)}
        WHERE ST_DWithin({g}::geography, ST_SetSRID(ST_MakePoint($1, $2), 4326)::geography, $3)
        ORDER BY distance_meters ASC
        LIMIT $4;
    """
    res = await pg_execute(query, (lon, lat, radius_meters, _clamp_limit(limit, 100)), fetch_mode="all")
    return json.dumps(res, default=str, ensure_ascii=False)


@mcp.tool()
async def find_nearest_neighbors(
    table_name: str,
    lon: float,
    lat: float,
    k: int = 5,
    geom_column: str = "geom",
    schema: str = "public",
) -> str:
    """Encuentra los K vecinos más cercanos utilizando el operador de índice GiST (<->)."""
    await _require_columns(schema, table_name, geom_column)
    g = ident(geom_column)
    query = f"""
        SELECT *, ST_Distance({g}::geography, ST_SetSRID(ST_MakePoint($1, $2), 4326)::geography) as distance_meters
        FROM {_qualified(schema, table_name)}
        ORDER BY {g} <-> ST_SetSRID(ST_MakePoint($1, $2), 4326)
        LIMIT $3;
    """
    res = await pg_execute(query, (lon, lat, _clamp_limit(k, 5)), fetch_mode="all")
    return json.dumps(res, default=str, ensure_ascii=False)


@mcp.tool()
async def spatial_join(
    target_table: str,
    join_table: str,
    relationship: str = "ST_Intersects",
    target_geom: str = "geom",
    join_geom: str = "geom",
    limit: int = 50,
    schema: str = "public",
) -> str:
    """Realiza un cruce espacial (ST_Intersects, ST_Contains, ST_Within, ST_Touches, ST_Crosses)."""
    valid = ["ST_Intersects", "ST_Contains", "ST_Within", "ST_Touches", "ST_Crosses"]
    if relationship not in valid:
        return f"Relación no válida. Opciones: {', '.join(valid)}"
    await _require_columns(schema, target_table, target_geom)
    await _require_columns(schema, join_table, join_geom)

    query = f"""
        SELECT a.*, b.id as joined_feature_id
        FROM {_qualified(schema, target_table)} a
        JOIN {_qualified(schema, join_table)} b ON {relationship}(a.{ident(target_geom)}, b.{ident(join_geom)})
        LIMIT $1;
    """
    res = await pg_execute(query, (_clamp_limit(limit),), fetch_mode="all")
    return json.dumps(res, default=str, ensure_ascii=False)


@mcp.tool()
async def cluster_points_dbscan(
    table_name: str,
    eps_meters: float,
    min_points: int = 3,
    geom_column: str = "geom",
    schema: str = "public",
) -> str:
    """Agrupa geometrías puntuales utilizando el algoritmo de densidad DBSCAN (ST_ClusterDBSCAN)."""
    await _require_columns(schema, table_name, geom_column)
    query = f"""
        WITH clustered AS (
            SELECT *, ST_ClusterDBSCAN(ST_Transform({ident(geom_column)}, 3857), eps := $1, minpoints := $2) OVER () as cluster_id
            FROM {_qualified(schema, table_name)}
        )
        SELECT cluster_id, COUNT(*) as point_count FROM clustered GROUP BY cluster_id ORDER BY point_count DESC;
    """
    res = await pg_execute(query, (eps_meters, min_points), fetch_mode="all")
    return json.dumps(res, default=str, ensure_ascii=False)


# ==============================================================================
# 5. CALIDAD Y MANTENIMIENTO GEOMÉTRICO
# ==============================================================================


@mcp.tool()
async def validate_and_fix_geometries(
    table_name: str, geom_column: str = "geom", schema: str = "public"
) -> str:
    """Detecta y repara geometrías corruptas con ST_MakeValid."""
    await _require_columns(schema, table_name, geom_column)
    t, g = _qualified(schema, table_name), ident(geom_column)
    check_q = f"SELECT COUNT(*) FROM {t} WHERE NOT ST_IsValid({g});"
    invalid_count = await pg_execute(check_q, fetch_mode="val")   # PgError si la consulta falla

    if invalid_count == 0:
        return f"Todas las geometrías en '{table_name}' son válidas."

    fix_q = f"UPDATE {t} SET {g} = ST_MakeValid({g}) WHERE NOT ST_IsValid({g});"
    await pg_execute(fix_q, fetch_mode="status")
    return f"Se repararon exitosamente {invalid_count} geometrías en '{table_name}'."


@mcp.tool()
async def reproject_geometry_column(
    table_name: str, target_srid: int, geom_column: str = "geom", schema: str = "public"
) -> str:
    """Reproyecta la columna de geometría a un nuevo sistema de coordenadas (EPSG)."""
    try:
        srid = int(target_srid)
    except (TypeError, ValueError) as exc:
        raise IdentifierError(f"SRID no valido: {target_srid!r}") from exc
    if not 1 <= srid <= 998999:
        raise IdentifierError(f"SRID fuera de rango: {srid}")
    await _require_columns(schema, table_name, geom_column)
    g = ident(geom_column)
    query = f"""
        ALTER TABLE {_qualified(schema, table_name)}
        ALTER COLUMN {g} TYPE geometry(Geometry, {srid})
        USING ST_Transform({g}, {srid});
    """
    res = await pg_execute(query, fetch_mode="status")
    return f"Columna '{geom_column}' reproyectada a EPSG:{srid}. Status: {res}"


if __name__ == "__main__":
    mcp.run()
