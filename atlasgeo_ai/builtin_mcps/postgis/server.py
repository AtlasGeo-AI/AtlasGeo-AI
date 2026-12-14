import asyncio
import json
import logging
import re
from typing import Any, Dict, List, Literal, NamedTuple, Optional

import asyncpg

from atlasgeo_ai.builtin_mcps.server_kit import AtlasGeoFastMCP
from atlasgeo_ai.executor.sql_guard import (
    SQLConfirmationRequired,
    SQLGuardError,
    validate_read,
    validate_write,
)
from atlasgeo_ai.builtin_mcps.postgis.config import (
    COMMAND_TIMEOUT_S,
    DB_HOST,
    DB_NAME,
    DB_PASSWORD,
    DB_PORT,
    DB_USER,
    STATEMENT_TIMEOUT_MS,
    require_password,
)

# Logging centralizado en ~/.atlasgeo/logs/postgis.log
log = logging.getLogger(__name__)

mcp = AtlasGeoFastMCP("postgis", "PostGIS-Async-Server")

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
            log.warning("error cerrando el pool: %s", exc)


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
                "creando pool -> %s@%s:%s/%s", DB_USER, DB_HOST, DB_PORT, DB_NAME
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
            log.error("error en consulta SQL: %s | Query: %s", str(e)[:200], redact_sql(query))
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


# ------------------------------------------------------------------ sistema de coordenadas de cada capa
# Las tools espaciales NO asumen un CRS: leen el SRID de la columna (UTM 32618/32718, 4326, 3857, pies...) y calculan
# las distancias en metros con el metodo correcto para ese CRS.


class CrsInfo(NamedTuple):
    srid: int
    geographic: bool   # grados (lon/lat)
    metre: bool        # proyectado y en metros: distancias directas e indice GiST utilizable


def crs_kind(srtext: str | None) -> tuple[bool, bool]:
    """(geografico, en metros) a partir del WKT de spatial_ref_sys.srtext."""
    text = (srtext or "").lstrip().upper()
    geographic = text.startswith(("GEOGCS", "GEOGCRS", "GEODCRS"))
    metre = any(f'UNIT["{u}"' in text for u in ("METRE", "METER"))
    return geographic, (metre and not geographic)


async def column_crs(schema: str, table: str, geom_column: str) -> CrsInfo:
    """SRID y tipo de CRS de ``schema.table.geom_column`` (geometry_columns; si no consta, el de la primera geometria)."""
    srid = await pg_execute(
        "SELECT srid FROM geometry_columns WHERE f_table_schema = $1 AND f_table_name = $2 AND f_geometry_column = $3",
        (schema, table, geom_column),
        fetch_mode="val",
    )
    if not srid:
        srid = await pg_execute(
            f"SELECT ST_SRID({ident(geom_column)}) FROM {_qualified(schema, table)} WHERE {ident(geom_column)} IS NOT NULL LIMIT 1",
            (),
            fetch_mode="val",
        )
    if not srid:
        raise PgError(f"{schema}.{table}.{geom_column} no tiene SRID definido: asignale uno antes (reproject_geometry_column).")
    srtext = await pg_execute("SELECT srtext FROM spatial_ref_sys WHERE srid = $1", (int(srid),), fetch_mode="val")
    geographic, metre = crs_kind(srtext)
    return CrsInfo(int(srid), geographic, metre)


async def _plain_columns(schema: str, table: str, alias: str = "a", prefix: str = "", limit: int = 0) -> str:
    """Lista SELECT con las columnas NO geometricas (la geometria en hexadecimal gasta miles de tokens sin aportar nada)."""
    rows = await pg_execute(
        "SELECT column_name FROM information_schema.columns WHERE table_schema = $1 AND table_name = $2 "
        "AND udt_name NOT IN ('geometry', 'geography') ORDER BY ordinal_position",
        (schema, table),
        fetch_mode="all",
    )
    names = [r["column_name"] for r in rows if isinstance(r, dict)]
    if limit:
        names = names[:limit]
    return ", ".join(f'{alias}.{ident(n)}' + (f" AS {ident(prefix + n)}" if prefix else "") for n in names)


