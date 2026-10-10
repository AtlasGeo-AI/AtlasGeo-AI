import json
import re
from typing import Any, Dict, List, Literal, Optional

import asyncpg
from mcp.server.fastmcp import FastMCP

from src.setting.config import DB_HOST, DB_NAME, DB_PASSWORD, DB_PORT, DB_USER
from src.setting.logger import get_logger

# Logging centralizado en ~/.atlasai/logs/postgis.log
log = get_logger("postgis-mcp")

# Inicializar servidor MCP
mcp = FastMCP("PostGIS-Async-Server")

pool: Optional[asyncpg.Pool] = None


async def get_pool() -> asyncpg.Pool:
    """Administra un pool de conexiones as�ncronas optimizado."""
    global pool
    if pool is None:
        log.info(
            f"[postgis] creando pool -> {DB_USER}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
        )
        pool = await asyncpg.create_pool(
            user=DB_USER,
            password=DB_PASSWORD,
            host=DB_HOST,
            port=DB_PORT,
            database=DB_NAME,
            min_size=1,
            max_size=10,
        )
    return pool


async def pg_execute(
    query: str, params: tuple = (), fetch_mode: Literal["all", "val", "status"] = "all"
) -> Any:
    """
    Función centralizada para ejecutar cualquier consulta en PostGIS.
    - fetch_mode='all': Devuelve lista de diccionarios (SELECT).
    - fetch_mode='val': Devuelve un único valor (COUNT, ST_Extent, etc.).
    - fetch_mode='status': Para comandos de escritura (INSERT, UPDATE, DELETE, CREATE).
    """
    db = await get_pool()
    async with db.acquire() as conn:
        try:
            if fetch_mode == "all":
                records = await conn.fetch(query, *params)
                return [dict(r) for r in records]
            elif fetch_mode == "val":
                return await conn.fetchval(query, *params)
            elif fetch_mode == "status":
                return await conn.execute(query, *params)
        except Exception as e:
            log.error(f"[postgis] error en consulta SQL: {e} | Query: {query}")
            return f"Error SQL: {str(e)}"


# ==============================================================================
# 1. HERRAMIENTAS LIBRES PARA QUE EL AGENTE ESCRIBA Y EJECUTE CONSULTAS
# ==============================================================================


@mcp.tool()
async def execute_read_query(query: str, limit: int = 50) -> str:
    """
    Permite al agente ejecutar cualquier consulta SQL de LECTURA (SELECT, WITH/CTE).

    CONSEJO ESPACIAL: Transforma geometrías a GeoJSON o WKT en el SELECT:
    Ejemplo: SELECT id, ST_AsGeoJSON(geom) as geom FROM mi_tabla;
    """
    _query = query.strip().upper()
    if not (_query.startswith("SELECT") or _query.startswith("WITH")):
        return "Error: Esta función solo acepta consultas de lectura (SELECT / WITH)."

    safe_query = f"SELECT * FROM ({query}) AS subquery LIMIT $1"
    res = await pg_execute(safe_query, (limit,), fetch_mode="all")

    if isinstance(res, str) and res.startswith("Error"):
        return res
    return json.dumps(res, default=str, ensure_ascii=False)


# Operaciones que destruyen bases/esquemas enteros o cambian la configuracion del servidor:
# requieren confirmacion explicita (AGENTS.md: nada de DROP DATABASE sin confirmacion del usuario).
_DESTRUCTIVE = re.compile(
    r"\b(DROP\s+(DATABASE|SCHEMA|OWNED|ROLE|USER|EXTENSION)|ALTER\s+SYSTEM|TRUNCATE\s+.*?\bCASCADE\b)",
    re.IGNORECASE | re.DOTALL,
)


def destructive_operation(query: str) -> Optional[str]:
    """Devuelve la operacion destructiva detectada en `query` (sin comentarios), o None."""
    clean = re.sub(r"--[^\n]*|/\*.*?\*/", " ", query, flags=re.DOTALL)
    m = _DESTRUCTIVE.search(clean)
    return " ".join(m.group(0).split()).upper() if m else None


@mcp.tool()
async def execute_write_query(query: str, confirm_destructive: bool = False) -> str:
    """
    Permite al agente ejecutar cualquier consulta de ESCRITURA o DDL
    (INSERT, UPDATE, DELETE, CREATE TABLE, ALTER TABLE, DROP TABLE).

    DROP DATABASE/SCHEMA/ROLE/EXTENSION, ALTER SYSTEM y TRUNCATE ... CASCADE solo se ejecutan con
    `confirm_destructive=true`, y unicamente despues de que el USUARIO lo haya confirmado en el chat.
    """
    _query = query.strip().upper()
    if _query.startswith("SELECT") or _query.startswith("WITH"):
        return "Error: Usa 'execute_read_query' para operaciones de lectura."
    op = destructive_operation(query)
    if op and not confirm_destructive:
        return (f"Error: operacion destructiva ({op}). Pidele confirmacion explicita al usuario y repite la "
                "llamada con confirm_destructive=true.")

    res = await pg_execute(query, fetch_mode="status")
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
    res = await pg_execute(query, (schema,), fetch_mode="all")
    return [r["table_name"] for r in res] if isinstance(res, list) else []


