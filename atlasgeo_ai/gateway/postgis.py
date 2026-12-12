# ==============================================================================
# SCRIPT_ID: gateway_postgis
# DESCRIPTION: Acceso multi-base a servidores PostGIS para el gateway. Registra
#   conexiones en atlasgeo_config.json (postgis_conns) con sus credenciales y ofrece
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

import asyncio
import contextlib
import json
from typing import Any, Literal

import asyncpg

from atlasgeo_ai.executor.sql_guard import validate_read

# Esquemas del sistema (Postgres, PostGIS, Supabase): nunca se escribe en ellos ni se ofrecen como datos del usuario.
RESERVED_SCHEMAS = frozenset({
    "auth", "storage", "extensions", "information_schema", "realtime", "vault", "graphql", "graphql_public",
    "net", "cron", "pgsodium", "pgsodium_masks", "supabase_functions", "supabase_migrations", "pgbouncer",
    "topology", "tiger", "tiger_data",
})
SYSTEM_SCHEMA_PREFIXES = ("pg_", "supabase_", "_")
# Catalogos de PostGIS que viven en el esquema del usuario: no son datos.
POSTGIS_CATALOG_TABLES = frozenset({"spatial_ref_sys", "geometry_columns", "geography_columns", "raster_columns",
                                    "raster_overviews"})


def is_system_schema(schema: str) -> bool:
    return schema in RESERVED_SCHEMAS or schema.startswith(SYSTEM_SCHEMA_PREFIXES)


# Techo duro de filas por consulta (igual que gateway/spatial.py y el schema JSON de las tools).
MAX_ROW_LIMIT = 500
MAX_RESULT_BYTES = 64 * 1024 * 1024   # tope acumulado por resultado (una fila con 1 GB de texto no debe agotar la RAM)

# Tiempos maximos (defensa en profundidad): ningun SELECT del LLM puede colgar el servidor.
COMMAND_TIMEOUT_S = 60.0
STATEMENT_TIMEOUT_MS = 30_000

# Lock por nombre: dos llamadas simultaneas a una conexion nueva no crean dos pools (y pierden uno).
_LOCKS: dict[str, asyncio.Lock] = {}
# Bucle de eventos de cada pool: un pool solo sirve en el bucle que lo creo. La WebUI y la CLI consultan tambien desde
# hilos con su propio asyncio.run; ahi el pool (y el lock) del bucle anterior se descartan y se crean de nuevo.
_POOL_LOOPS: dict[str, asyncio.AbstractEventLoop] = {}
# Credenciales con las que se creo cada pool: si el usuario las cambia, el pool viejo se cierra.
_POOL_KEYS: dict[str, tuple] = {}

# Cache de pools por nombre de conexiÃ³n (se reutilizan entre consultas).
_POOLS: dict[str, asyncpg.Pool] = {}


def _config() -> dict[str, Any]:
    try:
        from atlasgeo_ai.tools.config_store import AtlasConfig

        return AtlasConfig().load()
    except Exception:  # noqa: BLE001
        return {}


def registered_conns() -> dict[str, dict[str, Any]]:
    return _config().get("postgis_conns", {})


SUPABASE_HOST_SUFFIXES = ("supabase.co", "supabase.com")


def is_supabase_host(host: Any) -> bool:
    """El host es de Supabase (directo `db.<ref>.supabase.co` o pooler `*.pooler.supabase.com`)."""
    return str(host or "").strip().lower().endswith(SUPABASE_HOST_SUFFIXES)


def connect_kwargs(entry: dict[str, Any]) -> dict[str, Any]:
    """Parametros asyncpg de una conexion registrada (unica fuente para el gateway, la migracion y Colab).

    Van por separado (un DSN armado con f-string se rompe con contrasenas que llevan `@ : / # %`); la contrasena sale
    de `password_env` si la entrada lo trae, y Supabase exige SSL aunque la entrada no diga `sslmode`."""
    from atlasgeo_ai.tools.config_store import resolve_postgis_password

    kw: dict[str, Any] = {
        "host": entry["host"],
        "port": int(entry["port"]),
        "user": entry["user"],
        "password": resolve_postgis_password(entry),
        "database": entry["dbname"],
    }
    mode = str(entry.get("sslmode") or "").strip()
    if mode:
        kw["ssl"] = mode
    elif is_supabase_host(entry["host"]):
        kw["ssl"] = "require"
    return kw


