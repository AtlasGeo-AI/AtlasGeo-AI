# ==============================================================================
# SCRIPT_ID: gateway_geom_preflight
# DESCRIPTION: Verificacion previa (SOLO LECTURA) antes de un analisis espacial: valida las geometrias del
#   SUBCONJUNTO que se va a usar (WHERE) y comprueba si la tabla tiene indice espacial. Informa y recomienda;
#   nunca repara ni crea nada por si sola.
# INPUTS: {"conn|db": "str conexion PostGIS o BD SpatiaLite/GPKG", "table": "str", "where": "str condicion SQL"}
# OUTPUTS: {"informe": "dict con filas, invalidas, motivos, vertices maximos, indices y recomendaciones"}
# DEPENDENCIES: [asyncpg, aiosqlite]
# EPSG_TARGET: n/a
# ==============================================================================
"""Verificacion previa de geometrias e indices para PostGIS/Supabase y SpatiaLite/GeoPackage.

Reglas que aplica (acordadas con el dueno del proyecto):
  * Se valida SOLO el subconjunto que se va a usar (`where`). La tabla completa solo si el usuario lo pidio
    (`tabla_completa=true`) o si la tabla es pequena (<= SMALL_TABLE_ROWS filas).
  * Nunca modifica datos: no repara geometrias ni crea indices. Recomienda `ST_MakeValid` dentro de la consulta
    (sin tocar el original) y propone el indice, que el usuario debe confirmar.
"""

from __future__ import annotations

import re
from collections import Counter
from typing import Any, Iterable

from atlasgeo_ai.gateway import gdb, postgis, spatial

SMALL_TABLE_ROWS = 10_000        # por debajo, validar la tabla entera es barato y un indice no compensa
HEAVY_VERTICES = 100_000         # poligonos de este tamano pueden agotar el tiempo de espera al repararlos/intersectarlos
MAX_REASON_SAMPLE = 200          # motivos de invalidez que se leen para resumirlos
TOP_REASONS = 5
GDB_SPATIAL_INDEX = "indice espacial propio de la Geodatabase"

_GIST_RE = re.compile(r"\busing\s+(gist|spgist)\b", re.IGNORECASE)
_COLS_RE = re.compile(r"\((.*)\)")
_REASON_NOISE = re.compile(r"\[[^\]]*\]|\s+at or near point.*$|\s+at or near.*$", re.IGNORECASE)


def clean_where(where: str | None) -> str:
    """Condicion WHERE (sin la palabra WHERE). Una sola expresion: sin `;` ni comentarios."""
    text = (where or "").strip()
    if text.lower().startswith("where "):
        text = text[6:].strip()
    text = text.rstrip(";").strip()
    if ";" in text or "--" in text or "/*" in text:
        raise ValueError("'where' debe ser UNA condicion SQL sin ';' ni comentarios (solo la parte despues de WHERE).")
    return text


def summarize_reasons(raw: Iterable[Any], top: int = TOP_REASONS) -> list[dict[str, Any]]:
    """Agrupa los motivos de invalidez quitando las coordenadas (cada motivo trae su ubicacion)."""
    counts: Counter[str] = Counter()
    for item in raw:
        if not item:
            continue
        counts[_REASON_NOISE.sub("", str(item)).strip() or "invalida"] += 1
    return [{"motivo": reason, "n_muestra": n} for reason, n in counts.most_common(top)]


def parse_pg_indexes(rows: list[dict[str, Any]], geom_column: str) -> dict[str, Any]:
    """Separa el indice espacial de la columna de geometria de los demas indices (de `pg_indexes`)."""
    spatial_idx: str | None = None
    others: list[str] = []
    geom_l = geom_column.lower()
    for row in rows:
        name, definition = row.get("indexname"), row.get("indexdef") or ""
        cols = _COLS_RE.search(definition)
        col_text = (cols.group(1) if cols else "").lower().replace('"', "")
        if _GIST_RE.search(definition) and geom_l in col_text:
            spatial_idx = spatial_idx or name
        else:
            others.append(f"{name} ({cols.group(1) if cols else '?'})")
    return {"espacial": spatial_idx, "otros": others}


