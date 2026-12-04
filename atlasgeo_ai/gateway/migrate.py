# ==============================================================================
# SCRIPT_ID: gateway_migrate
# DESCRIPTION: Migra una base espacial YA registrada en AtlasGeo (SpatiaLite/GeoPackage o PostGIS) a un
#   PostgreSQL/PostGIS de destino registrado (p. ej. un proyecto Supabase). Todo ocurre en Python y por
#   lotes (COPY binario): las filas NUNCA pasan por el contexto del LLM. Origen y destino se referencian
#   por NOMBRE; las contrasenas viven solo en la config local (WebUI) y no salen en ninguna respuesta.
#   Por defecto no destructivo: esquema nuevo `atlasgeo_<origen>`, dry_run, fail si la tabla existe.
# INPUTS: {"source": "str nombre de BD espacial o conexion PostGIS", "target": "str conexion PostGIS destino",
#          "tables": "list[str]|None", "where": "dict[tabla, condicion SQL]|None", "columns": "dict[tabla, list[str]]|None",
#          "schema": "str|None", "if_exists": "fail|append|replace", "dry_run": "bool"}
# OUTPUTS: {"report": "dict con plan o resultado por tabla"}
# DEPENDENCIES: [asyncpg, aiosqlite]
# EPSG_TARGET: dynamic (se conserva el SRID de origen)
# ==============================================================================

from __future__ import annotations

import asyncio
import importlib.util
import json
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, AsyncIterator, Callable

import asyncpg

from atlasgeo_ai.gateway import gdb, postgis, spatial
from atlasgeo_ai.gateway.postgis import connect_failure_reason, is_system_schema

BATCH_ROWS = 5000
MAX_TABLES = 200

_GEOM_TYPES = {
    "POINT", "LINESTRING", "POLYGON", "MULTIPOINT", "MULTILINESTRING", "MULTIPOLYGON", "GEOMETRYCOLLECTION",
    "GEOMETRY",
}
_SPATIALITE_INT_TYPES = {
    1: "POINT", 2: "LINESTRING", 3: "POLYGON", 4: "MULTIPOINT", 5: "MULTILINESTRING", 6: "MULTIPOLYGON",
    7: "GEOMETRYCOLLECTION",
}
_PG_SIMPLE = re.compile(
    r"^(smallint|integer|bigint|numeric(\(\d+(,\s*\d+)?\))?|real|double precision|text|boolean|date|uuid|json|jsonb|"
    r"bytea|character varying(\(\d+\))?|character(\(\d+\))?|timestamp( \(\d\))?( with(out)? time zone)?|"
    r"time( \(\d\))?( with(out)? time zone)?)$"
)


class MigrationError(RuntimeError):
    """Error de migracion con mensaje apto para el usuario (nunca incluye secretos)."""


# ------------------------------------------------------------------ utilidades

def slug(name: Any, fallback: str = "x") -> str:
    """Identificador PostgreSQL seguro: minusculas, [a-z0-9_], sin empezar por digito, <= 63."""
    s = re.sub(r"[^a-z0-9_]+", "_", str(name or "").strip().lower()).strip("_")
    if not s:
        s = fallback
    if s[0].isdigit():
        s = f"t_{s}"
    return s[:63]


def _qi(name: str) -> str:
    return '"' + str(name).replace('"', '""') + '"'


def _unique(names: list[str]) -> list[str]:
    seen: dict[str, int] = {}
    out = []
    for n in names:
        k = seen.get(n, 0)
        seen[n] = k + 1
        out.append(n if k == 0 else f"{n[:60]}_{k + 1}")
    return out


def to_ewkb(wkb: bytes, srid: int) -> bytes:
    """WKB -> EWKB con SRID (PostGIS lo recibe tal cual por COPY binario). Si ya trae SRID no se toca."""
    if not wkb or len(wkb) < 5:
        raise ValueError("WKB vacio o truncado")
    order = "little" if wkb[0] == 1 else "big"
    t = int.from_bytes(wkb[1:5], order)
    if t & 0x20000000 or srid <= 0:
        return bytes(wkb)
    t |= 0x20000000
    return wkb[:1] + t.to_bytes(4, order) + int(srid).to_bytes(4, order, signed=True) + bytes(wkb[5:])


def gpkg_to_ewkb(blob: bytes, srid_hint: int = 0) -> bytes | None:
    """Blob de GeoPackage (cabecera GP + envolvente + WKB) -> EWKB. Geometria vacia -> None."""
    if blob is None:
        return None
    b = bytes(blob)
    if len(b) < 8 or b[:2] != b"GP":
        raise ValueError("blob no es una geometria GeoPackage")
    flags = b[3]
    if flags & 0x10:                                   # bit 'empty'
        return None
    little = bool(flags & 0x01)
    env = {0: 0, 1: 32, 2: 48, 3: 48, 4: 64}.get((flags >> 1) & 0x07)
    if env is None:
        raise ValueError("indicador de envolvente GeoPackage invalido")
    srid = int.from_bytes(b[4:8], "little" if little else "big", signed=True)
    return to_ewkb(b[8 + env:], srid if srid > 0 else srid_hint)


def _parse_dt(v: Any, cls: type) -> Any:
    if isinstance(v, cls) and not (cls is date and isinstance(v, datetime)):
        return v
    s = str(v).strip().replace("Z", "+00:00")
    return datetime.fromisoformat(s) if cls is datetime else date.fromisoformat(s[:10])


def _match_tz(dt: datetime, aware: bool) -> datetime:
    """asyncpg exige datetime ingenuo para `timestamp` y con zona para `timestamptz`; mezclarlos lanza
    'can't subtract offset-naive and offset-aware datetimes'. Se normaliza a UTC."""
    if aware:
        return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt
    return dt if dt.tzinfo is None else dt.astimezone(timezone.utc).replace(tzinfo=None)


