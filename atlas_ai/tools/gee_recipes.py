# ==============================================================================
# SCRIPT_ID: tools_gee_recipes
# DESCRIPTION: Parte pura (sin Earth Engine ni red) del flujo GEE de Atlas: sensores e indices,
#   carga de una region poligonal desde un archivo del usuario (GeoJSON/SHP/GPKG/KML, con filtro
#   por atributo), generacion del codigo equivalente (JavaScript del Code Editor y Python) y
#   "recetas": cada analisis se guarda en ~/.atlasai/gee/recipes para reutilizarlo otro dia sin
#   volver a programarlo.
# INPUTS: {"spec": "dict del analisis", "source": "ruta o GeoJSON de la region"}
# OUTPUTS: {"region": "geometria WGS84 + bbox + resumen", "js/py": "codigo", "recipe": "ruta"}
# DEPENDENCIES: [shapely, geopandas (lectura de vectores)]
# EPSG_TARGET: EPSG:4326
# ==============================================================================

from __future__ import annotations

import json
import re
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any

from atlas_ai.paths import user_home

# ------------------------------------------------------------------------------
# Sensores e indices
# ------------------------------------------------------------------------------

# `bands`: nombre semantico -> banda real. `scale`/`offset`: DN -> reflectancia.
PRESETS: dict[str, dict[str, Any]] = {
    "sentinel2": {
        "id": "COPERNICUS/S2_SR_HARMONIZED", "kind": "optical", "cloud_prop": "CLOUDY_PIXEL_PERCENTAGE",
        "mask": "s2", "scale": 0.0001, "offset": 0.0, "res": 10,
        "bands": {"blue": "B2", "green": "B3", "red": "B4", "rededge": "B5", "nir": "B8", "swir": "B11", "swir2": "B12"},
        "note": "Reflectancia de superficie 2A (armonizada: el offset 2022 ya esta corregido).",
    },
    "landsat9": {
        "id": "LANDSAT/LC09/C02/T1_L2", "kind": "optical", "cloud_prop": "CLOUD_COVER", "mask": "landsat",
        "scale": 0.0000275, "offset": -0.2, "res": 30,
        "bands": {"blue": "SR_B2", "green": "SR_B3", "red": "SR_B4", "nir": "SR_B5", "swir": "SR_B6", "swir2": "SR_B7"},
        "note": "Landsat 9 Coleccion 2 nivel 2 (reflectancia de superficie).",
    },
    "landsat8": {
        "id": "LANDSAT/LC08/C02/T1_L2", "kind": "optical", "cloud_prop": "CLOUD_COVER", "mask": "landsat",
        "scale": 0.0000275, "offset": -0.2, "res": 30,
        "bands": {"blue": "SR_B2", "green": "SR_B3", "red": "SR_B4", "nir": "SR_B5", "swir": "SR_B6", "swir2": "SR_B7"},
        "note": "Landsat 8 Coleccion 2 nivel 2 (reflectancia de superficie).",
    },
    "modis-vi": {
        "id": "MODIS/061/MOD13Q1", "kind": "vi", "cloud_prop": None, "mask": None,
        "scale": 0.0001, "offset": 0.0, "res": 250,
        "bands": {"ndvi": "NDVI", "evi": "EVI"},
        "note": "MODIS Terra indices de vegetacion cada 16 dias a 250 m.",
    },
    "sentinel1": {
        "id": "COPERNICUS/S1_GRD", "kind": "radar", "cloud_prop": None, "mask": None,
        "scale": 1.0, "offset": 0.0, "res": 10,
        "bands": {"vv": "VV", "vh": "VH"},
        "note": "Radar Sentinel-1 GRD en dB; no depende de nubes.",
    },
}

# indice -> bandas necesarias (la formula esta en el servidor y en el generador de codigo).
INDICES: dict[str, tuple[str, ...]] = {
    "ndvi": ("nir", "red"), "ndwi": ("green", "nir"), "mndwi": ("green", "swir"), "ndmi": ("nir", "swir"),
    "nbr": ("nir", "swir2"), "savi": ("nir", "red"), "evi": ("nir", "red", "blue"),
}