def _creds_key(entry: dict[str, Any]) -> tuple:
    return tuple(sorted((k, str(v)) for k, v in connect_kwargs(entry).items()))


def connect_failure_reason(exc: BaseException) -> str:
    """Causa legible de un fallo de conexion (sin contrasenas). asyncpg suele decir solo "connection was closed in
    the middle of operation" cuando el servidor corta el inicio de sesion (usuario/contrasena incorrectos)."""
    if isinstance(exc, asyncpg.InvalidPasswordError | asyncpg.InvalidAuthorizationSpecificationError):
        return "usuario o contrasena incorrectos"
    if isinstance(exc, asyncpg.ConnectionDoesNotExistError):
        return ("el servidor cerro la conexion al iniciar sesion; lo habitual es usuario/contrasena incorrectos "
                "(el log de PostgreSQL lo confirma) o una regla de pg_hba.conf")
    if isinstance(exc, asyncpg.InvalidCatalogNameError):
        return "la base de datos no existe"
    if isinstance(exc, OSError):
        return f"no se alcanza el servidor ({type(exc).__name__}): revisa host, puerto y que PostgreSQL este encendido"
    return f"{type(exc).__name__}: {exc}"


def explain_connect_error(name: str, entry: dict[str, Any], exc: BaseException) -> str:
    """Mensaje accionable para un fallo al abrir el pool."""
    where = f"{entry.get('host')}:{entry.get('port')}/{entry.get('dbname')} (usuario {entry.get('user')})"
    why = connect_failure_reason(exc)
    return (f"no se pudo conectar a la conexion PostGIS '{name}' en {where}: {why}. "
            "Corrige los datos en la WebUI (pestaña PostGIS) o con `atlasgeo add-postgis`.")


async def _pool(name: str) -> asyncpg.Pool:
    """Pool asyncpg cacheado por conexion registrada (se recrea si cambian sus credenciales)."""
    conns = registered_conns()
    if name not in conns:
        raise KeyError(
            f"conexi\u00f3n PostGIS '{name}' no registrada. Config\u00farala con: "
            f"atlasgeo add-postgis {name} --host ... --user ... --password ... --db ... "
            f"o en la Web UI (atlasgeo ui). Registradas: "
            f"{', '.join(sorted(conns)) or '(ninguna)'}"
        )
    key = _creds_key(conns[name])
    _forget_other_loop(name)
    lock = _LOCKS.setdefault(name, asyncio.Lock())
    async with lock:
        if name in _POOLS and _POOL_KEYS.get(name) != key:
            await _close_pool(name)          # credenciales nuevas: el pool viejo apunta a otro sitio
        if name not in _POOLS:
            try:
                _POOLS[name] = await asyncpg.create_pool(
                    **connect_kwargs(conns[name]),
                    min_size=1,
                    max_size=10,
                    command_timeout=COMMAND_TIMEOUT_S,
                    server_settings={
                        "statement_timeout": str(STATEMENT_TIMEOUT_MS),
                        "idle_in_transaction_session_timeout": str(STATEMENT_TIMEOUT_MS),
                        # el gateway solo LEE: cualquier escritura que se cuele falla en el servidor
                        "default_transaction_read_only": "on",
                        "application_name": "atlasgeo-gateway",
                    },
                )
            except (asyncpg.PostgresError, OSError) as exc:
                raise ConnectionError(explain_connect_error(name, conns[name], exc)) from None
            _POOL_KEYS[name] = key
            _POOL_LOOPS[name] = asyncio.get_running_loop()
        return _POOLS[name]


def _forget_other_loop(name: str) -> None:
    """Descarta el pool y el lock de `name` si son de otro bucle de eventos (ya cerrado o ajeno): usarlos aqui falla."""
    loop = asyncio.get_running_loop()
    owner = _POOL_LOOPS.get(name)
    if owner is None or owner is loop:
        return
    pool = _POOLS.pop(name, None)
    _POOL_KEYS.pop(name, None)
    _POOL_LOOPS.pop(name, None)
    _LOCKS.pop(name, None)
    if pool is not None and owner.is_closed():
        with contextlib.suppress(Exception):   # su bucle ya no existe: se sueltan las conexiones sin esperar
            pool.terminate()