def _coercer(pgtype: str) -> Callable[[Any], Any]:
    t = pgtype.lower()
    if t == "bigint":
        return lambda v: int(v)
    if t == "double precision":
        return lambda v: float(v)
    if t == "boolean":
        def _b(v: Any) -> bool:
            if isinstance(v, str):
                return v.strip().lower() in ("1", "t", "true", "y", "yes", "si", "s")
            return bool(v)
        return _b
    if t == "bytea":
        return lambda v: bytes(v) if isinstance(v, (bytes, bytearray, memoryview)) else str(v).encode()
    if t.startswith("timestamp"):
        aware = "with time zone" in t or t == "timestamptz"
        return lambda v: _match_tz(_parse_dt(v, datetime), aware)
    if t == "date":
        return lambda v: _parse_dt(v, date)
    return lambda v: v.decode("utf-8", "replace") if isinstance(v, (bytes, bytearray)) else str(v)


def pg_type_from_sqlite(decl: str | None) -> str:
    d = (decl or "").upper()
    if "BOOL" in d:
        return "boolean"
    if "INT" in d:
        return "bigint"
    if any(k in d for k in ("CHAR", "CLOB", "TEXT")):
        return "text"
    if "BLOB" in d:
        return "bytea"
    if any(k in d for k in ("REAL", "FLOA", "DOUB", "NUM", "DEC")):
        return "double precision"
    if "DATETIME" in d or "TIMESTAMP" in d:
        return "timestamp"
    if d == "DATE":
        return "date"
    return "text"


def _norm_geom_type(raw: Any, dims: int | None = 2) -> str:
    if isinstance(raw, int):
        return _SPATIALITE_INT_TYPES.get(raw, "GEOMETRY")
    t = str(raw or "").strip().upper().replace(" ", "")
    if dims and dims > 2:
        return "GEOMETRY"
    return t if t in _GEOM_TYPES else "GEOMETRY"


# ------------------------------------------------------------------ modelo

@dataclass
class Col:
    src: str                 # nombre en origen
    dst: str                 # nombre en destino (saneado)
    pgtype: str              # tipo en destino ("geometry" para la geometria)
    is_geom: bool = False
    cast: bool = False       # origen PG: se leyo con ::text


@dataclass
class TableSpec:
    src: str
    dst: str
    cols: list[Col]
    geom_type: str = "GEOMETRY"
    srid: int = 0
    rows: int = 0
    where: str | None = None     # condicion SQL de origen: migra solo esas filas
    warnings: list[str] = field(default_factory=list)
    wkt_cols: set[str] = field(default_factory=set)   # columnas geometricas ADICIONALES (origen PG): se copian como WKT

    @property
    def geom(self) -> Col | None:
        return next((c for c in self.cols if c.is_geom), None)


def _build_cols(names_types: list[tuple[str, str, bool, bool]]) -> list[Col]:
    dsts = _unique([slug(n, "col") for n, _, _, _ in names_types])
    return [Col(n, d, t, g, c) for (n, t, g, c), d in zip(names_types, dsts)]


def _where_sql(spec: TableSpec) -> str:
    return f" WHERE ({spec.where})" if spec.where else ""


def check_where(table: str, cond: Any) -> str:
    """Condicion SQL de filtrado: una sola expresion, sin comentarios ni sentencias encadenadas.
    El origen se abre en solo lectura, asi que aunque la condicion sea ingeniosa no puede escribir."""
    w = str(cond or "").strip()
    w = re.sub(r"^where\s+", "", w, flags=re.I)
    if not w:
        raise MigrationError(f"el filtro de '{table}' esta vacio.")
    if len(w) > 2000 or ";" in w or "--" in w or "/*" in w:
        raise MigrationError(f"el filtro de '{table}' no es valido: una sola condicion, sin ';' ni comentarios.")
    return w


async def _apply_subset(
    src: _Source, specs: list[TableSpec], where: dict[str, str] | None, columns: dict[str, list[str]] | None,
) -> None:
    """Restringe cada tabla a una parte: filas (``where``) y/o columnas (``columns``). Claves por nombre de origen."""
    by_name = {s.src.lower(): s for s in specs}
    for label, opt in (("where", where), ("columns", columns)):
        missing = [k for k in (opt or {}) if str(k).lower() not in by_name]
        if missing:
            raise MigrationError(f"{label}: tablas que no estan en la migracion: {', '.join(map(str, missing))}")
    for key, cond in (where or {}).items():
        spec = by_name[str(key).lower()]
        spec.where = check_where(spec.src, cond)
        spec.rows = await src.count(spec)
    for key, names in (columns or {}).items():
        spec = by_name[str(key).lower()]
        wanted = [str(n).strip() for n in (names or []) if str(n).strip()]
        if not wanted:
            raise MigrationError(f"columns: la lista de '{spec.src}' esta vacia.")
        low = {c.src.lower(): c for c in spec.cols}
        bad = [n for n in wanted if n.lower() not in low]
        if bad:
            raise MigrationError(f"columns: '{spec.src}' no tiene las columnas {', '.join(bad)}.")
        keep = {low[n.lower()].src for n in wanted}
        spec.cols = [c for c in spec.cols if c.src in keep]
        if spec.geom is None and spec.srid:
            spec.warnings.append("sin la columna de geometria: la tabla se copia solo con atributos")


# ------------------------------------------------------------------ origen

class _Source:
    kind = ""

    async def tables(self, wanted: list[str] | None) -> list[TableSpec]: ...
    async def count(self, spec: TableSpec) -> int: ...
    def rows(self, spec: TableSpec, batch: int, limit: int | None) -> AsyncIterator[list[tuple]]: ...
    async def close(self) -> None: ...