def build_recommendations(
    *, engine: str, invalidas: int, max_vertices: int | None, spatial_index: str | None,
    est_rows: int | None, where: str, geom_column: str, other_indexes: list[str],
) -> list[str]:
    """Recomendaciones accionables. Pura (sin E/S) para poder probarla."""
    recs: list[str] = []
    make_valid = "ST_MakeValid" if engine == "postgis" else "MakeValid"
    if invalidas:
        recs.append(
            f"Hay {invalidas} geometria(s) invalida(s) en el subconjunto: envuelvelas con {make_valid}({geom_column}) "
            "DENTRO de la consulta (no modifiques el dato original) y avisa al usuario: reparar puede cambiar "
            "ligeramente la forma y el area."
        )
    if max_vertices and max_vertices >= HEAVY_VERTICES:
        recs.append(
            f"Hay geometrias con {max_vertices:,} vertices: repararlas o intersectarlas puede superar el tiempo de "
            "espera (Supabase corta a los 2 min). Trabaja por lotes, acota con 'where', o hazlo en PostGIS local."
        )
    big = est_rows is None or est_rows > SMALL_TABLE_ROWS
    if not spatial_index and big:
        if engine == "postgis":
            how = (f"CREATE INDEX ... ON <tabla> USING GIST ({geom_column}) con execute_write_query "
                   "(es una escritura: muestrala y espera la confirmacion del usuario)")
        else:
            how = "spatial_db_create_index con spatial=true (muestralo al usuario antes de crearlo)"
        recs.append(f"La tabla no tiene indice espacial sobre '{geom_column}': propon crearlo con {how}.")
    if where and big and not other_indexes:
        recs.append(
            "Filtras con 'where' y la tabla no tiene otros indices: si ese filtro es frecuente, propon un indice "
            "B-Tree sobre las columnas del filtro."
        )
    if spatial_index or not big:
        recs.append(
            "Para que se use el indice: no apliques funciones (p. ej. ST_Transform) a la columna indexada, transforma "
            "el otro lado; filtra primero con && (PostGIS) o con el R-Tree rtree_<tabla>_<geom> (GeoPackage)."
        )
    return recs


def _conclude(report: dict[str, Any], engine: str, where: str) -> dict[str, Any]:
    """Estado final y recomendaciones del informe (lo comparten PostGIS y SpatiaLite)."""
    sub = report["subconjunto"]
    invalidas = sub.get("invalidas", 0)
    report["estado"] = "ok" if not invalidas and "validacion_error" not in sub else "revisar"
    report["recomendaciones"] = build_recommendations(
        engine=engine, invalidas=invalidas, max_vertices=sub.get("max_vertices"),
        spatial_index=report["indices"]["espacial"], est_rows=report["filas_aprox_tabla"], where=where,
        geom_column=report["columna_geometria"], other_indexes=report["indices"]["otros"],
    )
    return report


def _gate_message(est_rows: int | None) -> str:
    size = "no se pudo estimar" if est_rows is None else f"~{est_rows:,} filas"
    return (
        f"La tabla es grande ({size}) y no indicaste 'where'. Valido solo el subconjunto que vas a usar: acota con "
        "'where' (p. ej. el distrito o el area de estudio). Usa tabla_completa=true SOLO si el usuario pidio "
        "validar toda la tabla."
    )


def _pg_ident(name: str) -> str:
    if not isinstance(name, str) or not name or "\x00" in name:
        raise ValueError(f"identificador SQL no valido: {name!r}")
    return '"' + name.replace('"', '""') + '"'