@mcp.tool()
async def list_spatial_layers(schema: str = "public") -> List[Dict[str, Any]]:
    """Retorna las capas espaciales registradas en PostGIS con su SRID y tipo geométrico."""
    query = """
        SELECT f_table_name AS table, f_geometry_column AS geometry_column, type, srid, coord_dimension
        FROM geometry_columns
        WHERE f_table_schema = $1;
    """
    res = await pg_execute(query, (schema,), fetch_mode="all")
    return res if isinstance(res, list) else []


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
    res = await pg_execute(query, (schema, table_name), fetch_mode="all")
    return res if isinstance(res, list) else []


@mcp.tool()
async def get_layer_extent(
    table_name: str, geom_column: str = "geom", schema: str = "public"
) -> str:
    """Calcula la caja delimitadora (Bounding Box / BBOX) en formato WKT."""
    query = (
        f'SELECT ST_AsText(ST_Extent("{geom_column}")) FROM "{schema}"."{table_name}";'
    )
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
    query = f'CREATE INDEX IF NOT EXISTS "idx_{table_name}_{column_name}" ON "{schema}"."{table_name}" ("{column_name}");'
    res = await pg_execute(query, fetch_mode="status")
    return f"Índice B-Tree creado en {table_name}({column_name}): {res}"


@mcp.tool()
async def create_spatial_index(
    table_name: str, geom_column: str = "geom", schema: str = "public"
) -> str:
    """Crea un índice espacial GiST en PostGIS. Esencial para acelerar consultas de proximidad/cruce."""
    query = f'CREATE INDEX IF NOT EXISTS "sidx_{table_name}_{geom_column}" ON "{schema}"."{table_name}" USING GIST ("{geom_column}");'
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
    query = f"""
        SELECT jsonb_build_object(
            'type',     'FeatureCollection',
            'features', coalesce(jsonb_agg(features.feature), '[]'::jsonb)
        )::text
        FROM (
            SELECT jsonb_build_object(
                'type',       'Feature',
                'geometry',   ST_AsGeoJSON("{geom_column}")::jsonb,
                'properties', to_jsonb(inputs) - '{geom_column}'
            ) AS feature
            FROM (SELECT * FROM "{schema}"."{table_name}" LIMIT $1) inputs
        ) features;
    """
    res = await pg_execute(query, (limit,), fetch_mode="val")
    return str(res)


@mcp.tool()
async def spatial_buffer_search(
    table_name: str,
    lon: float,
    lat: float,
    radius_meters: float,
    geom_column: str = "geom",
    schema: str = "public",
) -> str:
    """Busca registros dentro de un radio en metros desde una coordenada WGS84."""
    query = f"""
        SELECT *, ST_Distance("{geom_column}"::geography, ST_SetSRID(ST_MakePoint($1, $2), 4326)::geography) as distance_meters
        FROM "{schema}"."{table_name}"
        WHERE ST_DWithin("{geom_column}"::geography, ST_SetSRID(ST_MakePoint($1, $2), 4326)::geography, $3)
        ORDER BY distance_meters ASC;
    """
    res = await pg_execute(query, (lon, lat, radius_meters), fetch_mode="all")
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
    query = f"""
        SELECT *, ST_Distance("{geom_column}"::geography, ST_SetSRID(ST_MakePoint($1, $2), 4326)::geography) as distance_meters
        FROM "{schema}"."{table_name}"
        ORDER BY "{geom_column}" <-> ST_SetSRID(ST_MakePoint($1, $2), 4326)
        LIMIT $3;
    """
    res = await pg_execute(query, (lon, lat, k), fetch_mode="all")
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

    query = f"""
        SELECT a.*, b.id as joined_feature_id
        FROM "{schema}"."{target_table}" a
        JOIN "{schema}"."{join_table}" b ON {relationship}(a."{target_geom}", b."{join_geom}")
        LIMIT $1;
    """
    res = await pg_execute(query, (limit,), fetch_mode="all")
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
    query = f"""
        WITH clustered AS (
            SELECT *, ST_ClusterDBSCAN(ST_Transform("{geom_column}", 3857), eps := $1, minpoints := $2) OVER () as cluster_id
            FROM "{schema}"."{table_name}"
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
    check_q = f'SELECT COUNT(*) FROM "{schema}"."{table_name}" WHERE NOT ST_IsValid("{geom_column}");'
    invalid_count = await pg_execute(check_q, fetch_mode="val")

    if invalid_count == 0:
        return f"Todas las geometrías en '{table_name}' son válidas."

    fix_q = f'UPDATE "{schema}"."{table_name}" SET "{geom_column}" = ST_MakeValid("{geom_column}") WHERE NOT ST_IsValid("{geom_column}");'
    await pg_execute(fix_q, fetch_mode="status")
    return f"Se repararon exitosamente {invalid_count} geometrías en '{table_name}'."


@mcp.tool()
async def reproject_geometry_column(
    table_name: str, target_srid: int, geom_column: str = "geom", schema: str = "public"
) -> str:
    """Reproyecta la columna de geometría a un nuevo sistema de coordenadas (EPSG)."""
    query = f"""
        ALTER TABLE "{schema}"."{table_name}"
        ALTER COLUMN "{geom_column}" TYPE geometry(Geometry, {target_srid}) 
        USING ST_Transform("{geom_column}", {target_srid});
    """
    res = await pg_execute(query, fetch_mode="status")
    return f"Columna '{geom_column}' reproyectada a EPSG:{target_srid}. Status: {res}"


if __name__ == "__main__":
    mcp.run()