class _SqliteSource(_Source):
    def __init__(self, db_path: str):
        self.db_path = db_path
        self.kind = "spatialite/geopackage"
        self._conn = None
        self._gpkg = False

    async def _c(self):
        if self._conn is None:
            self._conn = await spatial.connect(self.db_path, readonly=True)
        return self._conn

    async def tables(self, wanted):
        conn = await self._c()
        layers = {layer["table"]: layer for layer in await spatial.list_layers(self.db_path)}
        self._gpkg = await spatial.object_exists(self.db_path, "gpkg_geometry_columns")
        names = await spatial.list_tables(self.db_path)
        if wanted:
            low = {n.lower(): n for n in names}
            missing = [w for w in wanted if w.lower() not in low]
            if missing:
                raise MigrationError(f"tablas que no existen en el origen: {', '.join(missing)}")
            names = [low[w.lower()] for w in wanted]
        out: list[TableSpec] = []
        for name in names[:MAX_TABLES]:
            async with conn.execute(f"PRAGMA table_info({spatial.quote_ident(name)})") as cur:
                info = await cur.fetchall()
            layer = layers.get(name)
            gcol = layer["geometry_column"] if layer else None
            cols = []
            for _, cname, ctype, *_ in info:
                if gcol and cname == gcol:
                    cols.append((cname, "geometry", True, False))
                else:
                    cols.append((cname, pg_type_from_sqlite(ctype), False, False))
            spec = TableSpec(name, slug(name, "tabla"), _build_cols(cols))
            if layer:
                spec.srid = int(layer.get("srid") or 0)
                spec.geom_type = _norm_geom_type(layer.get("type"))
                if not self._gpkg and not spatial.spatialite_enabled():
                    spec.warnings.append(
                        "mod_spatialite no esta disponible: la geometria de SpatiaLite no se puede leer "
                        "(ejecuta 'atlasgeo install spatialite' o define MOD_SPATIALITE)."
                    )
            async with conn.execute(f"SELECT count(*) FROM {spatial.quote_ident(name)}") as cur:
                spec.rows = int((await cur.fetchone())[0])
            out.append(spec)
        return out

    async def count(self, spec):
        conn = await self._c()
        sql = f"SELECT count(*) FROM {spatial.quote_ident(spec.src)}" + _where_sql(spec)
        try:
            async with conn.execute(sql) as cur:
                return int((await cur.fetchone())[0])
        except Exception as exc:  # noqa: BLE001 - sqlite3.Error / aiosqlite.Error
            raise MigrationError(f"filtro invalido en '{spec.src}': {exc}") from exc

    async def rows(self, spec, batch, limit):
        conn = await self._c()
        coerce = []
        for c in spec.cols:
            coerce.append(None if c.is_geom else _coercer(c.pgtype))
        sel = []
        for c in spec.cols:
            q = spatial.quote_ident(c.src)
            sel.append(f"AsBinary({q})" if c.is_geom and not self._gpkg else q)
        sql = f"SELECT {', '.join(sel)} FROM {spatial.quote_ident(spec.src)}" + _where_sql(spec)
        if limit:
            sql += f" LIMIT {int(limit)}"
        async with conn.execute(sql) as cur:
            while True:
                chunk = await cur.fetchmany(batch)
                if not chunk:
                    return
                out = []
                for row in chunk:
                    rec = []
                    for v, c, fn in zip(row, spec.cols, coerce):
                        if v is None:
                            rec.append(None)
                        elif c.is_geom:
                            rec.append(gpkg_to_ewkb(v, spec.srid) if self._gpkg else to_ewkb(bytes(v), spec.srid))
                        else:
                            try:
                                rec.append(fn(v))
                            except Exception:  # noqa: BLE001 - SQLite es de tipado dinamico
                                rec.append(None)
                    out.append(tuple(rec))
                yield out

    async def close(self):
        if self._conn is not None:
            await self._conn.close()
            self._conn = None


class _GdbSource(_Source):
    """Geodatabase (.gdb) leida directamente con GDAL: sin copias intermedias."""

    def __init__(self, db_path: str):
        self.db_path = db_path
        self.kind = "geodatabase"
        self._geom: dict[str, str] = {}

    async def tables(self, wanted):
        layers = {layer["table"]: layer for layer in await spatial.list_layers(self.db_path)}
        names = await spatial.list_tables(self.db_path)
        if wanted:
            low = {n.lower(): n for n in names}
            missing = [w for w in wanted if w.lower() not in low]
            if missing:
                raise MigrationError(f"tablas que no existen en el origen: {', '.join(missing)}")
            names = [low[w.lower()] for w in wanted]
        out: list[TableSpec] = []
        for name in names[:MAX_TABLES]:
            layer = layers.get(name)
            gcol = layer["geometry_column"] if layer else None
            cols = [(c["name"], "geometry", True, False) if c["name"] == gcol
                    else (c["name"], pg_type_from_sqlite(c["type"]), False, False)
                    for c in await spatial.table_schema(self.db_path, name)]
            spec = TableSpec(name, slug(name, "tabla"), _build_cols(cols))
            if layer:
                spec.srid = int(layer.get("srid") or 0)
                spec.geom_type = _norm_geom_type(layer.get("type"))
                self._geom[name] = gcol
            spec.rows = await self.count(spec)
            out.append(spec)
        return out

    async def count(self, spec):
        try:
            return await asyncio.to_thread(gdb.count, self.db_path, spec.src, spec.where)
        except Exception as exc:  # noqa: BLE001 - GDAL lanza varios tipos segun el fallo
            raise MigrationError(f"filtro invalido en '{spec.src}': {exc}") from exc

    async def rows(self, spec, batch, limit):
        attrs = [c for c in spec.cols if not c.is_geom]
        geom = spec.geom
        coerce = [_coercer(c.pgtype) for c in attrs]
        chunks = gdb.iter_rows(self.db_path, spec.src, [c.src for c in attrs], geom.src if geom else None,
                               spec.where, batch, limit)
        while True:
            chunk = await asyncio.to_thread(next, chunks, None)
            if chunk is None:
                return
            out = []
            for row in chunk:
                rec = []
                for v, fn in zip(row[:len(attrs)], coerce):
                    try:
                        rec.append(None if v is None else fn(v))
                    except Exception:  # noqa: BLE001 - un valor raro no tumba la migracion
                        rec.append(None)
                values = {c.src: v for c, v in zip(attrs, rec)}
                if geom:
                    values[geom.src] = to_ewkb(bytes(row[-1]), spec.srid) if row[-1] is not None else None
                out.append(tuple(values[c.src] for c in spec.cols))
            yield out

    async def close(self):
        return None