_GREEN = ["#d73027", "#fc8d59", "#fee08b", "#d9ef8b", "#91cf60", "#1a9850"]
_WATER = ["#8c510a", "#d8b365", "#f6e8c3", "#c7eae5", "#5ab4ac", "#01665e"]

ASSET_PREFIX = "asset:"


def custom_preset(asset_id: str) -> dict[str, Any]:
    """Imagen o coleccion propia del usuario en GEE (sensor=`asset:<id>`)."""
    return {"id": asset_id, "kind": "custom", "cloud_prop": None, "mask": None, "scale": 1.0, "offset": 0.0,
            "res": 30, "bands": {}, "note": "Asset propio de Earth Engine."}


def default_vis(sensor: str, index: str, bands: list[str]) -> dict[str, Any]:
    """Parametros de visualizacion razonables segun el producto."""
    if index in ("ndvi", "savi", "evi"):
        return {"bands": [index], "min": -0.2, "max": 0.9, "palette": _GREEN}
    if index in ("ndwi", "mndwi", "ndmi"):
        return {"bands": [index], "min": -0.5, "max": 0.8, "palette": _WATER}
    if index == "nbr":
        return {"bands": [index], "min": -0.5, "max": 1.0, "palette": _GREEN}
    p = PRESETS.get(sensor, {})
    if p.get("kind") == "radar":
        return {"bands": bands[:1] or ["vv"], "min": -25, "max": 0}
    if p.get("kind") == "vi":
        return {"bands": bands[:1] or ["ndvi"], "min": 0, "max": 0.9, "palette": _GREEN}
    if {"red", "green", "blue"} <= set(bands):
        return {"bands": ["red", "green", "blue"], "min": 0, "max": 0.3}
    return {"bands": bands[:1], "min": 0, "max": 0.5}


# ------------------------------------------------------------------------------
# Region poligonal
# ------------------------------------------------------------------------------

