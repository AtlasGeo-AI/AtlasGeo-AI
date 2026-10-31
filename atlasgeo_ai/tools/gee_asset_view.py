# ==============================================================================
# SCRIPT_ID: tools_gee_asset_view
# DESCRIPTION: Datos para VER un asset de Earth Engine en el mapa de la WebUI: una tabla se devuelve como
#   GeoJSON (limitada y simplificada) y una imagen/coleccion como URL de teselas de Google con un estiramiento
#   de contraste calculado. Solo lectura: no modifica ni descarga el asset.
# INPUTS: {"asset_id": "str ID completo del asset"}
# OUTPUTS: {"kind": "vector|raster", "geojson": "dict", "tile_url": "str", "bbox": "[w,s,e,n]"}
# DEPENDENCIES: [earthengine-api]
# EPSG_TARGET: EPSG:4326
# ==============================================================================

from __future__ import annotations

from typing import Any

MAX_FEATURES = 2000
SIMPLIFY_M = 30                 # tolerancia al simplificar geometrias para dibujarlas rapido
MAX_VERTICES = 400_000          # tope de vertices enviados al navegador


def _bounds(geom_info: dict[str, Any]) -> list[float] | None:
    xs: list[float] = []
    ys: list[float] = []

    def walk(c: Any) -> None:
        if c and isinstance(c[0], (int, float)):
            xs.append(c[0]); ys.append(c[1])
        else:
            for k in c or []:
                walk(k)

    walk(geom_info.get("coordinates"))
    return [min(xs), min(ys), max(xs), max(ys)] if xs else None


def _vis_for(ee: Any, img: Any, bands: list[str], box: list[float] | None) -> dict[str, Any]:
    """Un solo canal -> gris estirado (p2-p98); tres o mas -> los tres primeros como color."""
    use = bands[:3] if len(bands) >= 3 else bands[:1]
    sel = img.select(use)
    w, s_, e, n = box or (-180, -85, 180, 85)
    region = ee.Geometry.Rectangle([w, max(s_, -85), e, min(n, 85)], None, False)   # planar: tambien vale para imagenes globales
    scale = max(1000, int(max(e - w, n - s_) * 111_000 / 300))                       # ~300 muestras por lado
    try:
        st = sel.reduceRegion(reducer=ee.Reducer.percentile([2, 98]), geometry=region,
                              scale=scale, bestEffort=True, maxPixels=10_000_000).getInfo() or {}
        lo = [v for k, v in st.items() if k.endswith("_p2") and v is not None]
        hi = [v for k, v in st.items() if k.endswith("_p98") and v is not None]
        vmin, vmax = (min(lo), max(hi)) if lo and hi and max(hi) > min(lo) else (0, 1)
    except Exception:  # noqa: BLE001 - sin estadisticas se dibuja con el rango por defecto
        vmin, vmax = 0, 1
    return {"bands": use, "min": vmin, "max": vmax}


def preview_asset(ee: Any, asset_id: str) -> dict[str, Any]:
    try:
        info = ee.data.getAsset(asset_id)
        t = str(info.get("type") or "").upper()
        if t == "TABLE":
            fc = ee.FeatureCollection(asset_id)
            total = int(fc.size().getInfo())
            part = fc.limit(MAX_FEATURES).map(lambda f: f.simplify(SIMPLIFY_M))
            gj = part.getInfo()
            verts = len(str(gj))
            if verts > MAX_VERTICES * 12:
                return {"error": "el vector es demasiado pesado para dibujarlo en el mapa"}
            box = fc.geometry().bounds(maxError=100).getInfo()
            return {"kind": "vector", "asset_id": asset_id, "geojson": gj, "count": total,
                    "shown": len(gj.get("features") or []), "truncated": total > MAX_FEATURES,
                    "bbox": _bounds(box)}
        if t in ("IMAGE", "IMAGE_COLLECTION"):
            img = ee.Image(asset_id) if t == "IMAGE" else ee.ImageCollection(asset_id).mosaic()
            bands = list(img.bandNames().getInfo() or [])
            if not bands:
                return {"error": "la imagen no tiene bandas"}
            geom = img.geometry() if t == "IMAGE" else ee.ImageCollection(asset_id).geometry()
            box = _bounds(geom.bounds(maxError=100).getInfo())
            vis = _vis_for(ee, img, bands, box)
            mid = img.select(vis["bands"]).getMapId({"bands": vis["bands"], "min": vis["min"], "max": vis["max"]})
            return {"kind": "raster", "asset_id": asset_id, "tile_url": mid["tile_fetcher"].url_format,
                    "bands": bands, "vis": vis, "bbox": box}
        return {"error": f"los assets de tipo {t or 'desconocido'} no se pueden dibujar en el mapa"}
    except Exception as exc:  # noqa: BLE001
        return {"error": str(exc)[:300]}