def _conn_kwargs(name: str) -> dict[str, Any]:
    """Parametros asyncpg de una conexion registrada. Resuelve password_env; exige SSL en Supabase."""
    conns = postgis.registered_conns()
    if name not in conns:
        raise MigrationError(
            f"conexion PostGIS '{name}' no registrada. Registradas: {', '.join(sorted(conns)) or '(ninguna)'}. "
            "Agregala en la WebUI (Bases de datos > PostGIS)."
        )
    from atlasgeo_ai.tools.config_store import resolve_postgis_password

    e = conns[name]
    kw: dict[str, Any] = {
        "host": e["host"], "port": int(e["port"]), "user": e["user"],
        "password": resolve_postgis_password(e), "database": e["dbname"],
        "command_timeout": 600, "server_settings": {"application_name": "atlasgeo-migrate"},
    }
    mode = str(e.get("sslmode") or "").strip()
    if mode:
        kw["ssl"] = mode
    elif str(e["host"]).endswith(("supabase.co", "supabase.com")):
        kw["ssl"] = "require"
    return kw


class _PgSource(_Source):
    def __init__(self, conn_name: str, schema: str):
        self.name, self.schema = conn_name, schema
        self.kind = "postgis"
        self._conn: asyncpg.Connection | None = None

    async def _c(self) -> asyncpg.Connection:
        if self._conn is None:
            try:
                self._conn = await asyncpg.connect(**_conn_kwargs(self.name))
            except (OSError, asyncpg.PostgresError) as exc:
                raise MigrationError(f"no se pudo conectar al origen '{self.name}': {connect_failure_reason(exc)}") from exc
        return self._conn

    async def tables(self, wanted):
        c = await self._c()
        rows = await c.fetch(
            "SELECT table_name FROM information_schema.tables WHERE table_schema=$1 AND table_type='BASE TABLE' "
            "AND table_name <> 'spatial_ref_sys' ORDER BY table_name", self.schema)
        names = [r["table_name"] for r in rows]
        if wanted:
            low = {n.lower(): n for n in names}
            missing = [w for w in wanted if w.lower() not in low]
            if missing:
                raise MigrationError(f"tablas que no existen en {self.schema}: {', '.join(missing)}")
            names = [low[w.lower()] for w in wanted]
        geo = {}
        try:
            for r in await c.fetch(
                "SELECT f_table_name t, f_geometry_column c, type, srid, coord_dimension d "
                "FROM geometry_columns WHERE f_table_schema=$1", self.schema):
                geo.setdefault(r["t"], r)
        except asyncpg.PostgresError:
            pass                                       # sin PostGIS: tablas sin geometria
        out: list[TableSpec] = []
        for name in names[:MAX_TABLES]:
            attrs = await c.fetch(
                "SELECT a.attname n, format_type(a.atttypid, a.atttypmod) t FROM pg_attribute a "
                "WHERE a.attrelid = ($1||'.'||$2)::regclass AND a.attnum>0 AND NOT a.attisdropped ORDER BY a.attnum",
                _qi(self.schema), _qi(name))
            g = geo.get(name)
            cols = []
            extra_geoms: set[str] = set()
            for a in attrs:
                if g and a["n"] == g["c"]:
                    cols.append((a["n"], "geometry", True, False))
                elif _PG_SIMPLE.match(a["t"].lower()):
                    cols.append((a["n"], a["t"], False, False))
                else:
                    if a["t"].lower().startswith(("geometry", "geography")):
                        extra_geoms.add(a["n"])
                    cols.append((a["n"], "text", False, True))
            spec = TableSpec(name, slug(name, "tabla"), _build_cols(cols))
            spec.wkt_cols = extra_geoms
            if g:
                spec.srid = int(g["srid"] or 0)
                spec.geom_type = _norm_geom_type(g["type"], int(g["d"] or 2))
            if spec.wkt_cols:
                spec.warnings.append("columnas geometricas adicionales (solo se migra una) copiadas como WKT en texto: "
                                     + ", ".join(sorted(spec.wkt_cols)))
            other = [x.src for x in spec.cols if x.cast and x.src not in spec.wkt_cols]
            if other:
                spec.warnings.append("columnas de tipo no estandar copiadas como texto: " + ", ".join(other))
            spec.rows = int(await c.fetchval(f"SELECT count(*) FROM {_qi(self.schema)}.{_qi(name)}"))
            out.append(spec)
        return out

    async def count(self, spec):
        c = await self._c()
        sql = f"SELECT count(*) FROM {_qi(self.schema)}.{_qi(spec.src)}" + _where_sql(spec)
        try:
            async with c.transaction(readonly=True):
                return int(await c.fetchval(sql))
        except asyncpg.PostgresError as exc:
            raise MigrationError(f"filtro invalido en '{spec.src}': {exc}") from exc

    async def rows(self, spec, batch, limit):
        c = await self._c()
        sel = []
        for col in spec.cols:
            q = _qi(col.src)
            if col.is_geom:
                sel.append(f"ST_AsEWKB({q}) AS {q}")
            elif col.cast and col.src in spec.wkt_cols:
                sel.append(f"ST_AsEWKT({q}) AS {q}")          # WKT legible, no el hexadecimal de ::text
            elif col.cast:
                sel.append(f"{q}::text AS {q}")
            else:
                sel.append(q)
        sql = f"SELECT {', '.join(sel)} FROM {_qi(self.schema)}.{_qi(spec.src)}" + _where_sql(spec)
        if limit:
            sql += f" LIMIT {int(limit)}"
        async with c.transaction(readonly=True):
            cur = await c.cursor(sql)                      # asyncpg: se AWAIT-ea y se lee por lotes con fetch(n); sin prefetch
            while True:
                chunk = await cur.fetch(batch)
                if not chunk:
                    return
                yield [tuple(r.values()) for r in chunk]

    async def close(self):
        if self._conn is not None:
            await self._conn.close()
            self._conn = None


async def _open_source(source: str, schema: str) -> _Source:
    if source in postgis.registered_conns():
        return _PgSource(source, schema)
    try:
        path = spatial.resolve_db_path(source)
        return _GdbSource(path) if gdb.is_gdb(path) else _SqliteSource(path)
    except ValueError as exc:
        raise MigrationError(
            f"'{source}' no es una conexion PostGIS ni una BD espacial registrada ({exc}). "
            "Mira spatial_db_list y postgis_conn_list."
        ) from exc