async def preflight_postgis(
    conn: str, table: str, schema: str = "public", geom_column: str = "geom",
    where: str = "", tabla_completa: bool = False,
) -> dict[str, Any]:
    where = clean_where(where)
    col = await postgis.query(
        conn,
        "SELECT 1 AS ok FROM information_schema.columns WHERE table_schema = $1 AND table_name = $2 AND column_name = $3",
        (schema, table, geom_column), limit=1,
    )
    if not col["rows"]:
        raise ValueError(f"no existe {schema}.{table}.{geom_column} en la conexion '{conn}'.")

    est_rows: int | None = None
    est = await postgis.query(
        conn,
        "SELECT c.reltuples::bigint AS est FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
        "WHERE n.nspname = $1 AND c.relname = $2",
        (schema, table), limit=1,
    )
    if est["rows"] and est["rows"][0]["est"] is not None and est["rows"][0]["est"] >= 0:
        est_rows = int(est["rows"][0]["est"])

    idx_rows = (await postgis.query(
        conn, "SELECT indexname, indexdef FROM pg_indexes WHERE schemaname = $1 AND tablename = $2",
        (schema, table), limit=100,
    ))["rows"]
    indexes = parse_pg_indexes(idx_rows, geom_column)

    report: dict[str, Any] = {
        "motor": "postgis", "conexion": conn, "tabla": f"{schema}.{table}", "columna_geometria": geom_column,
        "filas_aprox_tabla": est_rows,
        "indices": {"espacial": indexes["espacial"], "otros": indexes["otros"]},
    }
    if not where and not tabla_completa and (est_rows is None or est_rows > SMALL_TABLE_ROWS):
        report["estado"] = "falta_filtro"
        report["mensaje"] = _gate_message(est_rows)
        return report

    src = f"SELECT {_pg_ident(geom_column)} AS g FROM {_pg_ident(schema)}.{_pg_ident(table)}"
    if where:
        src += f" WHERE ({where})"
    report["subconjunto"] = {"filtro": where or "(tabla completa)"}
    try:
        stats = (await postgis.query(
            conn,
            "SELECT count(*) AS filas, count(*) FILTER (WHERE g IS NULL) AS nulas, "
            "count(*) FILTER (WHERE g IS NOT NULL AND NOT ST_IsValid(g)) AS invalidas, "
            f"max(ST_NPoints(g)) AS max_vertices FROM ({src}) s",
            limit=1,
        ))["rows"][0]
        invalidas = int(stats["invalidas"] or 0)
        max_vertices = int(stats["max_vertices"]) if stats["max_vertices"] is not None else None
        report["subconjunto"].update(
            filas=int(stats["filas"]), geometrias_nulas=int(stats["nulas"]),
            invalidas=invalidas, max_vertices=max_vertices,
        )
        if invalidas:
            reasons = (await postgis.query(
                conn,
                f"SELECT ST_IsValidReason(g) AS motivo FROM ({src}) s WHERE g IS NOT NULL AND NOT ST_IsValid(g)",
                limit=MAX_REASON_SAMPLE,
            ))["rows"]
            report["subconjunto"]["motivos"] = summarize_reasons(r["motivo"] for r in reasons)
    except Exception as exc:  # noqa: BLE001 - tiempo de espera del servidor, tipo geography, etc.
        report["subconjunto"]["validacion_error"] = str(exc) or type(exc).__name__
        report["subconjunto"]["nota"] = "No se pudo validar (p. ej. tiempo de espera): acota mas el 'where' o usa lotes."

    return _conclude(report, "postgis", where)


