# ==============================================================================
# SCRIPT_ID: gateway_gdb
# DESCRIPTION: File Geodatabase de ESRI (una CARPETA .gdb) como base espacial de SOLO LECTURA, leida DIRECTAMENTE con
#   GDAL (controlador OpenFileGDB, via pyogrio): sin copias en el perfil. Las consultas usan el dialecto SQLite de
#   GDAL, que trae las funciones de SpatiaLite (ST_Area, ST_IsValid, ST_Intersects...). Una .gdb no se puede adjuntar
#   (ATTACH) a otra base ni escribir: para eso se migra la capa a un GeoPackage (db_migrate).
# INPUTS: {"path": "str ruta a la carpeta .gdb"}
# OUTPUTS: {"rows": "filas de la consulta", "layers": "capas, columnas y extension"}
# DEPENDENCIES: [pyogrio]
# EPSG_TARGET: el de cada capa
# ==============================================================================
from __future__ import annotations

import datetime as _dt
import math
import os
from pathlib import Path
from typing import Any, Iterator

SQL_DIALECT = "SQLITE"                 # dialecto de GDAL con las funciones de SpatiaLite
RESULT_GEOMETRY = "geometry"           # nombre que GDAL da a la geometria de un resultado SQL
READ_ONLY_MESSAGE = ("Esta base es una Geodatabase (.gdb): en AtlasGeo es de SOLO LECTURA. Para modificar datos o "
                     "cruzarla con otra base, migra la capa a un GeoPackage (db_migrate) y trabaja ahi.")
_DTYPE_SQL = (("bool", "BOOLEAN"), ("int", "INTEGER"), ("uint", "INTEGER"), ("float", "REAL"), ("datetime", "DATETIME"))


def is_gdb(path: Any) -> bool:
    """¿Es una carpeta .gdb? (no comprueba su contenido: eso lo hace `validate_gdb`)."""
    try:
        p = Path(str(path))
        return p.suffix.lower() == ".gdb" and p.is_dir()
    except (OSError, ValueError):
        return False


def validate_gdb(path: str | Path) -> str:
    """Comprueba que la carpeta sea una File Geodatabase real (marcador `gdb` o tablas .gdbtable). Devuelve la ruta."""
    p = Path(path)
    if not p.is_dir() or p.suffix.lower() != ".gdb":
        raise ValueError(f"Geodatabase no encontrada: {p} (debe ser la CARPETA que termina en .gdb)")
    try:
        names = os.listdir(p)
    except OSError as exc:
        raise ValueError(f"no se pudo leer la Geodatabase {p}: {exc}") from exc
    if "gdb" not in names and not any(n.lower().endswith(".gdbtable") for n in names):
        raise ValueError(f"{p.name} no parece una File Geodatabase de ESRI (faltan las tablas .gdbtable).")
    return str(p)


# ------------------------------------------------------------------------------------------------ metadatos

def _layers(path: str | Path) -> list[tuple[str, str | None]]:
    import pyogrio

    try:
        return [(str(name), gtype) for name, gtype in pyogrio.list_layers(str(path)).tolist()]
    except Exception as exc:  # noqa: BLE001 - GDAL lanza varios tipos segun el fallo
        raise ValueError(f"no se pudo leer la Geodatabase {Path(path).name}: {exc}") from exc


def _info(path: str | Path, layer: str, *, bounds: bool = False) -> dict[str, Any]:
    import pyogrio

    return pyogrio.read_info(str(path), layer=layer, force_total_bounds=bounds)


def _epsg(crs: Any) -> int:
    text = str(crs or "")
    return int(text.split(":", 1)[1]) if text.upper().startswith("EPSG:") and text.split(":", 1)[1].isdigit() else 0


def _sql_type(dtype: Any) -> str:
    name = str(dtype).lower()
    return next((sql for prefix, sql in _DTYPE_SQL if name.startswith(prefix)), "TEXT")


def list_tables(path: str | Path) -> list[str]:
    return [name for name, _gtype in _layers(path)]


def list_layers(path: str | Path) -> list[dict[str, Any]]:
    """Capas con geometria, en el mismo formato que las de SpatiaLite/GeoPackage."""
    out = []
    for name, gtype in _layers(path):
        if not gtype:
            continue
        info = _info(path, name)
        out.append({"table": name, "geometry_column": info.get("geometry_name") or RESULT_GEOMETRY,
                    "type": gtype, "srid": _epsg(info.get("crs"))})
    return out


def resolve_layer(path: str | Path, name: str) -> str:
    """Nombre REAL de una capa o tabla (acepta otra grafia de mayusculas); exige que exista."""
    names = list_tables(path)
    if name in names:
        return name
    hit = next((n for n in names if isinstance(name, str) and n.lower() == name.lower()), None)
    if hit is None:
        raise ValueError(f"la capa o tabla {name!r} no existe en la Geodatabase.")
    return hit


