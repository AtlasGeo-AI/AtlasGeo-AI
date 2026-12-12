# ==============================================================================
# SCRIPT_ID: layer_extract
# DESCRIPTION: Extrae un SUBCONJUNTO de una tabla de una base espacial registrada (SpatiaLite/GeoPackage local o
#   PostGIS/Supabase remota) a un GeoPackage del workspace: filtro por atributo (WHERE) y/o espacial (las entidades
#   que intersectan otra capa, p. ej. un AOI), reproyectado al UTM del workspace. La base es de solo lectura.
#   Lo usan la tool del gateway `db_extract_layer`, la CLI (`spatialite extract` / `postgis extract`) y las entradas
#   de receta de tipo capa.
# INPUTS: {"source": "spatial_db|postgis", "name": "str base registrada", "table": "str", "where": "str",
#          "intersects": "str ruta de una capa", "workspace": "dict {name, path, epsg}"}
# OUTPUTS: {"path": "str GeoPackage en el workspace", "features": "int", "epsg": "int"}
# DEPENDENCIES: [pyogrio, geopandas, shapely, gateway.spatial, gateway.postgis]
# EPSG_TARGET: UTM del workspace (si lo tiene)
# ==============================================================================

from __future__ import annotations

import asyncio
import json
import re
import warnings
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

SOURCES = ("spatial_db", "postgis")
FILE_SOURCE = "file"          # solo vista previa: un archivo vectorial de un workspace (name = su ruta)
OUTPUT_DIR = "outputs"
PREVIEW_LIMIT = 5000          # entidades que se mandan a un mapa web como maximo (el resto se omite y se avisa)


class ExtractError(RuntimeError):
    """No se pudo extraer el subconjunto (el mensaje va al usuario)."""


def safe_name(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]+", "_", str(name)).strip("_") or "capa"


def _quote_ident(name: str) -> str:
    return '"' + str(name).replace('"', '""') + '"'


def _mask(intersects: str) -> Any:
    """Capa con la que deben intersectar las entidades (None si no hay filtro espacial)."""
    if not str(intersects or "").strip():
        return None
    import geopandas as gpd

    path = Path(intersects)
    if not path.exists():
        raise ExtractError(f"La capa del filtro espacial no existe: {intersects}")
    mask = gpd.read_file(path)
    if mask.empty or mask.crs is None:
        raise ExtractError(f"La capa del filtro espacial esta vacia o no tiene CRS: {intersects}")
    return mask


def _apply_mask(gdf: Any, mask: Any) -> Any:
    if mask is None or gdf.empty:
        return gdf
    area = mask.to_crs(gdf.crs).union_all() if gdf.crs is not None else mask.union_all()
    return gdf[gdf.intersects(area)]


# GDAL lee las geometrias con medida (M) sin ella y lo avisa en cada lectura: no cambia el resultado (X, Y, Z).
MEASURED_WARNING = "Measured (M) geometry types are not supported"


@contextmanager
def quiet_measured() -> Iterator[None]:
    """Silencia solo el aviso de geometrias M de pyogrio (el resto de avisos sigue saliendo)."""
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", message=re.escape(MEASURED_WARNING))
        yield


def _read_path(path: str, table: str | None, where: str | None, mask: Any, limit: int | None, label: str) -> Any:
    """Capa de un archivo o base de archivo (GeoPackage, SpatiaLite, shapefile...); `table` None = su unica capa."""
    import pyogrio

    bbox = None
    try:
        with quiet_measured():
            if mask is not None:
                info = pyogrio.read_info(path, layer=table)
                bbox = tuple(mask.to_crs(info["crs"]).total_bounds) if info.get("crs") else None
            return pyogrio.read_dataframe(path, layer=table, where=where, bbox=bbox, max_features=limit)
    except Exception as exc:  # noqa: BLE001 - tabla o filtro invalido
        raise ExtractError(f"no se pudo leer '{table or Path(path).name}' de '{label}': {exc}") from exc