def _distance_model(crs: CrsInfo, geom: str, point_xy: tuple[str, str], input_srid: int) -> tuple[str, str, str]:
    """(distancia en metros, filtro ST_DWithin con $3 como radio, orden) para ``geom`` y un punto dado en ``input_srid``."""
    pt = f"ST_SetSRID(ST_MakePoint({point_xy[0]}, {point_xy[1]}), {int(input_srid)})"
    if crs.metre:                                    # proyectado en metros (UTM...): sin conversion y con indice
        pt_t = pt if int(input_srid) == crs.srid else f"ST_Transform({pt}, {crs.srid})"
        return (f"ST_Distance({geom}, {pt_t})", f"ST_DWithin({geom}, {pt_t}, $3)", f"{geom} <-> {pt_t}")
    # geografico o proyectado en otras unidades: se mide sobre el esferoide (geography)
    g = f"{geom}::geography" if crs.srid == 4326 else f"ST_Transform({geom}, 4326)::geography"
    p = f"ST_Transform({pt}, 4326)::geography" if int(input_srid) != 4326 else f"{pt}::geography"
    dist = f"ST_Distance({g}, {p})"
    return (dist, f"ST_DWithin({g}, {p}, $3)", dist)


@mcp.tool()
async def spatial_buffer_search(
    table_name: str,
    lon: float,
    lat: float,
    radius_meters: float,
    geom_column: str = "geom",
    schema: str = "public",
    limit: int = 100,
    input_srid: int = 4326,
    include_geometry: bool = False,
) -> str:
    """Registros a menos de `radius_meters` de un punto, con su distancia en metros. Sirve para CUALQUIER CRS de la capa
    (4326, UTM 32618/32718, 3857...). El punto va en `input_srid` (por defecto lon/lat WGS84; para coordenadas UTM
    pasa x=este, y=norte e input_srid=32718). Devuelve las columnas no geometricas; `include_geometry` anade WKT."""
    await _require_columns(schema, table_name, geom_column)
    crs = await column_crs(schema, table_name, geom_column)
    g = f"a.{ident(geom_column)}"
    dist, within, _ = _distance_model(crs, g, ("$1::float8", "$2::float8"), input_srid)
    cols = await _plain_columns(schema, table_name)
    geom_sel = f", ST_AsText({g}, 3) AS geom_wkt" if include_geometry else ""
    query = f"""
        SELECT {cols + ", " if cols else ""}round(({dist})::numeric, 2) AS distance_meters{geom_sel}
        FROM {_qualified(schema, table_name)} a
        WHERE {within}
        ORDER BY distance_meters ASC
        LIMIT $4;
    """
    res = await pg_execute(query, (lon, lat, radius_meters, _clamp_limit(limit, 100)), fetch_mode="all")
    return json.dumps({"crs_capa": crs.srid, "resultados": res}, default=str, ensure_ascii=False)


@mcp.tool()
async def find_nearest_neighbors(
    table_name: str,
    lon: float,
    lat: float,
    k: int = 5,
    geom_column: str = "geom",
    schema: str = "public",
    input_srid: int = 4326,
    include_geometry: bool = False,
) -> str:
    """Los K registros mas cercanos a un punto (operador GiST <-> cuando la capa esta en metros), con su distancia en
    metros. Sirve para CUALQUIER CRS de la capa; el punto va en `input_srid` (por defecto lon/lat WGS84)."""
    await _require_columns(schema, table_name, geom_column)
    crs = await column_crs(schema, table_name, geom_column)
    g = f"a.{ident(geom_column)}"
    dist, _, order = _distance_model(crs, g, ("$1::float8", "$2::float8"), input_srid)
    cols = await _plain_columns(schema, table_name)
    geom_sel = f", ST_AsText({g}, 3) AS geom_wkt" if include_geometry else ""
    query = f"""
        SELECT {cols + ", " if cols else ""}round(({dist})::numeric, 2) AS distance_meters{geom_sel}
        FROM {_qualified(schema, table_name)} a
        ORDER BY {order}
        LIMIT $3;
    """
    res = await pg_execute(query, (lon, lat, _clamp_limit(k, 5)), fetch_mode="all")
    return json.dumps({"crs_capa": crs.srid, "resultados": res}, default=str, ensure_ascii=False)


