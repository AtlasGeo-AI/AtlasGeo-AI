"""Logica de gee_validate_output."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

from atlasgeo_ai.builtin_mcps.gee.engine.logger import log
from atlasgeo_ai.builtin_mcps.gee.engine.regions import _resolve_region
from atlasgeo_ai.builtin_mcps.gee.engine.settings import MAX_VALIDATE_PX, OUTSIDE_PCT_MAX, VALID_PCT_MIN, ZERO_PCT_MAX


def _grow(mask: Any, n: int = 1) -> Any:
    """Dilata una mascara booleana `n` pixeles (8 vecinos), sin scipy."""
    import numpy as np

    out = mask.copy()
    for _ in range(n):
        p = np.pad(out, 1)
        out = np.zeros_like(out)
        for dy in (0, 1, 2):
            for dx in (0, 1, 2):
                out |= p[dy : dy + mask.shape[0], dx : dx + mask.shape[1]]
    return out


VECTOR_SUFFIXES = (".geojson", ".json", ".gpkg", ".shp", ".zip", ".kml", ".csv")


def _read_vector(pth: Path) -> Any:
    """GeoDataFrame del vector exportado. GEE entrega el shapefile como .zip y el CSV con la geometria en `.geo`."""
    import geopandas as gpd

    if pth.suffix.lower() == ".zip":
        return gpd.read_file(f"zip://{pth}")
    if pth.suffix.lower() == ".csv":
        import json

        import pandas as pd
        from shapely.geometry import shape

        df = pd.read_csv(pth)
        if ".geo" not in df.columns:              # exportado sin geometria: solo atributos
            return gpd.GeoDataFrame(df)
        geoms = [shape(json.loads(g)) if isinstance(g, str) and g.strip() else None for g in df[".geo"]]
        return gpd.GeoDataFrame(df.drop(columns=[".geo"]), geometry=geoms, crs="EPSG:4326")
    return gpd.read_file(pth)


def _validate_vector(pth: Path, aoi: dict[str, Any] | None) -> dict[str, Any]:
    """Recuento, CRS, geometrias invalidas/vacias y, con AOI, cuantos elementos caen fuera."""
    from shapely.geometry import shape

    gdf = _read_vector(pth)
    issues: list[str] = []
    try:
        geom_col = gdf.geometry.name
    except AttributeError:  # tabla sin geometria (CSV de GEE sin columna .geo)
        geom_col = None
    info: dict[str, Any] = {"path": str(pth), "size_bytes": pth.stat().st_size, "kind": "vector",
                            "features": int(len(gdf)), "columns": [c for c in gdf.columns if c != geom_col]}
    if not len(gdf):
        issues.append("El vector no tiene elementos.")
    has_geom = geom_col is not None and gdf[geom_col].notna().any()
    if not has_geom:
        issues.append("Los elementos no traen geometria (tabla de atributos sola).")
    else:
        epsg = gdf.crs.to_epsg() if gdf.crs else None
        info["crs"] = f"EPSG:{epsg}" if epsg else (gdf.crs.to_string() if gdf.crs else None)
        if gdf.crs is None:
            issues.append("El vector no declara CRS.")
        geoms = gdf.geometry
        info["geometry_types"] = sorted({str(t) for t in geoms.geom_type.dropna().unique()})
        empty = int((geoms.isna() | geoms.is_empty).sum())
        invalid = int((~geoms.dropna().is_valid).sum())
        info["empty_geometries"], info["invalid_geometries"] = empty, invalid
        info["bounds"] = [round(float(v), 6) for v in geoms.total_bounds]
        if empty:
            issues.append(f"{empty} elementos sin geometria o con geometria vacia.")
        if invalid:
            issues.append(f"{invalid} geometrias invalidas: repara con make_valid antes de cruzarlas con otras capas.")
        if aoi is not None and len(gdf):
            area = shape(aoi["geometry"])
            wgs = gdf.to_crs(4326) if gdf.crs and epsg != 4326 else gdf
            outside = int((~wgs.geometry.dropna().intersects(area)).sum())
            info["aoi"] = aoi["name"] or "bbox"
            info["outside_aoi_pct"] = round(100 * outside / max(len(wgs), 1), 2)
            if info["outside_aoi_pct"] > OUTSIDE_PCT_MAX:
                issues.append(f"{info['outside_aoi_pct']}% de los elementos caen fuera del AOI.")
    info["ok"] = not issues
    info["issues"] = issues
    return info


def _validate_impl(
    path: str,
    bbox: list[float] | None = None,
    region: str = "",
    region_filter: str = "",
) -> dict[str, Any]:
    from atlasgeo_ai.gateway.pathguard import within_workspace

    raw = str(path or "").strip()
    if not raw:
        return {"error": "Indica `path`: el GeoTIFF o vector a validar (el output_path de gee_export)."}
    pth = Path(raw)
    if not pth.is_file():
        return {"error": f"No existe el archivo: {raw}"}
    if not within_workspace(pth):
        return {"error": "El archivo debe estar dentro de un workspace registrado."}
    aoi = None
    if (region and str(region).strip()) or bbox:
        aoi, err = _resolve_region(bbox, region, region_filter)
        if err:
            return {"error": err}
    if pth.suffix.lower() in VECTOR_SUFFIXES:
        try:
            return _validate_vector(pth, aoi)
        except Exception as exc:  # noqa: BLE001
            log.error(f"[gee] gee_validate_output (vector) fallo: {exc}")
            return {"error": f"No pude leer el vector: {exc}"}
    try:
        import numpy as np
        import rasterio
        from rasterio.features import geometry_mask
        from rasterio.warp import transform_geom
    except ImportError as exc:
        return {"error": f"Falta una dependencia para validar el raster ({exc}). Instala rasterio."}
    try:
        with rasterio.open(pth) as ds:
            step = max(1, math.ceil(math.sqrt(ds.width * ds.height / MAX_VALIDATE_PX)))
            shape = (ds.count, math.ceil(ds.height / step), math.ceil(ds.width / step))
            data = ds.read(out_shape=shape, masked=True)
            transform = ds.transform * ds.transform.scale(ds.width / shape[2], ds.height / shape[1])
            epsg = ds.crs.to_epsg() if ds.crs else None
            info: dict[str, Any] = {
                "path": str(pth),
                "size_bytes": pth.stat().st_size,
                "width": ds.width,
                "height": ds.height,
                "bands": ds.count,
                "dtype": ds.dtypes[0],
                "nodata": ds.nodata,
                "crs": f"EPSG:{epsg}" if epsg else (ds.crs.to_string() if ds.crs else None),
                "pixel_size": [round(abs(ds.res[0]), 8), round(abs(ds.res[1]), 8)],
                "bounds": [round(v, 6) for v in ds.bounds],
                "sampled": step > 1,
            }
            valid = ~np.ma.getmaskarray(data).any(axis=0)
            issues: list[str] = []
            if ds.nodata is None:
                issues.append("El raster no declara nodata: los huecos se leen como datos.")
            if epsg is None:
                issues.append("El CRS no se reconoce como un EPSG.")
            inside = np.ones(valid.shape, dtype=bool)
            if aoi is not None:
                geom = aoi["geometry"]
                if ds.crs and epsg != 4326:
                    geom = transform_geom("EPSG:4326", ds.crs, geom)
                inside = geometry_mask([geom], out_shape=valid.shape, transform=transform, invert=True)
                # Un pixel de borde cae parcialmente dentro del poligono: se excluye 1 pixel de cada lado.
                core = ~_grow(~inside)
                far = ~_grow(inside)
                outside_n = int(far.sum())
                info["aoi"] = aoi["name"] or "bbox"
                info["valid_pct_inside_aoi"] = round(100 * float(valid[core].mean()), 2) if core.any() else None
                info["valid_pct_outside_aoi"] = round(100 * float(valid[far].mean()), 2) if outside_n else 0.0
                if outside_n and info["valid_pct_outside_aoi"] > OUTSIDE_PCT_MAX:
                    issues.append(
                        f"No esta recortado al AOI: {info['valid_pct_outside_aoi']}% de los pixeles fuera del poligono "
                        "tienen dato."
                    )
                if info["valid_pct_inside_aoi"] is not None and info["valid_pct_inside_aoi"] < VALID_PCT_MIN:
                    issues.append(
                        f"Solo {info['valid_pct_inside_aoi']}% del AOI tiene dato (nubes, escena que no cubre el area "
                        "o huecos)."
                    )
            else:
                info["valid_pct"] = round(100 * float(valid.mean()), 2)
            use = valid & inside
            if np.issubdtype(data.dtype, np.floating) and (ds.nodata or 0) != 0 and use.any():
                zeros = (data.filled(1) == 0).all(axis=0) & use
                zero_pct = round(100 * float(zeros.sum()) / float(use.sum()), 2)
                info["exact_zero_pct"] = zero_pct
                if zero_pct > ZERO_PCT_MAX:
                    issues.append(
                        f"{zero_pct}% de los pixeles valen exactamente 0: pueden ser pixeles enmascarados escritos "
                        "como 0 en vez de nodata."
                    )
            info["stats"] = [
                {
                    "band": i + 1,
                    "min": round(float(data[i][use].min()), 4),
                    "max": round(float(data[i][use].max()), 4),
                    "mean": round(float(data[i][use].mean()), 4),
                }
                if use.any()
                else {"band": i + 1, "min": None, "max": None, "mean": None}
                for i in range(ds.count)
            ]
    except Exception as exc:  # noqa: BLE001
        log.error(f"[gee] gee_validate_output fallo: {exc}")
        return {"error": f"No pude leer el raster: {exc}"}
    info["ok"] = not issues
    info["issues"] = issues
    return info