async def list_source_tables(source: str, schema: str = "public") -> list[str]:
    """Nombres de tablas migrables del origen (solo lectura, sin esquemas ni filas)."""
    src = await _open_source(source, schema)
    try:
        specs = await src.tables(None)
        return [s.src for s in specs]
    finally:
        await src.close()


async def list_source_schemas(source: str) -> list[str]:
    """Esquemas con tablas espaciales de una conexion PostGIS de origen (solo lectura). Un archivo local no tiene esquemas."""
    if source not in postgis.registered_conns():
        return []
    res = await postgis.query(source, "SELECT DISTINCT f_table_schema AS s FROM geometry_columns ORDER BY 1", limit=200)
    return [str(row["s"]) for row in res["rows"]]


# ------------------------------------------------------------------ destino

async def _geom_namespace(conn: asyncpg.Connection) -> str | None:
    return await conn.fetchval(
        "SELECT n.nspname FROM pg_type t JOIN pg_namespace n ON n.oid=t.typnamespace "
        "WHERE t.typname='geometry' ORDER BY (n.nspname='public') DESC, n.nspname LIMIT 1")


PREREQ_POSTGIS = (
    "PostGIS no esta instalado en el destino. Es un requisito: instalalo primero (CLI: `atlasgeo postgis enable "
    "<conexion>`, WebUI: boton «Instalar PostGIS») o repite con install_postgis=true / --instalar-postgis."
)


def is_supabase_host(host: Any) -> bool:
    return str(host or "").lower().endswith(("supabase.co", "supabase.com"))


def postgis_install_sql(supabase: bool) -> list[str]:
    """SQL que instala PostGIS. En Supabase las extensiones van en el esquema `extensions`."""
    if supabase:
        return ["CREATE SCHEMA IF NOT EXISTS extensions",
                "CREATE EXTENSION IF NOT EXISTS postgis WITH SCHEMA extensions"]
    return ["CREATE EXTENSION IF NOT EXISTS postgis"]


async def _install_postgis_on(conn: asyncpg.Connection, *, supabase: bool) -> str:
    """Instala PostGIS (idempotente) y devuelve el esquema donde quedo el tipo `geometry`."""
    ns = await _geom_namespace(conn)
    if ns:
        return ns
    try:
        for stmt in postgis_install_sql(supabase):
            await conn.execute(stmt)
    except asyncpg.InsufficientPrivilegeError as exc:
        raise MigrationError(
            "el usuario de la conexion no tiene permiso para crear extensiones. En Supabase usa el usuario "
            "`postgres.<ID>` o activa PostGIS desde Database → Extensions en su panel.") from exc
    except asyncpg.PostgresError as exc:
        raise MigrationError(f"no se pudo instalar PostGIS en el destino: {exc}") from exc
    ns = await _geom_namespace(conn)
    if not ns:
        raise MigrationError("PostGIS no quedo disponible en el destino.")
    return ns


async def _open_target(name: str) -> asyncpg.Connection:
    kw = _conn_kwargs(name)
    try:
        return await asyncpg.connect(**kw)
    except (OSError, asyncpg.PostgresError) as exc:
        hint = ""
        if str(kw["host"]).startswith("db.") and str(kw["host"]).endswith("supabase.co"):
            hint = " (el host directo de Supabase es solo IPv6: usa el host del pooler, aws-0-<region>.pooler.supabase.com)"
        raise MigrationError(f"no se pudo conectar a '{name}': {connect_failure_reason(exc)}{hint}") from exc


async def postgis_status(target: str) -> dict[str, Any]:
    """¿Tiene PostGIS la conexion `target`? Solo lectura."""
    conn = await _open_target(target)
    try:
        row = await conn.fetchrow(
            "SELECT e.extversion AS version, n.nspname AS schema FROM pg_extension e "
            "JOIN pg_namespace n ON n.oid=e.extnamespace WHERE e.extname='postgis'")
        avail = await conn.fetchval("SELECT 1 FROM pg_available_extensions WHERE name='postgis'")
    finally:
        await conn.close()
    host = postgis.registered_conns().get(target, {}).get("host", "")
    return {"conn": target, "installed": row is not None, "version": row["version"] if row else None,
            "schema": row["schema"] if row else None, "available": bool(avail), "supabase": is_supabase_host(host),
            "sql": postgis_install_sql(is_supabase_host(host))}


async def install_postgis(target: str) -> dict[str, Any]:
    """Instala PostGIS en `target` (idempotente). Es una ESCRITURA: la UI/CLI la piden con consentimiento."""
    host = postgis.registered_conns().get(target, {}).get("host", "")
    conn = await _open_target(target)
    try:
        was = await _geom_namespace(conn) is not None
        ns = await _install_postgis_on(conn, supabase=is_supabase_host(host))
    finally:
        await conn.close()
    st = await postgis_status(target)
    st.update({"geometry_schema": ns, "ya_estaba": was, "ejecutado": [] if was else postgis_install_sql(is_supabase_host(host))})
    return st


def _col_ddl(c: Col, spec: TableSpec, ns: str, generic: bool) -> str:
    if c.is_geom:
        gt = "GEOMETRY" if generic else spec.geom_type
        return f"{_qi(c.dst)} {_qi(ns)}.geometry({gt}, {max(spec.srid, 0)})"
    return f"{_qi(c.dst)} {c.pgtype}"


def validate_schema(schema: str) -> str:
    s = slug(schema, "atlasgeo")
    if is_system_schema(s):
        raise MigrationError(f"el esquema '{schema}' es del sistema; elige otro (por defecto atlasgeo_<origen>).")
    return s


async def _copy_chunk(tgt: asyncpg.Connection, table: str, chunk: list[tuple], names: list[str], schema: str) -> None:
    """Copia un lote; si el servidor lo cancela por tiempo (QueryCanceled), lo parte a la mitad y reintenta.
    Cada intento va en un savepoint para no abortar la transaccion de la tabla."""
    try:
        async with tgt.transaction():
            await tgt.copy_records_to_table(table, records=chunk, columns=names, schema_name=schema)
    except asyncpg.QueryCanceledError:
        if len(chunk) <= 1:
            raise
        mid = len(chunk) // 2
        await _copy_chunk(tgt, table, chunk[:mid], names, schema)
        await _copy_chunk(tgt, table, chunk[mid:], names, schema)