def _read_spatial_db(name: str, table: str, where: str | None, mask: Any, limit: int | None = None) -> Any:
    from atlasgeo_ai.gateway import spatial

    try:
        db_path = spatial.resolve_db_path(name)
    except (KeyError, ValueError, OSError) as exc:
        raise ExtractError(f"base '{name}': {exc}") from exc
    return _read_path(db_path, table, where, mask, limit, name)


async def _read_postgis(conn: str, schema: str, table: str, where: str | None, mask: Any,
                        limit: int | None = None) -> Any:
    import geopandas as gpd
    import pandas as pd
    from shapely import wkb

    from atlasgeo_ai.executor.sql_guard import validate_read
    from atlasgeo_ai.gateway import postgis

    layers = await postgis.list_layers(conn, schema)
    layer = next((r for r in layers if r["table"] == table), None)
    if layer is None:
        raise ExtractError(f"'{schema}.{table}' no es una capa con geometria en la conexion '{conn}'.")
    geom, srid = layer["geometry_column"], layer.get("srid")
    conds = [f"({where})"] if where else []
    if mask is not None and srid:
        minx, miny, maxx, maxy = mask.to_crs(epsg=int(srid)).total_bounds
        conds.append(f"t.{_quote_ident(geom)} && ST_MakeEnvelope({minx}, {miny}, {maxx}, {maxy}, {int(srid)})")
    src = f"{_quote_ident(schema)}.{_quote_ident(table)} AS t" + (" WHERE " + " AND ".join(conds) if conds else "")
    total = None if limit else await postgis.execute(
        conn, validate_read(f"SELECT count(*) FROM {src}", "postgres"), fetch_mode="val")
    geom_lit = "'" + geom.replace("'", "''") + "'"
    sql = validate_read(f"SELECT ST_AsBinary(t.{_quote_ident(geom)}) AS __atlas_wkb, "
                        f"(to_jsonb(t) - {geom_lit}) AS __atlas_attrs FROM {src}"
                        + (f" LIMIT {int(limit)}" if limit else ""), "postgres")
    rows = await postgis.execute(conn, sql, fetch_mode="all")
    if total is not None and len(rows) < int(total or 0):
        raise ExtractError(f"El subconjunto de '{table}' es demasiado grande ({total} filas): afina el filtro.")
    attrs = [json.loads(r["__atlas_attrs"]) if isinstance(r["__atlas_attrs"], str) else dict(r["__atlas_attrs"] or {})
             for r in rows]
    geoms = [wkb.loads(bytes(r["__atlas_wkb"])) if r["__atlas_wkb"] is not None else None for r in rows]
    return gpd.GeoDataFrame(pd.DataFrame(attrs), geometry=geoms, crs=f"EPSG:{srid}" if srid else None)


def _write(gdf: Any, dst: Path, epsg: int | None, origin: str, where: str | None, replace: bool) -> dict[str, Any]:
    if gdf.empty:
        raise ExtractError(f"El filtro no devolvio ninguna entidad en {origin}" + (f" ({where})." if where else "."))
    if dst.exists() and not replace:
        raise ExtractError(f"{dst.name} ya existe en {dst.parent}: confirma con el usuario y repite con replace=true "
                           "para reemplazarlo, o elige otro nombre de salida.")
    if epsg and gdf.crs is not None and gdf.crs.to_epsg() != epsg:
        gdf = gdf.to_crs(epsg=epsg)
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        dst.unlink()
    gdf.to_file(dst, driver="GPKG")
    return {"path": str(dst), "features": int(len(gdf)), "source": origin, "where": where,
            "epsg": gdf.crs.to_epsg() if gdf.crs is not None else None}


def _bbox_mask(bbox: list[float] | None) -> Any:
    """[oeste, sur, este, norte] en WGS84 -> mascara para leer solo lo visible (None = sin filtro espacial)."""
    if not bbox:
        return None
    import geopandas as gpd
    from shapely.geometry import box

    west, south, east, north = (float(v) for v in bbox)
    return gpd.GeoDataFrame(geometry=[box(west, south, east, north)], crs="EPSG:4326")


