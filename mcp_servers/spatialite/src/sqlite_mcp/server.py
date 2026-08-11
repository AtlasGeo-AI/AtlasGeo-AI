import os
import aiosqlite
from typing import Any

from mcp.server.fastmcp import FastMCP
from src.setting.config import DB_PATH
from src.setting.logger import get_logger

# --- Inicialización del MCP Server ---
mcp = FastMCP("mcp spatialite geopackage")
log = get_logger("mcp_spatialite")


# --- Función asíncrona de conexión con soporte GIS ---
async def sqlite_connection(query: str, params: tuple = (), is_select: bool = False) -> Any:
    if not DB_PATH:
        return "Error: SQLITE_DB_PATH variable is not configured."
    if not os.path.exists(DB_PATH):
        return f"Error: Database file not found at '{DB_PATH}'."

    try:
        async with aiosqlite.connect(DB_PATH) as conn:
            # Habilitar y cargar la extensión SpatiaLite para funciones espaciales (ST_*)
            await conn.enable_load_extension(True)
            try:
                # 'mod_spatialite' en Linux/Mac, 'mod_spatialite.dll' en Windows
                await conn.load_extension("mod_spatialite")
            except Exception as ext_err:
                log.warning(f"SpatiaLite extension could not be loaded: {ext_err}. Spatial functions might not work.")

            async with conn.execute(query, params) as cursor:
                if is_select:
                    return await cursor.fetchall()
                
                await conn.commit()
                return "Query executed successfully."

    except aiosqlite.IntegrityError as e:
        return f"Integrity Error: {str(e)}"
    except (aiosqlite.OperationalError, aiosqlite.ProgrammingError) as e:
        log.error(f"SQL Error: {str(e)}")
        return f"SQL Error: {str(e)}"
    except Exception as e:
        log.error(f"Unexpected Error: {str(e)} - Query: {query} - Params: {params}")
        return f"Unexpected error: {str(e)}"


# --- HERRAMIENTAS (TOOLS) PARA EL MCP ---

@mcp.tool()
async def list_tables() -> list:
    """Returns a list of all non-system tables available in the database."""
    query = "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' AND name NOT LIKE 'gpkg_%' AND name NOT LIKE 'rtree_%';"
    rows = await sqlite_connection(query, is_select=True)
    
    if isinstance(rows, list):
        return [row[0] for row in rows]
    return []


@mcp.tool()
async def list_spatial_layers() -> list:
    """
    Returns a list of spatial vector layers available in the GeoPackage or SpatiaLite DB,
    including their geometry columns and SRID (spatial reference system ID).
    """
    # 1. Intentar consulta estándar OGC para GeoPackage (.gpkg)
    gpkg_query = "SELECT table_name, column_name, geometry_type_name, srs_id FROM gpkg_geometry_columns;"
    results = await sqlite_connection(gpkg_query, is_select=True)
    
    if isinstance(results, list) and len(results) > 0:
        return [{"table": r[0], "geometry_column": r[1], "type": r[2], "srid": r[3]} for r in results]
    
    # 2. Fallback para SpatiaLite puro (.sqlite / .db)
    spatialite_query = "SELECT f_table_name, f_geometry_column, geometry_type, srid FROM geometry_columns;"
    results = await sqlite_connection(spatialite_query, is_select=True)
    
    if isinstance(results, list) and not isinstance(results, str):
        return [{"table": r[0], "geometry_column": r[1], "type": r[2], "srid": r[3]} for r in results]
    
    return []


@mcp.tool()
async def get_table_schema(table_name: str) -> list:
    """Returns the names and data types of the columns of a specific table."""
    query = f"PRAGMA table_info({table_name});"
    rows = await sqlite_connection(query, is_select=True)
    
    if isinstance(rows, list):
        return [{"column_id": r[0], "name": r[1], "type": r[2], "notnull": r[3], "pk": r[5]} for r in rows]
    return []


@mcp.tool()
async def execute_read_query(query: str, params: tuple = (), limit: int = 20) -> Any:
    """
    Executes READ queries (SELECT, WITH/CTE, JOINS).
    NOTE FOR SPATIAL DATA: Always convert geometry columns to WKT or GeoJSON using 
    ST_AsGeoJSON(geom) or ST_AsText(geom) so the output is human-readable.
    Example: SELECT id, name, ST_AsGeoJSON(geom) FROM my_layer LIMIT 10;
    """
    _query = query.strip().upper()
    if not (_query.startswith("SELECT") or _query.startswith("WITH")):
        return "Error: This function only supports read queries."

    safe_query = f"{query} LIMIT ?"
    safe_params = params + (limit,)

    return await sqlite_connection(safe_query, safe_params, is_select=True)


@mcp.tool()
async def execute_write_query(query: str, params: tuple = ()) -> str:
    """
    Executes WRITE queries (INSERT, UPDATE, DELETE, CREATE TABLE).
    Uses prepared statements to ensure data integrity and security.
    """
    _query = query.strip().upper()
    if _query.startswith("SELECT") or _query.startswith("WITH"):
        return "Error: Use execute_read_query for read operations."

    res = await sqlite_connection(query, params)
    if "Error" in str(res):
        return res
    return "Write query executed successfully."


# --- HERRAMIENTAS DE INDEXACIÓN Y OPTIMIZACIÓN ---

@mcp.tool()
async def create_standard_index(table_name: str, column_name: str) -> str:
    """
    Creates a standard B-Tree index on alphanumeric columns (text, numbers, dates).
    Use this to speed up searches, WHERE filters, JOINs, or ORDER BY on large tables.
    """
    index_name = f"idx_{table_name}_{column_name}"
    query = f"CREATE INDEX IF NOT EXISTS {index_name} ON {table_name}({column_name});"

    res = await sqlite_connection(query)
    if "Error" in str(res):
        return res

    log.info(f"B-Tree Index created: {index_name} on {table_name}({column_name})")
    return f"Standard B-Tree index '{index_name}' created successfully on column '{column_name}'."


@mcp.tool()
async def create_spatial_index(table_name: str, geom_column: str = "geom", is_geopackage: bool = True) -> str:
    """
    Creates an R-Tree spatial index on a geometry column.
    CRITICAL for performance when executing spatial queries (ST_Intersects, ST_Contains, etc.) 
    on tables with thousands or millions of spatial records.
    """
    if is_geopackage:
        # Función OGC para GeoPackage (.gpkg)
        query = f"SELECT gpkgAddSpatialIndex('{table_name}', '{geom_column}');"
    else:
        # Función nativa para SpatiaLite (.sqlite / .db)
        query = f"SELECT CreateSpatialIndex('{table_name}', '{geom_column}');"

    res = await sqlite_connection(query, is_select=True)
    if "Error" in str(res):
        return f"Failed to create spatial index: {res}"

    log.info(f"Spatial R-Tree Index created on {table_name}({geom_column})")
    return f"Spatial R-Tree index successfully created for {table_name}.{geom_column}. Spatial queries are now optimized."


@mcp.tool()
async def get_layer_extent(table_name: str, geom_column: str = "geom") -> str:
    """
    Returns the bounding box (Extent/Envelope) of a spatial layer in WKT format.
    Useful to quickly inspect the geographic boundaries of a dataset.
    """
    query = f"SELECT ST_AsText(ST_Extent({geom_column})) FROM {table_name};"
    res = await sqlite_connection(query, is_select=True)

    if isinstance(res, list) and len(res) > 0 and res[0][0] is not None:
        return f"Extent for '{table_name}': {res[0][0]}"
    return f"Could not calculate extent for table '{table_name}'."


if __name__ == "__main__":
    mcp.run()