async def _load_table(
    tgt: asyncpg.Connection, src: _Source, spec: TableSpec, schema: str, ns: str, *, if_exists: str,
    confirm_replace: bool, enable_rls: bool, batch: int, limit: int | None, generic: bool,
) -> dict[str, Any]:
    full = f"{_qi(schema)}.{_qi(spec.dst)}"
    exists = bool(await tgt.fetchval(
        "SELECT 1 FROM information_schema.tables WHERE table_schema=$1 AND table_name=$2", schema, spec.dst))
    if exists and if_exists == "fail":
        raise MigrationError(f"la tabla {schema}.{spec.dst} ya existe (usa if_exists='append' o 'replace').")
    if exists and if_exists == "replace" and not confirm_replace:
        raise MigrationError(f"'replace' borra {schema}.{spec.dst}: repite con confirm_replace=true.")
    try:                                               # tablas grandes: el limite por sentencia de Supabase (~2 min) corta el COPY/indice
        await tgt.execute("SET statement_timeout = 0")
    except asyncpg.PostgresError:
        pass
    async with tgt.transaction():
        if exists and if_exists == "replace":
            await tgt.execute(f"DROP TABLE {full}")
            exists = False
        if not exists:
            ddl = ", ".join(_col_ddl(c, spec, ns, generic) for c in spec.cols)
            await tgt.execute(f"CREATE TABLE {full} ({ddl})")
        names = [c.dst for c in spec.cols]
        copied = 0
        async for chunk in src.rows(spec, batch, limit):
            await _copy_chunk(tgt, spec.dst, chunk, names, schema)
            copied += len(chunk)
        g = spec.geom
        if g and not (exists and if_exists == "append"):
            await tgt.execute(f"CREATE INDEX IF NOT EXISTS {_qi(spec.dst[:50] + '_geom_gix')} ON {full} USING gist ({_qi(g.dst)})")
        if enable_rls and not exists:
            await tgt.execute(f"ALTER TABLE {full} ENABLE ROW LEVEL SECURITY")
    total = await tgt.fetchval(f"SELECT count(*) FROM {full}")
    return {"filas_copiadas": copied, "filas_en_destino": int(total)}


# ------------------------------------------------------------------ API publica

def _default_schema(source: str) -> str:
    """`atlasgeo_<origen>`. Si el origen es una RUTA se usa solo el nombre del archivo (sin carpetas ni extension):
    la ruta entera superaria el limite de 63 caracteres de un identificador de PostgreSQL."""
    name = str(source)
    if any(sep in name for sep in ("/", "\\")):
        name = Path(name.replace("\\", "/")).stem
    return validate_schema(f"atlasgeo_{slug(name)}")


def _spec_summary(s: TableSpec) -> dict[str, Any]:
    g = s.geom
    return {
        "origen": s.src, "destino": s.dst, "filas": s.rows, **({"filtro": s.where} if s.where else {}),
        "columnas": [{"origen": c.src, "destino": c.dst, "tipo": c.pgtype} for c in s.cols if not c.is_geom][:60],
        "geometria": ({"columna": g.dst, "tipo": s.geom_type, "srid": s.srid} if g else None),
        "avisos": s.warnings + (
            ["sin SRID: la geometria queda con SRID 0"] if g and s.srid <= 0 else []),
    }


# ------------------------------------------------------------------ destino GeoPackage (PostGIS/SpatiaLite -> .gpkg)

def is_gpkg_target(target: Any) -> bool:
    """El destino es un archivo GeoPackage (ruta que termina en .gpkg) y no una conexion PostGIS."""
    return str(target or "").strip().lower().endswith(".gpkg")


def _plain(value: Any) -> Any:
    """Valor apto para escribir en un campo de GeoPackage (JSON/UUID/etc. pasan a texto)."""
    if isinstance(value, (dict, list, tuple, set)):
        return json.dumps(value, ensure_ascii=False, default=str)
    if value is None or isinstance(value, (str, int, float, bool, bytes, date, datetime)):
        return value
    if type(value).__name__ in ("Decimal",):
        return float(value)
    return str(value)


def _gpkg_layers(path: Path) -> dict[str, int]:
    """{capa: filas} del GeoPackage (vacio si el archivo no existe)."""
    if not path.is_file():
        return {}
    import pyogrio

    return {str(name): int(pyogrio.read_info(str(path), layer=str(name)).get("features") or 0)
            for name, _ in pyogrio.list_layers(str(path))}


def _write_batch(path: Path, layer: str, spec: TableSpec, rows: list[tuple], *, append: bool) -> None:
    """Escribe un lote en la capa `layer` del GeoPackage (la geometria llega como EWKB desde el origen)."""
    import geopandas as gpd
    import pandas as pd
    import shapely

    cols = spec.cols
    data: dict[str, list[Any]] = {}
    geoms: list[Any] | None = None
    for i, c in enumerate(cols):
        values = [r[i] for r in rows]
        if c.is_geom:
            geoms = list(shapely.from_wkb([bytes(v) if v is not None else None for v in values]))
        elif c.src.lower() == "fid":
            continue                                    # `fid` es el identificador de fila del GeoPackage: lo asigna GDAL
        else:
            data[c.src] = [_plain(v) for v in values]
    crs = f"EPSG:{spec.srid}" if spec.srid and spec.srid > 0 else None
    frame = pd.DataFrame(data)
    gdf = gpd.GeoDataFrame(frame, geometry=geoms, crs=crs) if geoms is not None else frame
    if geoms is None:                                   # tabla sin geometria: GeoPackage la guarda como tabla de atributos
        gdf = gpd.GeoDataFrame(frame, geometry=[None] * len(frame))
    gdf.to_file(str(path), layer=layer, driver="GPKG", mode="a" if append else "w")