def bbox_geometry(bbox: list[float]) -> dict[str, Any]:
    x0, y0, x1, y1 = (float(v) for v in bbox)
    return {"type": "Polygon", "coordinates": [[[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]]}


def regions_dir() -> Path:
    return user_home() / "gee" / "regions"


def _count_vertices(geom: Any) -> int:
    polys = list(geom.geoms) if geom.geom_type == "MultiPolygon" else [geom]
    return sum(len(p.exterior.coords) + sum(len(i.coords) for i in p.interiors) for p in polys)


def _read_frame(path: Path) -> Any:
    import geopandas as gpd

    p = path
    if p.suffix.lower() == ".zip":
        with zipfile.ZipFile(p) as zf:
            if not any(n.lower().endswith((".shp", ".gpkg", ".geojson", ".json", ".kml")) for n in zf.namelist()):
                raise ValueError("el .zip no contiene un shapefile, GeoPackage, GeoJSON ni KML")
        return gpd.read_file(f"zip://{p}")
    return gpd.read_file(p)


def load_region(source: str, name_filter: str = "", *, max_vertices: int = 3000) -> dict[str, Any]:
    """Region poligonal desde un archivo (o un GeoJSON en texto), en WGS84, unida y simplificada.

    `name_filter`: texto que debe aparecer en algun atributo (p. ej. "Chontabamba") para quedarse solo con
    esos poligonos. Devuelve {geometry, bbox, name, features, vertices, simplified, area_km2, columns}."""
    from shapely.geometry import mapping, shape
    from shapely.ops import unary_union

    src = (source or "").strip()
    if not src:
        raise ValueError("indica la region: ruta de un archivo de poligonos o un GeoJSON")
    if src.startswith("{"):
        data = json.loads(src)
        feats = data.get("features") if data.get("type") == "FeatureCollection" else [data]
        geoms = [shape(f["geometry"] if f.get("type") == "Feature" else f) for f in feats]
        props = [(f.get("properties") or {}) if f.get("type") == "Feature" else {} for f in feats]
        name = "region"
        columns: list[str] = sorted({k for p in props for k in p})
    else:
        path = Path(src).expanduser()
        if not path.is_file():
            raise ValueError(f"no existe el archivo de region: {path}")
        gdf = _read_frame(path)
        if gdf.empty:
            raise ValueError("el archivo no contiene geometrias")
        if gdf.crs is None:
            raise ValueError("el archivo no declara sistema de referencia (CRS); asignale uno antes de usarlo")
        gdf = gdf.to_crs(4326)
        columns = [c for c in gdf.columns if c != "geometry"]
        if name_filter:
            needle = name_filter.strip().lower()
            from pandas.api.types import is_object_dtype, is_string_dtype

            text_cols = [c for c in columns if is_string_dtype(gdf[c]) or is_object_dtype(gdf[c])]
            mask = None
            for c in text_cols:
                m = gdf[c].astype(str).str.lower().str.contains(needle, regex=False)
                mask = m if mask is None else (mask | m)
            if mask is None or not bool(mask.any()):
                sample = sorted({str(v) for c in text_cols[:3] for v in gdf[c].dropna().head(8)})[:12]
                raise ValueError(f"ningun poligono contiene '{name_filter}'. Ejemplos de valores: {sample}")
            gdf = gdf[mask]
        geoms = list(gdf.geometry)
        name = path.stem
    geoms = [g for g in geoms if g is not None and not g.is_empty and g.geom_type in ("Polygon", "MultiPolygon")]
    if not geoms:
        raise ValueError("la region debe ser un poligono (el archivo no tiene poligonos o el filtro los descarto)")
    geom = unary_union([g if g.is_valid else g.buffer(0) for g in geoms])
    features = len(geoms)
    vertices = _count_vertices(geom)
    simplified = False
    if vertices > max_vertices:
        tol = 0.00005                               # ~5 m; crece hasta caber en el limite
        while vertices > max_vertices and tol < 0.05:
            geom = geom.simplify(tol, preserve_topology=True)
            vertices = _count_vertices(geom)
            tol *= 2
        simplified = True
    area_km2 = None
    try:
        import geopandas as gpd

        area_km2 = round(float(gpd.GeoSeries([geom], crs=4326).to_crs(6933).area.iloc[0]) / 1e6, 2)
    except Exception:  # noqa: BLE001 - el area es informativa
        pass
    if name_filter:
        name = f"{name}_{name_filter.strip()}"
    return {"geometry": mapping(geom), "bbox": [round(v, 6) for v in geom.bounds], "name": slug(name),
            "features": features, "vertices": vertices, "simplified": simplified, "area_km2": area_km2,
            "columns": columns}


# ------------------------------------------------------------------------------
# Generacion de codigo
# ------------------------------------------------------------------------------

def slug(text: str) -> str:
    s = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(text)).strip("_.-")
    return s[:80] or "gee"