@mcp.tool()
async def spatial_join(
    target_table: str,
    join_table: str,
    relationship: str = "ST_Intersects",
    target_geom: str = "geom",
    join_geom: str = "geom",
    limit: int = 50,
    schema: str = "public",
    include_geometry: bool = False,
    join_schema: str = "",
) -> str:
    """Cruce espacial (ST_Intersects, ST_Contains, ST_Within, ST_Touches, ST_Crosses). Las tablas pueden estar en
    esquemas distintos (`schema` para la primera, `join_schema` para la segunda; vacio = el mismo). Si las dos capas
    tienen distinto CRS reproyecta la segunda al de la primera. Devuelve las columnas no geometricas de ambas (las de la segunda con el
    prefijo `join_`); `include_geometry` anade el WKT de la primera."""
    valid = ["ST_Intersects", "ST_Contains", "ST_Within", "ST_Touches", "ST_Crosses"]
    if relationship not in valid:
        return f"Relación no válida. Opciones: {', '.join(valid)}"
    jschema = join_schema or schema
    await _require_columns(schema, target_table, target_geom)
    await _require_columns(jschema, join_table, join_geom)
    ca = await column_crs(schema, target_table, target_geom)
    cb = await column_crs(jschema, join_table, join_geom)
    b_geom = f"b.{ident(join_geom)}" if ca.srid == cb.srid else f"ST_Transform(b.{ident(join_geom)}, {ca.srid})"
    cols_a = await _plain_columns(schema, target_table, "a")
    cols_b = await _plain_columns(jschema, join_table, "b", prefix="join_", limit=8)
    geom_sel = f"a.{ident(target_geom)}"
    extra = f", ST_AsText({geom_sel}, 3) AS geom_wkt" if include_geometry else ""
    select = ", ".join(c for c in (cols_a, cols_b) if c) or "1 AS coincidencia"
    query = f"""
        SELECT {select}{extra}
        FROM {_qualified(schema, target_table)} a
        JOIN {_qualified(jschema, join_table)} b ON {relationship}(a.{ident(target_geom)}, {b_geom})
        LIMIT $1;
    """
    res = await pg_execute(query, (_clamp_limit(limit),), fetch_mode="all")
    return json.dumps(res, default=str, ensure_ascii=False)