def _is_registered_db(path: Path) -> bool:
    """La ruta es una BD espacial que el usuario registro (puede vivir en cualquier carpeta del equipo)."""
    try:
        target = path.resolve()
    except (OSError, RuntimeError, ValueError):
        return False
    for entry in spatial.registered_dbs().values():
        try:
            if entry.get("path") and Path(entry["path"]).resolve() == target:
                return True
        except (OSError, RuntimeError, ValueError, TypeError):
            continue
    return False


async def _export_gpkg(
    source: str, target: str, *, tables: list[str] | None, where: dict[str, str] | None,
    columns: dict[str, list[str]] | None, source_schema: str, if_exists: str, dry_run: bool,
    confirm_replace: bool, batch_rows: int, limit_rows: int | None, allow_any_path: bool = False,
    confirm_global_write: bool = False,
) -> dict[str, Any]:
    """Exporta tablas de una conexion PostGIS (o de otra BD espacial) a un GeoPackage: una capa por tabla.

    Una base de datos puede vivir en cualquier carpeta: se acepta un GeoPackage REGISTRADO, uno dentro de un workspace,
    o cualquier ruta cuando la pide el USUARIO (``allow_any_path``: WebUI y CLI). La herramienta del LLM no lo activa:
    el LLM no puede crear archivos en rutas sueltas del disco."""
    from atlasgeo_ai.gateway.pathguard import within_workspace

    path = Path(target).expanduser()
    if not (allow_any_path or within_workspace(path) or _is_registered_db(path)):
        raise MigrationError("el GeoPackage de destino debe ser una base registrada (atlasgeo add-spatial) o estar dentro de "
                             "un workspace; para otra carpeta usa la WebUI o la CLI (`atlasgeo migrate`).")
    if not dry_run and not allow_any_path and path.exists() and not confirm_global_write and not within_workspace(path):
        raise MigrationError(
            f"'{path.name}' es una BD GLOBAL (fuera de los workspaces activos): el LLM no la modifica salvo que el usuario "
            "lo pida. Si lo pidio, repite con confirm_global_write=true (se respalda antes) o exporta a un GeoPackage de un "
            "workspace.")
    if path.exists():                                   # no se escribe encima de un archivo que no sea una BD SQLite/GeoPackage
        try:
            spatial.validate_db_file(path)
        except ValueError as exc:
            raise MigrationError(f"el destino ya existe y no es un GeoPackage valido: {exc}") from exc
    missing = [lib for lib in ("geopandas", "pyogrio") if importlib.util.find_spec(lib) is None]
    if missing:
        raise MigrationError(f"falta una libreria para escribir GeoPackage ({', '.join(missing)}): instala geopandas y pyogrio.")
    batch = max(100, min(int(batch_rows or BATCH_ROWS), 50_000))
    src = await _open_source(source, source_schema)
    try:
        specs = await src.tables(tables)
        if not specs:
            raise MigrationError("el origen no tiene tablas para exportar.")
        await _apply_subset(src, specs, where, columns)
        existing = await asyncio.to_thread(_gpkg_layers, path)
        report: dict[str, Any] = {
            "origen": source, "tipo_origen": src.kind, "destino": str(path), "formato": "geopackage",
            "dry_run": dry_run, "if_exists": if_exists, "tablas": [], "filas_totales": sum(s.rows for s in specs),
        }
        for s in specs:
            row = _spec_summary(s)
            row["capa"] = s.src
            row["destino"] = s.src                       # el GeoPackage conserva el nombre y las columnas originales
            row["columnas"] = [{"origen": c.src, "destino": c.src, "tipo": c.pgtype} for c in s.cols if not c.is_geom][:60]
            row["existe_en_destino"] = s.src in existing
            if any(c.src.lower() == "fid" and not c.is_geom for c in s.cols):
                row["avisos"].append("la columna 'fid' no se copia como atributo: en un GeoPackage es el identificador de "
                                     "fila y se regenera (1..n).")
                row["columnas"] = [c for c in row["columnas"] if c["origen"].lower() != "fid"]
            if limit_rows:
                row["filas_a_copiar"] = min(s.rows, limit_rows)
            if row["existe_en_destino"] and if_exists == "fail":
                row["avisos"].append("la capa ya existe en el GeoPackage: con if_exists='fail' se detendra; usa 'append' "
                                     "(suma filas) o 'replace' (con confirm_replace=true).")
            report["tablas"].append(row)
        if dry_run:
            report["siguiente_paso"] = "Repite con dry_run=false para escribir el GeoPackage."
            return report
        path.parent.mkdir(parents=True, exist_ok=True)
        report["ok"] = True
        if path.exists() and not within_workspace(path):      # escritura confirmada en una BD global: respaldo + auditoria
            from atlasgeo_ai.gateway import global_guard

            report["respaldo"] = await global_guard.backup(path)
            global_guard.audit("db_migrate", path=str(path), origen=source, tablas=[s.src for s in specs],
                               if_exists=if_exists, via="usuario" if allow_any_path else "llm", respaldo=report["respaldo"])
        for spec, tab in zip(specs, report["tablas"]):
            layer, exists = spec.src, spec.src in existing
            if exists and if_exists == "fail":
                tab["estado"] = f"error: la capa {layer} ya existe (usa if_exists='append' o 'replace')."
            elif exists and if_exists == "replace" and not confirm_replace:
                tab["estado"] = f"error: 'replace' sobrescribe la capa {layer}: repite con confirm_replace=true."
            else:
                copied, first = 0, True
                try:
                    async for chunk in src.rows(spec, batch, limit_rows):
                        # primer lote: crea (o sobrescribe) la capa; con append todos los lotes suman
                        await asyncio.to_thread(_write_batch, path, layer, spec, chunk,
                                                append=(not first) or (exists and if_exists == "append"))
                        copied += len(chunk)
                        first = False
                    after = (await asyncio.to_thread(_gpkg_layers, path)).get(layer, 0)
                    base = existing.get(layer, 0) if if_exists == "append" else 0
                    expected = min(spec.rows, limit_rows) if limit_rows else spec.rows
                    tab.update(filas_copiadas=copied, filas_en_destino=after, estado="ok",
                               coincide=(copied == expected and after == base + copied))
                    if copied == 0:
                        tab["estado"] = "ok (sin filas: la capa no se creo)"
                except Exception as exc:  # noqa: BLE001 - una tabla que falla no tira las demas
                    tab["estado"] = f"error: {type(exc).__name__}: {str(exc)[:160]}"
            if not str(tab.get("estado", "")).startswith("ok"):
                report["ok"] = False
        return report
    finally:
        await src.close()