def _js(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


_JS_INDEX = {
    "ndvi": "img.normalizedDifference(['nir', 'red']).rename('ndvi')",
    "ndwi": "img.normalizedDifference(['green', 'nir']).rename('ndwi')",
    "mndwi": "img.normalizedDifference(['green', 'swir']).rename('mndwi')",
    "ndmi": "img.normalizedDifference(['nir', 'swir']).rename('ndmi')",
    "nbr": "img.normalizedDifference(['nir', 'swir2']).rename('nbr')",
    "savi": "img.select('nir').subtract(img.select('red')).divide(img.select('nir').add(img.select('red')).add(0.5)).multiply(1.5).rename('savi')",
    "evi": ("img.select('nir').subtract(img.select('red')).multiply(2.5).divide("
            "img.select('nir').add(img.select('red').multiply(6)).subtract(img.select('blue').multiply(7.5)).add(1)).rename('evi')"),
}


def _spec_view(spec: dict[str, Any]) -> dict[str, Any]:
    sensor = spec.get("sensor", "sentinel2")
    p = custom_preset(sensor[len(ASSET_PREFIX):]) if sensor.startswith(ASSET_PREFIX) else PRESETS[sensor]
    index = (spec.get("index") or "").lower()
    if index:
        out_bands = [index]
    else:
        out_bands = spec.get("bands") or (["blue", "green", "red", "nir"] if p["kind"] == "optical"
                                          else list(p["bands"])[:2])
    return {"p": p, "sensor": sensor, "index": index, "out_bands": out_bands,
            "reducer": spec.get("reducer") or "median", "start": spec["date_start"], "end": spec["date_end"],
            "cloud": spec.get("max_cloud_cover"), "mask": bool(spec.get("mask_clouds", True)),
            "scale": float(spec.get("scale") or p["res"])}


def to_js(spec: dict[str, Any], geometry: dict[str, Any], name: str = "") -> str:
    """Script equivalente para el Code Editor de GEE (code.earthengine.google.com)."""
    v = _spec_view(spec)
    p = v["p"]
    L = [f"// Atlas AI - receta GEE: {name or spec.get('name', '')}".rstrip(),
         f"// Sensor: {v['sensor']} | periodo: {v['start']} a {v['end']} | reductor: {v['reducer']}",
         "// Pega este codigo en https://code.earthengine.google.com/ y pulsa Run.", "",
         f"var region = ee.Geometry({_js(geometry)}, null, false);", ""]
    L.append(f"var col = ee.ImageCollection({_js(p['id'])})")
    L.append(f"  .filterBounds(region).filterDate({_js(v['start'])}, {_js(v['end'])})")
    if v["cloud"] is not None and p.get("cloud_prop"):
        L[-1] += f"\n  .filter(ee.Filter.lt({_js(p['cloud_prop'])}, {v['cloud']}))"
    L[-1] += ";"
    L.append("")
    L.append("function prep(img) {")
    if v["mask"] and p.get("mask") == "s2":
        L += ["  var scl = img.select('SCL');",
              "  img = img.updateMask(scl.neq(3).and(scl.neq(8)).and(scl.neq(9)).and(scl.neq(10)));"]
    elif v["mask"] and p.get("mask") == "landsat":
        L += ["  img = img.updateMask(img.select('QA_PIXEL').bitwiseAnd(30).eq(0));"]
    if p["bands"]:
        L.append(f"  img = img.select({_js(list(p['bands'].values()))}, {_js(list(p['bands'].keys()))});")
        if p["scale"] != 1.0 or p["offset"] != 0.0:
            L.append(f"  img = img.multiply({p['scale']}).add({p['offset']});")
    L += ["  return img;", "}", ""]
    L.append("var prepared = col.map(prep);")
    if v["index"]:
        L += ["prepared = prepared.map(function (img) {", f"  return {_JS_INDEX[v['index']]};", "});"]
    L.append(f"var result = prepared.{v['reducer']}().select({_js(v['out_bands'])}).clip(region);")
    vis = default_vis(v["sensor"], v["index"], v["out_bands"])
    L += ["", "Map.centerObject(region, 11);",
          f"Map.addLayer(result, {_js(vis)}, {_js('-'.join(v['out_bands']))});",
          "Map.addLayer(region, {color: 'white'}, 'region', true, 0.4);", "",
          "// Para exportar a tu Google Drive (quita las // para activarlo):",
          "// Export.image.toDrive({image: result, description: 'atlas_gee', folder: 'AtlasAI',",
          f"//   region: region, scale: {v['scale']:g}, maxPixels: 1e10" + "});"]
    return "\n".join(L) + "\n"


def to_py(spec: dict[str, Any], geometry: dict[str, Any], project: str = "", name: str = "") -> str:
    """Equivalente en Python (earthengine-api) para ejecutarlo fuera de Atlas."""
    v = _spec_view(spec)
    p = v["p"]
    L = [f"# Atlas AI - receta GEE: {name or spec.get('name', '')}".rstrip(),
         f"# Sensor: {v['sensor']} | periodo: {v['start']} a {v['end']} | reductor: {v['reducer']}",
         "import ee", "", f"ee.Initialize(project={project or 'TU-PROYECTO'!r})", "",
         f"region = ee.Geometry({json.dumps(geometry, ensure_ascii=False)}, None, False)", "",
         f"col = (ee.ImageCollection({p['id']!r})",
         f"       .filterBounds(region).filterDate({v['start']!r}, {v['end']!r})"]
    if v["cloud"] is not None and p.get("cloud_prop"):
        L.append(f"       .filter(ee.Filter.lt({p['cloud_prop']!r}, {v['cloud']})))")
    else:
        L[-1] += ")"
    L += ["", "", "def prep(img):"]
    if v["mask"] and p.get("mask") == "s2":
        L += ["    scl = img.select('SCL')",
              "    img = img.updateMask(scl.neq(3).And(scl.neq(8)).And(scl.neq(9)).And(scl.neq(10)))"]
    elif v["mask"] and p.get("mask") == "landsat":
        L += ["    img = img.updateMask(img.select('QA_PIXEL').bitwiseAnd(30).eq(0))"]
    if p["bands"]:
        L.append(f"    img = img.select({list(p['bands'].values())!r}, {list(p['bands'].keys())!r})")
        if p["scale"] != 1.0 or p["offset"] != 0.0:
            L.append(f"    img = img.multiply({p['scale']}).add({p['offset']})")
    L += ["    return img", "", "", "prepared = col.map(prep)"]
    if v["index"]:
        expr = _JS_INDEX[v["index"]]
        L += ["", "", "def add_index(img):", f"    return {expr}", "", "", "prepared = prepared.map(add_index)"]
    L += [f"result = prepared.{v['reducer']}().select({v['out_bands']!r}).clip(region)", "",
          "# Descarga directa (hasta ~32 MB) o exportacion a Drive:",
          f"url = result.getDownloadURL({{'region': region, 'scale': {v['scale']:g}, 'crs': 'EPSG:4326', 'format': 'GEO_TIFF'}})",
          "print(url)", "",
          "# task = ee.batch.Export.image.toDrive(image=result, description='atlas_gee', folder='AtlasAI',",
          f"#                                     region=region, scale={v['scale']:g}, maxPixels=1e10)",
          "# task.start()"]
    return "\n".join(L) + "\n"


# ------------------------------------------------------------------------------
# Recetas (analisis guardados)
# ------------------------------------------------------------------------------

def recipes_dir() -> Path:
    return user_home() / "gee" / "recipes"


def recipe_name(spec: dict[str, Any], region_name: str) -> str:
    what = spec.get("index") or "-".join(spec.get("bands") or []) or "bandas"
    return slug(f"{region_name or 'bbox'}_{spec.get('sensor', 'sentinel2')}_{what}_{spec['date_start'][:10]}_{spec['date_end'][:10]}")


def save_recipe(spec: dict[str, Any], geometry: dict[str, Any], *, region_name: str = "", project: str = "",
                name: str = "") -> dict[str, Any]:
    """Guarda el analisis (parametros + region + codigo JS/Python). Mismo nombre = se actualiza."""
    name = slug(name) if name else recipe_name(spec, region_name)
    d = recipes_dir()
    d.mkdir(parents=True, exist_ok=True)
    now = datetime.now().isoformat(timespec="seconds")
    prev = {}
    try:
        prev = json.loads((d / f"{name}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    data = {"name": name, "created": prev.get("created", now), "updated": now, "spec": spec,
            "region": {"name": region_name, "geometry": geometry}}
    (d / f"{name}.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    (d / f"{name}.js").write_text(to_js(spec, geometry, name), encoding="utf-8")
    (d / f"{name}.py").write_text(to_py(spec, geometry, project, name), encoding="utf-8")
    return {"name": name, "json": str(d / f"{name}.json"), "js": str(d / f"{name}.js"), "py": str(d / f"{name}.py")}


def list_recipes() -> list[dict[str, Any]]:
    out = []
    for p in sorted(recipes_dir().glob("*.json"), key=lambda q: q.stat().st_mtime, reverse=True):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        s = d.get("spec", {})
        out.append({"name": d.get("name", p.stem), "updated": d.get("updated"), "sensor": s.get("sensor"),
                    "index": s.get("index") or "", "date_start": s.get("date_start"), "date_end": s.get("date_end"),
                    "region": (d.get("region") or {}).get("name", "")})
    return out


def load_recipe(name: str) -> dict[str, Any]:
    p = recipes_dir() / f"{slug(name)}.json"
    if not p.is_file():
        raise ValueError(f"no existe la receta '{name}'")
    d = json.loads(p.read_text(encoding="utf-8"))
    for ext in ("js", "py"):
        q = p.with_suffix(f".{ext}")
        d[ext] = q.read_text(encoding="utf-8") if q.is_file() else ""
    return d


def delete_recipe(name: str) -> bool:
    ok = False
    for ext in ("json", "js", "py"):
        p = recipes_dir() / f"{slug(name)}.{ext}"
        if p.is_file():
            p.unlink()
            ok = True
    return ok