def table_schema(path: str | Path, table: str) -> list[dict[str, Any]]:
    real = resolve_layer(path, table)
    info = _info(path, real)
    cols = [{"cid": i, "name": str(f), "type": _sql_type(t), "notnull": 0, "pk": 0}
            for i, (f, t) in enumerate(zip(info["fields"], info["dtypes"]))]
    if info.get("geometry_type"):
        cols.append({"cid": len(cols), "name": info.get("geometry_name") or RESULT_GEOMETRY,
                     "type": str(info["geometry_type"]).upper(), "notnull": 0, "pk": 0})
    return cols


def resolve_column(path: str | Path, table: str, column: str) -> str:
    names = [c["name"] for c in table_schema(path, table)]
    if column in names:
        return column
    hit = next((n for n in names if isinstance(column, str) and n.lower() == column.lower()), None)
    if hit is None:
        raise ValueError(f"la columna {column!r} no existe en '{table}' (columnas: {', '.join(names[:30])}).")
    return hit


def layer_extent(path: str | Path, table: str) -> dict[str, Any]:
    real = resolve_layer(path, table)
    info = _info(path, real, bounds=True)
    box = info.get("total_bounds")
    if not box or any(v is None or (isinstance(v, float) and math.isnan(v)) for v in box):
        raise ValueError(f"'{real}' no tiene geometrias (capa vacia o tabla sin geometria).")
    minx, miny, maxx, maxy = (float(v) for v in box)
    wkt = f"POLYGON(({minx} {miny}, {maxx} {miny}, {maxx} {maxy}, {minx} {maxy}, {minx} {miny}))"
    return {"table": real, "geometry_column": info.get("geometry_name") or RESULT_GEOMETRY, "wkt": wkt,
            "bbox": [minx, miny, maxx, maxy], "source": "gdal"}


# ------------------------------------------------------------------------------------------------ consultas

def _plain(value: Any) -> Any:
    """Valor de pandas/numpy -> tipo de Python serializable (NaN/NaT -> None, fechas en ISO)."""
    if value is None:
        return None
    if hasattr(value, "item") and not isinstance(value, (bytes, str)):
        value = value.item()
    if isinstance(value, float) and math.isnan(value):
        return None
    if isinstance(value, (_dt.datetime, _dt.date)):
        return value.isoformat()
    if type(value).__name__ == "NaTType":
        return None
    return value


def _read_sql(path: str | Path, sql: str) -> Any:
    import pyogrio

    return pyogrio.read_dataframe(str(path), sql=sql, sql_dialect=SQL_DIALECT)


def query(path: str | Path, sql: str, params: tuple = (), limit: int = 20) -> dict[str, Any]:
    """Una consulta de LECTURA ya validada (sql_guard) sobre la .gdb. La geometria vuelve como WKT."""
    if params:
        raise ValueError("una Geodatabase no admite parametros '?': escribe los valores en el SQL.")
    if sql.lstrip()[:6].upper() == "PRAGMA":
        raise ValueError("PRAGMA no aplica a una Geodatabase: usa spatial_db_schema para ver capas y columnas.")
    df = _read_sql(path, f"SELECT * FROM ({sql}) LIMIT {int(limit) + 1}")
    columns = [str(c) for c in df.columns]
    geom = getattr(df, "geometry", None) if RESULT_GEOMETRY in columns else None
    rows = []
    for i, record in enumerate(df.itertuples(index=False, name=None)):
        row = [_plain(v) for v in record]
        if geom is not None:
            shape = geom.iloc[i]
            row[columns.index(RESULT_GEOMETRY)] = shape.wkt if shape is not None else None
        rows.append(row)
    return {"columns": columns, "rows": rows[:limit], "truncated": len(rows) > limit}


def count(path: str | Path, table: str, where: str | None = None) -> int:
    sql = f'SELECT count(*) AS n FROM "{resolve_layer(path, table)}"' + (f" WHERE ({where})" if where else "")
    return int(_read_sql(path, sql)["n"].iloc[0])


def iter_rows(path: str | Path, table: str, columns: list[str], geometry: str | None, where: str | None,
              batch: int, limit: int | None) -> Iterator[list[tuple[Any, ...]]]:
    """Filas por lotes: atributos en el orden de `columns` y, si hay `geometry`, su WKB al final."""
    import shapely

    real = resolve_layer(path, table)
    select = ", ".join(f'"{c}"' for c in columns + ([geometry] if geometry else []))
    base = f'SELECT {select} FROM "{real}"' + (f" WHERE ({where})" if where else "")
    done = 0
    while limit is None or done < limit:
        size = batch if limit is None else min(batch, limit - done)
        df = _read_sql(path, f"{base} LIMIT {size} OFFSET {done}")
        if not len(df):
            return
        wkb = shapely.to_wkb(df.geometry.values) if geometry else None
        out = []
        for i, record in enumerate(df[columns].itertuples(index=False, name=None)):
            values = tuple(_plain(v) for v in record)
            out.append(values + ((wkb[i],) if wkb is not None else ()))
        yield out
        done += len(df)
        if len(df) < size:
            return


__all__ = ["is_gdb", "validate_gdb", "list_tables", "list_layers", "resolve_layer", "table_schema", "resolve_column",
           "layer_extent", "query", "count", "iter_rows", "READ_ONLY_MESSAGE"]