async def _metric_srid(crs: CrsInfo, schema: str, table: str, geom_column: str) -> int:
    """CRS en metros para medir: el de la capa si ya lo esta; si no, la zona UTM del centro de la capa."""
    if crs.metre:
        return crs.srid
    row = await pg_execute(
        f"SELECT ST_X(c) AS lon, ST_Y(c) AS lat FROM (SELECT ST_Transform(ST_Centroid(ST_SetSRID(ST_Extent({ident(geom_column)})::geometry, "
        f"{crs.srid})), 4326) AS c FROM {_qualified(schema, table)}) q",
        (),
        fetch_mode="all",
    )
    lon, lat = float(row[0]["lon"]), float(row[0]["lat"])
    zone = max(1, min(60, int((lon + 180.0) // 6) + 1))
    return (32600 if lat >= 0 else 32700) + zone


@mcp.tool()
async def cluster_points_dbscan(
    table_name: str,
    eps_meters: float,
    min_points: int = 3,
    geom_column: str = "geom",
    schema: str = "public",
) -> str:
    """Agrupa geometrias con DBSCAN (ST_ClusterDBSCAN). `eps_meters` va en METROS reales: si la capa ya esta en un CRS
    en metros (UTM) se usa tal cual; si esta en grados se mide en la zona UTM de la capa (no en 3857, que distorsiona)."""
    await _require_columns(schema, table_name, geom_column)
    crs = await column_crs(schema, table_name, geom_column)
    metric = await _metric_srid(crs, schema, table_name, geom_column)
    g = ident(geom_column)
    geom_m = g if metric == crs.srid else f"ST_Transform({g}, {metric})"
    query = f"""
        WITH clustered AS (
            SELECT ST_ClusterDBSCAN({geom_m}, eps := $1, minpoints := $2) OVER () as cluster_id
            FROM {_qualified(schema, table_name)}
        )
        SELECT cluster_id, COUNT(*) as point_count FROM clustered GROUP BY cluster_id ORDER BY point_count DESC;
    """
    res = await pg_execute(query, (eps_meters, min_points), fetch_mode="all")
    return json.dumps({"crs_medicion": metric, "clusters": res}, default=str, ensure_ascii=False)


# ==============================================================================
# 5. CALIDAD Y MANTENIMIENTO GEOMÉTRICO
# ==============================================================================


@mcp.tool()
async def validate_and_fix_geometries(
    table_name: str, geom_column: str = "geom", schema: str = "public", confirm_destructive: bool = False
) -> str:
    """Cuenta las geometrias invalidas. REPARARLAS (UPDATE ... ST_MakeValid sobre el dato original) exige
    confirm_destructive=true, solo tras la confirmacion explicita del usuario: reparar puede cambiar forma y area."""
    await _require_columns(schema, table_name, geom_column)
    t, g = _qualified(schema, table_name), ident(geom_column)
    check_q = f"SELECT COUNT(*) FROM {t} WHERE NOT ST_IsValid({g});"
    invalid_count = await pg_execute(check_q, fetch_mode="val")   # PgError si la consulta falla

    if invalid_count == 0:
        return f"Todas las geometrías en '{table_name}' son válidas."

    if not confirm_destructive:
        return (f"Hay {invalid_count} geometrias invalidas en '{table_name}'. NO se modifico nada: reparar actualiza el dato "
                "original (puede cambiar ligeramente forma y area). Pide confirmacion al usuario y repite con "
                "confirm_destructive=true, o usa ST_MakeValid DENTRO de tus consultas sin tocar la tabla.")
    fix_q = f"UPDATE {t} SET {g} = ST_MakeValid({g}) WHERE NOT ST_IsValid({g});"
    await pg_execute(fix_q, fetch_mode="status")
    return f"Se repararon exitosamente {invalid_count} geometrías en '{table_name}'."


@mcp.tool()
async def reproject_geometry_column(
    table_name: str, target_srid: int, geom_column: str = "geom", schema: str = "public", confirm_destructive: bool = False
) -> str:
    """Reproyecta la columna de geometria IN SITU (ALTER TABLE, irreversible): exige confirm_destructive=true tras la
    confirmacion explicita del usuario. Para no tocar el original, usa ST_Transform en una consulta o tabla nueva."""
    try:
        srid = int(target_srid)
    except (TypeError, ValueError) as exc:
        raise IdentifierError(f"SRID no valido: {target_srid!r}") from exc
    if not 1 <= srid <= 998999:
        raise IdentifierError(f"SRID fuera de rango: {srid}")
    if not confirm_destructive:
        return ("Error: reproject_geometry_column reescribe la columna original y no se puede deshacer. Pide confirmacion "
                "explicita al usuario y repite con confirm_destructive=true (alternativa sin riesgo: ST_Transform en una "
                "consulta o CREATE TABLE ... AS).")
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