async def migrate(
    source: str,
    target: str,
    *,
    tables: list[str] | None = None,
    where: dict[str, str] | None = None,
    columns: dict[str, list[str]] | None = None,
    schema: str | None = None,
    source_schema: str = "public",
    if_exists: str = "fail",
    dry_run: bool = True,
    confirm_replace: bool = False,
    enable_rls: bool = True,
    batch_rows: int = BATCH_ROWS,
    limit_rows: int | None = None,
    install_postgis: bool = False,
    allow_any_path: bool = False,
    confirm_global_write: bool = False,
) -> dict[str, Any]:
    """Plan (dry_run) o migracion real de ``source`` a la conexion PostGIS ``target`` (o a un GeoPackage).

    ``allow_any_path``: el USUARIO (WebUI/CLI) permite un GeoPackage nuevo en cualquier carpeta; la herramienta del LLM
    lo deja en False (solo BD registradas o workspaces)."""
    if if_exists not in ("fail", "append", "replace"):
        raise MigrationError("if_exists debe ser fail, append o replace.")
    if is_gpkg_target(target):                           # PostGIS/SpatiaLite -> archivo GeoPackage
        return await _export_gpkg(
            source, target, tables=tables, where=where, columns=columns, source_schema=source_schema,
            if_exists=if_exists, dry_run=dry_run, confirm_replace=confirm_replace, batch_rows=batch_rows,
            limit_rows=limit_rows, allow_any_path=allow_any_path, confirm_global_write=confirm_global_write)
    if source == target:
        raise MigrationError("origen y destino son la misma conexion.")
    batch = max(100, min(int(batch_rows or BATCH_ROWS), 50_000))
    dst_schema = validate_schema(schema) if schema else _default_schema(source)
    kw = _conn_kwargs(target)                           # valida que el destino exista antes de tocar el origen
    src = await _open_source(source, source_schema)
    try:
        specs = await src.tables(tables)
        if not specs:
            raise MigrationError("el origen no tiene tablas para migrar.")
        await _apply_subset(src, specs, where, columns)
        report: dict[str, Any] = {
            "origen": source, "tipo_origen": src.kind, "destino": target, "esquema_destino": dst_schema,
            "dry_run": dry_run, "if_exists": if_exists,
            "tablas": [_spec_summary(s) for s in specs],
            "filas_totales": sum(s.rows for s in specs),
        }
        try:
            tgt = await asyncpg.connect(**kw)
        except (OSError, asyncpg.PostgresError) as exc:
            hint = ""
            if str(kw["host"]).startswith("db.") and str(kw["host"]).endswith("supabase.co"):
                hint = " (el host directo de Supabase es solo IPv6: usa el host del pooler, aws-0-<region>.pooler.supabase.com)"
            raise MigrationError(f"no se pudo conectar al destino '{target}': {connect_failure_reason(exc)}{hint}") from exc
        try:
            if dry_run:
                ns = await _geom_namespace(tgt)
                report["postgis_en_destino"] = bool(ns)
                if not ns:
                    report["requisito"] = PREREQ_POSTGIS
                existing = {r["table_name"] for r in await tgt.fetch(
                    "SELECT table_name FROM information_schema.tables WHERE table_schema=$1", dst_schema)}
                for t in report["tablas"]:
                    t["existe_en_destino"] = t["destino"] in existing
                    if limit_rows:                         # el plan debe reflejar lo que realmente se copiara
                        t["filas_a_copiar"] = min(t["filas"], limit_rows)
                    if t["existe_en_destino"] and if_exists == "fail":
                        t["avisos"].append("la tabla ya existe en el destino: con if_exists='fail' la migracion se "
                                           "detendra; usa 'append' (suma filas) o 'replace' (con confirm_replace=true).")
                report["siguiente_paso"] = (
                    "Repite con dry_run=false para ejecutar la migracion." if ns
                    else "Primero instala PostGIS en el destino (requisito) y luego repite con dry_run=false.")
                return report
            ns = await _geom_namespace(tgt)
            if not ns:
                if not install_postgis:
                    raise MigrationError(PREREQ_POSTGIS)
                ns = await _install_postgis_on(tgt, supabase=is_supabase_host(kw["host"]))
            # COPY binario necesita un codec para `geometry` (EWKB tal cual en ambos sentidos).
            await tgt.set_type_codec("geometry", schema=ns, encoder=bytes, decoder=bytes, format="binary")
            await tgt.execute(f"CREATE SCHEMA IF NOT EXISTS {_qi(dst_schema)}")
            for spec, tab in zip(specs, report["tablas"]):
                if any("mod_spatialite" in w for w in spec.warnings):
                    tab["estado"] = "omitida: " + spec.warnings[0]
                    continue
                last: Exception | None = None
                for generic in (False, True):
                    try:
                        res = await _load_table(
                            tgt, src, spec, dst_schema, ns, if_exists=if_exists,
                            confirm_replace=confirm_replace, enable_rls=enable_rls, batch=batch,
                            limit=limit_rows, generic=generic)
                        tab.update(res)
                        tab["estado"] = "ok" + (" (geometria generica por tipos mezclados)" if generic and spec.geom else "")
                        tab["coincide"] = res["filas_copiadas"] == (min(spec.rows, limit_rows) if limit_rows else spec.rows)
                        last = None
                        break
                    except MigrationError as exc:
                        last = exc
                        break
                    except (asyncpg.PostgresError, ValueError) as exc:
                        last = exc
                        if generic or not spec.geom or "geometry" not in str(exc).lower():
                            break
                if last is not None:
                    tab["estado"] = f"error: {last}"
            report["ok"] = all(str(t.get("estado", "")).startswith("ok") for t in report["tablas"])
            return report
        finally:
            await tgt.close()
    finally:
        await src.close()
