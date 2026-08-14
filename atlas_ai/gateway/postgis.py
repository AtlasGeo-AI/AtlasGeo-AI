# ==============================================================================
# SCRIPT_ID: gateway_postgis
# DESCRIPTION: Acceso multi-base a servidores PostGIS para el gateway. Registra
#   conexiones en atlas_config.json (postgis_conns) con sus credenciales y ofrece
#   pool asyncpg por conexiÃ³n. Mismo principio que spatial_db_* para SpatiaLite:
#   el usuario registra UNA o VARIAS conexiones por proyecto (CLI o Web UI) y el
#   LLM consulta cualquiera por su NOMBRE registrado. El orden de coordenadas
#   asumido en geometrÃ­as es [Longitud, Latitud].
# INPUTS: {"name": "nombre de la conexiÃ³n registrada", "sql": "consulta"}
# OUTPUTS: {"dict list|str": "filas textuales o mensaje de error"}
# DEPENDENCIES: [asyncpg, cli.config_store]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

import json
from typing import Any, Literal

import asyncpg

# Cache de pools por nombre de conexiÃ³n (se reutilizan entre consultas).
_POOLS: dict[str, asyncpg.Pool] = {}


def _config() -> dict[str, Any]:
    try:
        from atlas_ai.tools.config_store import AtlasConfig

        return AtlasConfig().load()
    except Exception:  # noqa: BLE001
        return {}


def registered_conns() -> dict[str, dict[str, Any]]:
    return _config().get("postgis_conns", {})


def _dsn(name: str, entry: dict[str, Any]) -> str:
    return (
        f"postgresql://{entry['user']}:{entry['password']}"
        f"@{entry['host']}:{entry['port']}/{entry['dbname']}"
    )


async def _pool(name: str) -> asyncpg.Pool:
    """Pool asyncpg cacheado por conexiÃ³n registrada."""
    conns = registered_conns()
    if name not in conns:
        raise KeyError(
            f"conexiÃ³n PostGIS '{name}' no registrada. ConfigÃºrala con: "
            f"atlas-ai add-postgis {name} --host ... --user ... --password ... --db ... "
            f"o en la Web UI (atlas-ai ui). Registradas: "
            f"{', '.join(sorted(conns)) or '(ninguna)'}"
        )
    if name not in _POOLS:
        _POOLS[name] = await asyncpg.create_pool(
            dsn=_dsn(name, conns[name]),
            min_size=1,
            max_size=10,
        )
    return _POOLS[name]


async def _close_pool(name: str) -> None:
    pool = _POOLS.pop(name, None)
    if pool is not None:
        await pool.close()


async def execute(
    name: str,
    query: str,
    params: tuple = (),
    fetch_mode: Literal["all", "val", "status"] = "all",
) -> Any:
    """Ejecuta una consulta sobre la conexiÃ³n registrada (pool asyncpg)."""
    pool = await _pool(name)
    async with pool.acquire() as conn:
        try:
            if fetch_mode == "all":
                records = await conn.fetch(query, *params)
                return [dict(r) for r in records]
            if fetch_mode == "val":
                return await conn.fetchval(query, *params)
            return await conn.execute(query, *params)
        except (asyncpg.PostgresError, asyncpg.InterfaceError) as exc:
            raise RuntimeError(f"PostGIS '{name}': {exc}") from exc


async def query(name: str, sql: str, params: tuple = (), limit: int = 20) -> Any:
    """Consulta de lectura (SELECT/WITH) sobre una conexiÃ³n registrada."""
    _sel = sql.strip().upper().startswith(("SELECT", "WITH"))
    if not _sel:
        raise ValueError("Esta herramienta solo admite consultas de lectura (SELECT/WITH).")
    safe = f"SELECT * FROM ({sql}) AS _atlas_sub LIMIT {int(limit)}"
    rows = await execute(name, safe, params, fetch_mode="all")
    return {"columns": list(rows[0].keys()) if rows else [], "rows": rows, "truncated": len(rows) >= int(limit)}


async def list_tables(name: str, schema: str = "public") -> list[str]:
    rows = await execute(
        name,
        """
        SELECT table_name FROM information_schema.tables
        WHERE table_schema = $1 AND table_type = 'BASE TABLE'
          AND table_name != 'spatial_ref_sys'
        ORDER BY table_name;
        """,
        (schema,),
        fetch_mode="all",
    )
    return [r["table_name"] for r in rows]


async def list_layers(name: str, schema: str = "public") -> list[dict[str, Any]]:
    """Capas vectoriales PostGIS con su columna geom y SRID."""
    rows = await execute(
        name,
        """
        SELECT f_table_name AS table, f_geometry_column AS geometry_column,
               type, srid, coord_dimension
        FROM geometry_columns WHERE f_table_schema = $1 ORDER BY f_table_name;
        """,
        (schema,),
        fetch_mode="all",
    )
    return rows


async def table_schema(name: str, table: str, schema: str = "public") -> list[dict[str, Any]]:
    rows = await execute(
        name,
        """
        SELECT column_name, data_type, is_nullable, column_default
        FROM information_schema.columns
        WHERE table_schema = $1 AND table_name = $2
        ORDER BY ordinal_position;
        """,
        (schema, table),
        fetch_mode="all",
    )
    return rows


def conns_to_json(conns: dict[str, dict[str, Any]], *, reveal: bool = False) -> str:
    """Lista de conexiones SIN exponer contraseÃ±as (por defecto)."""
    safe: dict[str, dict[str, Any]] = {}
    for name, c in conns.items():
        entry = {"host": c["host"], "port": c["port"], "user": c["user"], "dbname": c["dbname"]}
        if reveal:
            entry["password"] = c.get("password", "")
        safe[name] = entry
    return json.dumps(safe, indent=2, ensure_ascii=False)