async def _close_pool(name: str) -> None:
    pool = _POOLS.pop(name, None)
    _POOL_KEYS.pop(name, None)
    _POOL_LOOPS.pop(name, None)
    if pool is not None:
        await pool.close()


async def close_all_pools() -> None:
    """Cierra todos los pools abiertos. Engancharlo en `Gateway.shutdown()`."""
    for name in list(_POOLS):
        try:
            await _close_pool(name)
        except Exception:  # noqa: BLE001 - cerrar es best-effort
            _POOLS.pop(name, None)
            _POOL_KEYS.pop(name, None)
            _POOL_LOOPS.pop(name, None)


async def execute(
    name: str,
    query: str,
    params: tuple = (),
    fetch_mode: Literal["all", "val", "status"] = "all",
) -> Any:
    """Ejecuta una consulta sobre la conexiÃ³n registrada (pool asyncpg).

    SIEMPRE dentro de una transaccion ``readonly=True``: el gateway no escribe en PostGIS."""
    pool = await _pool(name)
    async with pool.acquire() as conn:
        try:
            async with conn.transaction(readonly=True):
                if fetch_mode == "all":
                    # Cursor del servidor con presupuesto de bytes: fetch() cargaria todo en RAM antes de poder cortar.
                    rows: list[dict[str, Any]] = []
                    total = 0
                    async for rec in conn.cursor(query, *params, prefetch=4):
                        rows.append(dict(rec))
                        total += sum(len(v) if isinstance(v, (str, bytes, bytearray)) else 8 for v in rec.values())
                        if total > MAX_RESULT_BYTES:
                            break
                    return rows
                if fetch_mode == "val":
                    return await conn.fetchval(query, *params)
                return await conn.execute(query, *params)
        except (asyncpg.PostgresError, asyncpg.InterfaceError) as exc:
            raise RuntimeError(f"PostGIS '{name}': {exc}") from exc


async def query(name: str, sql: str, params: tuple = (), limit: int = 20) -> Any:
    """Consulta de lectura (SELECT/WITH) sobre una conexiÃ³n registrada."""
    sql = validate_read(sql, "postgres")   # una sentencia, solo SELECT/WITH, sin funciones peligrosas
    try:
        limit = int(limit)
    except (TypeError, ValueError):
        limit = 20
    limit = max(1, min(limit, MAX_ROW_LIMIT))
    # limit+1 filas: la extra solo indica que hay mas (truncated exacto) y se descarta.
    safe = f"SELECT * FROM ({sql}) AS _atlasgeo_sub LIMIT {limit + 1}"
    rows = await execute(name, safe, params, fetch_mode="all")
    more = len(rows) > limit
    rows = rows[:limit]
    return {"columns": list(rows[0].keys()) if rows else [], "rows": rows, "truncated": more}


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


async def list_user_tables(name: str, schema: str = "") -> list[dict[str, Any]]:
    """Tablas y vistas del usuario (sin los esquemas del sistema), de un esquema o de todos, con su tipo de
    geometria (None si no tiene): [{schema, table, geometry}]."""
    rows = await execute(
        name,
        """
        SELECT t.table_schema AS schema, t.table_name AS "table", g.type AS geometry
        FROM information_schema.tables t
        LEFT JOIN geometry_columns g ON g.f_table_schema = t.table_schema AND g.f_table_name = t.table_name
        WHERE ($1 = '' OR t.table_schema = $1) AND NOT (t.table_name = ANY($2::text[]))
        ORDER BY t.table_schema != 'public', t.table_schema, t.table_name;
        """,
        (schema, sorted(POSTGIS_CATALOG_TABLES)),
        fetch_mode="all",
    )
    seen: dict[tuple[str, str], dict[str, Any]] = {}
    for r in rows:
        if not is_system_schema(r["schema"]):
            seen.setdefault((r["schema"], r["table"]), {"schema": r["schema"], "table": r["table"],
                                                         "geometry": r["geometry"]})
    return list(seen.values())


async def list_layers(name: str, schema: str = "public") -> list[dict[str, Any]]:
    """Capas vectoriales PostGIS con su columna geom y SRID."""
    rows = await execute(
        name,
        """
        SELECT f_table_name AS "table", f_geometry_column AS geometry_column,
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