async def preview(source: str, name: str, table: str, *, schema: str = "public", where: str = "",
                  bbox: list[float] | None = None, limit: int = PREVIEW_LIMIT) -> dict[str, Any]:
    """GeoJSON WGS84 de una tabla para verla en un mapa, sin escribir nada: hasta `limit` entidades filtradas por
    `where` y por el `bbox` visible. `truncated` avisa que habia mas. Con source='file', `name` es la ruta de un
    archivo vectorial (quien llama comprueba que este permitido) y `table` su capa (vacia = la unica)."""
    if source not in (*SOURCES, FILE_SOURCE):
        raise ExtractError(f"origen desconocido '{source}' (usa {', '.join((*SOURCES, FILE_SOURCE))}).")
    if not str(name or "").strip() or (source != FILE_SOURCE and not str(table or "").strip()):
        raise ExtractError("Indica la base de datos y la tabla.")
    clause = str(where or "").strip() or None
    mask = _bbox_mask(bbox)
    if source == FILE_SOURCE:
        gdf = await asyncio.to_thread(_read_path, name, table or None, clause, mask, limit + 1, Path(name).name)
    elif source == "spatial_db":
        gdf = await asyncio.to_thread(_read_spatial_db, name, table, clause, mask, limit + 1)
    else:
        gdf = await _read_postgis(name, schema or "public", table, clause, mask, limit + 1)
    truncated = len(gdf) > limit
    gdf = gdf.iloc[:limit]
    if gdf.crs is not None and gdf.crs.to_epsg() != 4326:
        gdf = await asyncio.to_thread(gdf.to_crs, epsg=4326)
    geojson = json.loads(gdf.to_json(default=str)) if not gdf.empty else {"type": "FeatureCollection", "features": []}
    return {"geojson": geojson, "features": int(len(gdf)), "truncated": truncated, "limit": limit,
            "crs_known": gdf.crs is not None, "table": table or Path(name).stem}


async def extract(source: str, name: str, table: str, workspace: dict[str, Any], *, schema: str = "public",
                  where: str = "", intersects: str = "", output: str | Path = "",
                  replace: bool = False) -> dict[str, Any]:
    """Subconjunto de `table` -> GeoPackage. `output` vacio = `<workspace>/outputs/<tabla>.gpkg`.

    Un GeoPackage que ya existe solo se reemplaza con `replace=True` (el usuario lo confirma): una segunda extraccion
    con otro filtro no debe borrar en silencio la anterior."""
    if source not in SOURCES:
        raise ExtractError(f"origen desconocido '{source}' (usa {' o '.join(SOURCES)}).")
    if not str(name or "").strip() or not str(table or "").strip():
        raise ExtractError("Indica la base de datos y la tabla.")
    clause = str(where or "").strip() or None
    dst = Path(output) if output else Path(workspace["path"]) / OUTPUT_DIR / f"{safe_name(table)}.gpkg"
    if dst.suffix.lower() != ".gpkg":
        dst = dst.with_suffix(".gpkg")
    epsg = int(workspace["epsg"]) if workspace.get("epsg") else None
    mask = await asyncio.to_thread(_mask, intersects)
    if source == "spatial_db":
        gdf = await asyncio.to_thread(_read_spatial_db, name, table, clause, mask)
        origin = f"{name}.{table}"
    else:
        gdf = await _read_postgis(name, schema or "public", table, clause, mask)
        origin = f"{name}:{schema or 'public'}.{table}"
    gdf = await asyncio.to_thread(_apply_mask, gdf, mask)
    res = await asyncio.to_thread(_write, gdf, dst, epsg, origin, clause, replace)
    if intersects:
        res["intersects"] = str(intersects)
    return {**res, "table": table, "workspace": workspace.get("name")}