async def preflight_spatial(
    db: str, table: str, geom_column: str = "geom", where: str = "", tabla_completa: bool = False,
) -> dict[str, Any]:
    where = clean_where(where)
    db_path = spatial.resolve_db_path(db)
    safe_table = await spatial.resolve_object(db_path, table)
    safe_col = await spatial.resolve_column(db_path, safe_table, geom_column)
    q_table, q_col = spatial.quote_ident(safe_table), spatial.quote_ident(safe_col)

    est_rows = int((await spatial.query(
        db_path, f"SELECT count(*) FROM {q_table}", is_select=True, limit=1,
    ))["rows"][0][0])

    is_gpkg = spatial.is_gpkg_path(db_path)
    if gdb.is_gdb(db_path):                    # la Geodatabase trae su propio indice espacial (lo gestiona ArcGIS)
        motor, rtree_name, has_spatial, idx_rows = "geodatabase", GDB_SPATIAL_INDEX, True, []
    else:
        motor = "spatialite_gpkg" if is_gpkg else "spatialite"
        rtree_name = f"rtree_{safe_table}_{safe_col}" if is_gpkg else f"idx_{safe_table}_{safe_col}"
        has_spatial = await spatial.object_exists(db_path, rtree_name)
        idx_rows = (await spatial.query(
            db_path,
            "SELECT name, sql FROM sqlite_master WHERE type = 'index' AND tbl_name = ? AND name NOT LIKE 'sqlite_autoindex%'",
            params=(safe_table,), is_select=True, limit=100,
        ))["rows"]
    others = []
    for name, sql_text in idx_rows:
        cols = _COLS_RE.search(sql_text or "")
        others.append(f"{name} ({cols.group(1) if cols else '?'})")

    report: dict[str, Any] = {
        "motor": motor, "bd": db, "tabla": safe_table,
        "columna_geometria": safe_col, "filas_aprox_tabla": est_rows,
        "indices": {"espacial": rtree_name if has_spatial else None, "otros": others},
    }
    if not where and not tabla_completa and est_rows > SMALL_TABLE_ROWS:
        report["estado"] = "falta_filtro"
        report["mensaje"] = _gate_message(est_rows)
        return report

    src = f"SELECT {q_col} AS g FROM {q_table}"
    if where:
        src += f" WHERE ({where})"
    report["subconjunto"] = {"filtro": where or "(tabla completa)"}
    try:
        row = (await spatial.query(
            db_path,
            "SELECT count(*), sum(CASE WHEN g IS NULL THEN 1 ELSE 0 END), "
            "sum(CASE WHEN g IS NOT NULL AND ST_IsValid(g) <> 1 THEN 1 ELSE 0 END), max(ST_NPoints(g)) "
            f"FROM ({src})",
            is_select=True, limit=1,
        ))["rows"][0]
        invalidas = int(row[2] or 0)
        max_vertices = int(row[3]) if row[3] is not None else None
        report["subconjunto"].update(
            filas=int(row[0]), geometrias_nulas=int(row[1] or 0), invalidas=invalidas, max_vertices=max_vertices,
        )
        if invalidas:
            reasons = (await spatial.query(
                db_path,
                f"SELECT ST_IsValidReason(g) FROM ({src}) WHERE g IS NOT NULL AND ST_IsValid(g) <> 1",
                is_select=True, limit=MAX_REASON_SAMPLE,
            ))["rows"]
            report["subconjunto"]["motivos"] = summarize_reasons(r[0] for r in reasons)
    except Exception as exc:  # noqa: BLE001 - sin mod_spatialite, tiempo de espera, etc.
        report["subconjunto"]["validacion_error"] = str(exc) or type(exc).__name__
        report["subconjunto"]["nota"] = (
            "No se pudo validar (sin mod_spatialite o tiempo de espera): acota mas el 'where'."
        )

    return _conclude(report, "spatialite", where)


async def run(args: dict[str, Any]) -> dict[str, Any]:
    """Despacha segun el destino: `conn` (PostGIS/Supabase) o `db` (SpatiaLite/GeoPackage)."""
    conn, db = args.get("conn"), args.get("db")
    if bool(conn) == bool(db):
        raise ValueError("indica exactamente uno: 'conn' (conexion PostGIS) o 'db' (SpatiaLite/GeoPackage).")
    if not args.get("table"):
        raise ValueError("falta 'table'.")
    common = {
        "table": args["table"], "geom_column": args.get("geom_column") or "geom",
        "where": args.get("where") or "", "tabla_completa": bool(args.get("tabla_completa")),
    }
    if conn:
        return await preflight_postgis(conn, schema=args.get("schema") or "public", **common)
    return await preflight_spatial(db, **common)
