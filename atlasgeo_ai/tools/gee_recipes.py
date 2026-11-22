# ==============================================================================
# SCRIPT_ID: tools_gee_recipes
# DESCRIPTION: Parte pura (sin Earth Engine ni red) del flujo GEE de AtlasGeo: sensores e indices,
#   carga de una region poligonal desde un archivo del usuario (GeoJSON/SHP/GPKG/KML, con filtro
#   por atributo), generacion del codigo equivalente (JavaScript del Code Editor y Python) y
#   "recetas": del analisis solo se guarda el CODIGO (JS/Python) en ~/.atlasgeo/generated_scripts/gee
#   (lo indexa graphify); nunca resultados. Tambien guarda el area activa y el asset de la WebUI.
# INPUTS: {"spec": "dict del analisis", "source": "ruta o GeoJSON de la region"}
# OUTPUTS: {"region": "geometria WGS84 + bbox + resumen", "js/py": "codigo", "recipe": "ruta"}
# DEPENDENCIES: [shapely, geopandas (lectura de vectores)]
# EPSG_TARGET: EPSG:4326
# ==============================================================================

from __future__ import annotations

import json
import os
import re
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any

from atlasgeo_ai.paths import user_home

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

# indice -> bandas necesarias. FUENTE UNICA de las formulas: `index_expr` (generador de codigo) y
# `index_image` del servidor (engine/dataset.py) usan estos mismos pares y constantes; no repitas una formula en otro sitio.
SAVI_L = 0.5                                                # factor de ajuste de suelo
EVI_G, EVI_C1, EVI_C2, EVI_L = 2.5, 6, 7.5, 1               # coeficientes estandar de EVI
INDICES: dict[str, tuple[str, ...]] = {
    "ndvi": ("nir", "red"), "ndwi": ("green", "nir"), "mndwi": ("green", "swir"), "ndmi": ("nir", "swir"),
    "nbr": ("nir", "swir2"), "savi": ("nir", "red"), "evi": ("nir", "red", "blue"),
}

_GREEN = ["#d73027", "#fc8d59", "#fee08b", "#d9ef8b", "#91cf60", "#1a9850"]
_WATER = ["#8c510a", "#d8b365", "#f6e8c3", "#c7eae5", "#5ab4ac", "#01665e"]

ASSET_PREFIX = "asset:"

# Clases de la capa SCL (Sentinel-2 L2A) que se enmascaran: sombra, nube media/alta y cirro. UNICA fuente de
# verdad: la usan el servidor GEE, el codigo generado (JS/Python) y apply_cloud_mask de remote_sensing.
# La nieve/hielo (11) NO se enmascara por defecto (en los Andes es senal real); pasala en `mask_classes`.
SCL_MASK_CLASSES: tuple[int, ...] = (3, 8, 9, 10)


def custom_preset(asset_id: str) -> dict[str, Any]:
    """Imagen o coleccion propia del usuario en GEE (sensor=`asset:<id>`)."""
    return {"id": asset_id, "kind": "custom", "cloud_prop": None, "mask": None, "scale": 1.0, "offset": 0.0,
            "res": 30, "bands": {}, "note": "Asset propio de Earth Engine."}


def normalize_sensor(sensor: str) -> str:
    """Sensor canonico: sin espacios y en minusculas; `asset:<id>` conserva el id tal cual (distingue
    mayusculas) y solo normaliza el prefijo. No valida (ver `sensor_preset`)."""
    s = str(sensor or "").strip()
    if s.lower().startswith(ASSET_PREFIX):
        return ASSET_PREFIX + s[len(ASSET_PREFIX):].strip()
    return s.lower()


def sensor_preset(sensor: str) -> dict[str, Any]:
    """Preset del sensor (ya normalizado o no). ValueError con los sensores validos si no existe."""
    s = normalize_sensor(sensor)
    if s.startswith(ASSET_PREFIX):
        asset = s[len(ASSET_PREFIX):]
        if not asset:
            raise ValueError("indica el id del asset: sensor='asset:users/tu_usuario/mi_imagen'")
        return custom_preset(asset)
    p = PRESETS.get(s)
    if p is None:
        raise ValueError(f"sensor '{sensor}' no soportado. Disponibles: {', '.join(sorted(PRESETS))} "
                         "o 'asset:<id de tu asset en GEE>'")
    return p


def default_vis(sensor: str, index: str, bands: list[str]) -> dict[str, Any]:
    """Parametros de visualizacion razonables segun el producto."""
    sensor = normalize_sensor(sensor)
    index = (index or "").strip().lower()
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


def _count_vertices(geom: Any) -> int:
    polys = list(geom.geoms) if geom.geom_type == "MultiPolygon" else [geom]
    return sum(len(p.exterior.coords) + sum(len(i.coords) for i in p.interiors) for p in polys)


def _read_frame(path: Path) -> Any:
    import geopandas as gpd

    p = path
    if p.suffix.lower() == ".kmz":                  # un KMZ es un zip con un .kml dentro
        import tempfile

        with zipfile.ZipFile(p) as zf:
            kml = next((n for n in zf.namelist() if n.lower().endswith(".kml")), None)
            if kml is None:
                raise ValueError("el .kmz no contiene un archivo .kml")
            with tempfile.TemporaryDirectory() as tmp:
                out = Path(tmp) / "doc.kml"
                out.write_bytes(zf.read(kml))
                return gpd.read_file(out)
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
    minx, miny, maxx, maxy = geom.bounds
    if not (-180 <= minx and maxx <= 180 and -90 <= miny and maxy <= 90):
        raise ValueError(
            f"las coordenadas estan fuera de lon/lat WGS84 (x {minx:g}..{maxx:g}, y {miny:g}..{maxy:g}): "
            "parece un CRS proyectado (p. ej. UTM). Reproyecta la region a EPSG:4326 antes de usarla")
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

_WIN_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}


def slug(text: str) -> str:
    s = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(text)).strip("_.-")
    s = s[:80] or "gee"
    if s.split(".")[0].upper() in _WIN_RESERVED:       # CON.py / NUL.js son dispositivos en Windows: no se pueden crear
        s = "_" + s
    return s


def _js(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


def index_expr(name: str) -> str:
    """Expresion del indice sobre `img`. La sintaxis es valida tanto en JavaScript como en Python (las dos
    APIs de Earth Engine comparten los nombres de metodo), asi que el generador de js y de py la comparten."""
    if name not in INDICES:
        raise ValueError(f"indice no soportado: {name}")
    if name == "savi":
        return (f"img.select('nir').subtract(img.select('red')).divide(img.select('nir').add(img.select('red'))"
                f".add({SAVI_L})).multiply({1 + SAVI_L}).rename('savi')")
    if name == "evi":
        return (f"img.select('nir').subtract(img.select('red')).multiply({EVI_G}).divide(img.select('nir')"
                f".add(img.select('red').multiply({EVI_C1})).subtract(img.select('blue').multiply({EVI_C2}))"
                f".add({EVI_L})).rename('evi')")
    a, c = INDICES[name]
    return f"img.normalizedDifference(['{a}', '{c}']).rename('{name}')"


PARAMS_START_JS = "// ---- PARAMETROS: cambia solo esto para otra zona, fechas o escala ----"
PARAMS_END_JS = "// ---- FIN PARAMETROS ----"
PARAMS_START_PY = "# ---- PARAMETROS: cambia solo esto para otra zona, fechas o escala ----"
PARAMS_END_PY = "# ---- FIN PARAMETROS ----"


def _spec_view(spec: dict[str, Any]) -> dict[str, Any]:
    sensor = normalize_sensor(spec.get("sensor") or "sentinel2")
    p = sensor_preset(sensor)
    index = (spec.get("index") or "").strip().lower()
    reducer = str(spec.get("reducer") or "median").strip()
    if not re.fullmatch(r"[A-Za-z_]\w*", reducer):   # se inserta como nombre de metodo en el codigo generado
        raise ValueError(f"reductor no valido: {reducer!r}")
    if index and index not in INDICES:
        raise ValueError(f"indice no soportado: {index!r}")
    cloud = spec.get("max_cloud_cover")
    if cloud is not None:
        cloud = float(cloud)                            # numero: nunca texto suelto dentro del script generado
        if cloud != cloud or cloud in (float("inf"), float("-inf")):
            cloud = None
    try:
        scale = float(spec.get("scale") or p["res"])
    except (TypeError, ValueError):
        scale = float(p["res"])
    if not (scale > 0 and scale != float("inf")):
        scale = float(p["res"])
    if index:
        out_bands = [index]
    else:
        out_bands = spec.get("bands") or (["blue", "green", "red", "nir"] if p["kind"] == "optical"
                                          else list(p["bands"])[:2])
    return {"p": p, "sensor": sensor, "index": index, "out_bands": out_bands,
            "reducer": reducer, "start": spec["date_start"], "end": spec["date_end"],
            "cloud": cloud, "mask": bool(spec.get("mask_clouds", True)),
            "scale": scale,
            "orbit": str(spec.get("orbit_pass") or "").strip().upper(),
            "scene_ids": [str(s).strip() for s in (spec.get("scene_ids") or []) if str(s).strip()],
            "best": bool(spec.get("best_scene"))}


def to_js(spec: dict[str, Any], geometry: dict[str, Any], name: str = "") -> str:
    """Script equivalente para el Code Editor de GEE (code.earthengine.google.com)."""
    v = _spec_view(spec)
    p = v["p"]
    use_cloud = v["cloud"] is not None and bool(p.get("cloud_prop")) and not v["scene_ids"]
    name = " ".join(str(name or spec.get("name", "")).split())        # una sola linea: nada se cuela como codigo
    L = [f"// AtlasGeo AI - plantilla GEE: {name}".rstrip(),
         f"// Sensor: {v['sensor']} | reductor: {v['reducer']} | el area, las fechas y la escala se cambian en PARAMETROS.",
         "// Pega este codigo en https://code.earthengine.google.com/ y pulsa Run.", "",
         PARAMS_START_JS,
         "// (en el archivo guardado son los valores de la primera vez; cambialos para tu zona)",
         f"var REGION = ee.Geometry({_js(geometry)}, null, false);   // area de interes",
         f"var START = {_js(v['start'])};",
         f"var END = {_js(v['end'])};"]
    if use_cloud:
        L.append(f"var MAX_CLOUD = {v['cloud']};                    // % maximo de nubes")
    if v["scene_ids"]:
        L.append(f"var SCENE_IDS = {_js(v['scene_ids'])};   // escenas concretas (ids de gee_search)")
    L += [f"var SCALE = {v['scale']:g};                          // metros por pixel", PARAMS_END_JS, "",
          "var region = REGION;", ""]
    L.append(f"var col = ee.ImageCollection({_js(p['id'])})")
    L.append("  .filterBounds(region).filterDate(START, END)")
    if use_cloud:
        L[-1] += f"\n  .filter(ee.Filter.lt({_js(p['cloud_prop'])}, MAX_CLOUD))"
    if p["kind"] == "radar":                        # GRD mezcla modos y polarizaciones
        L[-1] += ("\n  .filter(ee.Filter.eq('instrumentMode', 'IW'))"
                  "\n  .filter(ee.Filter.listContains('transmitterReceiverPolarisation', 'VV'))"
                  "\n  .filter(ee.Filter.listContains('transmitterReceiverPolarisation', 'VH'))")
        if v["orbit"]:
            L[-1] += f"\n  .filter(ee.Filter.eq('orbitProperties_pass', {_js(v['orbit'])}))"
    if v["scene_ids"]:
        L[-1] += "\n  .filter(ee.Filter.inList('system:index', SCENE_IDS))"
    L[-1] += ";"
    if v["best"]:                                   # la de menos nubes (o la mas reciente si el sensor no las reporta)
        L.append(f"col = col.sort({_js(p['cloud_prop'])}).limit(1);" if p.get("cloud_prop")
                 else "col = col.sort('system:time_start', false).limit(1);")
    L.append("")
    L.append("function prep(img) {")
    if v["mask"] and p.get("mask") == "s2":
        cond = f"scl.neq({SCL_MASK_CLASSES[0]})" + "".join(
            f".and(scl.neq({c}))" for c in SCL_MASK_CLASSES[1:])
        L += ["  var scl = img.select('SCL');",
              f"  img = img.updateMask({cond});"]
    elif v["mask"] and p.get("mask") == "landsat":
        L += ["  img = img.updateMask(img.select('QA_PIXEL').bitwiseAnd(30).eq(0));"]
    if p["bands"]:
        L.append(f"  img = img.select({_js(list(p['bands'].values()))}, {_js(list(p['bands'].keys()))});")
        if p["scale"] != 1.0 or p["offset"] != 0.0:
            L.append(f"  img = img.multiply({p['scale']}).add({p['offset']});")
    L += ["  return img;", "}", ""]
    L.append("var prepared = col.map(prep);")
    if v["index"]:
        L += ["prepared = prepared.map(function (img) {", f"  return {index_expr(v['index'])};", "});"]
    L.append(f"var result = prepared.{v['reducer']}().select({_js(v['out_bands'])}).clip(region);")
    vis = default_vis(v["sensor"], v["index"], v["out_bands"])
    L += ["", "Map.centerObject(region, 11);",
          f"Map.addLayer(result, {_js(vis)}, {_js('-'.join(v['out_bands']))});",
          "Map.addLayer(region, {color: 'white'}, 'region', true, 0.4);", "",
          "// Para exportar a tu Google Drive (quita las // para activarlo):",
          "// Export.image.toDrive({image: result, description: 'atlasgeo_gee', folder: 'AtlasGeo AI',",
          "//   region: region, scale: SCALE, maxPixels: 1e10});"]
    return "\n".join(L) + "\n"


def to_py(spec: dict[str, Any], geometry: dict[str, Any], project: str = "", name: str = "") -> str:
    """Equivalente en Python (earthengine-api) para ejecutarlo fuera de AtlasGeo."""
    v = _spec_view(spec)
    p = v["p"]
    use_cloud = v["cloud"] is not None and bool(p.get("cloud_prop")) and not v["scene_ids"]
    name = " ".join(str(name or spec.get("name", "")).split())        # una sola linea: nada se cuela como codigo
    L = [f"# AtlasGeo AI - plantilla GEE: {name}".rstrip(),
         f"# Sensor: {v['sensor']} | reductor: {v['reducer']} | el area, las fechas y la escala se cambian en PARAMETROS.",
         "import ee", "", f"ee.Initialize(project={project or 'TU-PROYECTO'!r})", "",
         PARAMS_START_PY,
         "# (en el archivo guardado son los valores de la primera vez; cambialos para tu zona)",
         f"REGION = {json.dumps(geometry, ensure_ascii=False)}   # area de interes (GeoJSON)",
         f"START = {v['start']!r}",
         f"END = {v['end']!r}"]
    if use_cloud:
        L.append(f"MAX_CLOUD = {v['cloud']}                    # % maximo de nubes")
    if v["scene_ids"]:
        L.append(f"SCENE_IDS = {v['scene_ids']!r}   # escenas concretas (ids de gee_search)")
    L += [f"SCALE = {v['scale']:g}                          # metros por pixel", PARAMS_END_PY, "",
          "region = ee.Geometry(REGION, None, False)", "",
          f"col = (ee.ImageCollection({p['id']!r})",
          "       .filterBounds(region).filterDate(START, END)"]
    if use_cloud:
        L.append(f"       .filter(ee.Filter.lt({p['cloud_prop']!r}, MAX_CLOUD))")
    if p["kind"] == "radar":                        # GRD mezcla modos y polarizaciones
        L += ["       .filter(ee.Filter.eq('instrumentMode', 'IW'))",
              "       .filter(ee.Filter.listContains('transmitterReceiverPolarisation', 'VV'))",
              "       .filter(ee.Filter.listContains('transmitterReceiverPolarisation', 'VH'))"]
        if v["orbit"]:
            L.append(f"       .filter(ee.Filter.eq('orbitProperties_pass', {v['orbit']!r}))")
    if v["scene_ids"]:
        L.append("       .filter(ee.Filter.inList('system:index', SCENE_IDS))")
    L[-1] += ")"
    if v["best"]:                                   # la de menos nubes (o la mas reciente si el sensor no las reporta)
        L.append(f"col = col.sort({p['cloud_prop']!r}).limit(1)" if p.get("cloud_prop")
                 else "col = col.sort('system:time_start', False).limit(1)")
    L += ["", "", "def prep(img):"]
    if v["mask"] and p.get("mask") == "s2":
        cond = f"scl.neq({SCL_MASK_CLASSES[0]})" + "".join(f".And(scl.neq({c}))" for c in SCL_MASK_CLASSES[1:])
        L += ["    scl = img.select('SCL')",
              f"    img = img.updateMask({cond})"]
    elif v["mask"] and p.get("mask") == "landsat":
        L += ["    img = img.updateMask(img.select('QA_PIXEL').bitwiseAnd(30).eq(0))"]
    if p["bands"]:
        L.append(f"    img = img.select({list(p['bands'].values())!r}, {list(p['bands'].keys())!r})")
        if p["scale"] != 1.0 or p["offset"] != 0.0:
            L.append(f"    img = img.multiply({p['scale']}).add({p['offset']})")
    L += ["    return img", "", "", "prepared = col.map(prep)"]
    if v["index"]:
        expr = index_expr(v["index"])
        L += ["", "", "def add_index(img):", f"    return {expr}", "", "", "prepared = prepared.map(add_index)"]
    L += [f"result = prepared.{v['reducer']}().select({v['out_bands']!r}).clip(region)", "",
          "# Descarga directa (hasta ~32 MB) o exportacion a Drive:",
          "url = result.getDownloadURL({'region': region, 'scale': SCALE, 'crs': 'EPSG:4326', 'format': 'GEO_TIFF'})",
          "print(url)", "",
          "# task = ee.batch.Export.image.toDrive(image=result, description='atlasgeo_gee', folder='AtlasGeo AI',",
          "#                                     region=region, scale=SCALE, maxPixels=1e10)",
          "# task.start()"]
    return "\n".join(L) + "\n"


# ------------------------------------------------------------------------------
# Codigo GEE guardado (JS del Code Editor y Python). Es lo UNICO que AtlasGeo persiste de un
# analisis: nunca se guardan resultados (rasters, tablas, estadisticas). Vive en
# ~/.atlasgeo/generated_scripts/gee/ para que el grafo de graphify del perfil lo indexe.
# AtlasGeo no lo ejecuta: el calculo lo pide el LLM con las herramientas gee_*.
# ------------------------------------------------------------------------------

SCRIPT_EXTS = (".js", ".py")
MAX_SCRIPT_BYTES = 512 * 1024


def scripts_dir() -> Path:
    from atlasgeo_ai.paths import generated_scripts_dir

    return generated_scripts_dir() / "gee"


SCRIPT_LANGS = ("py", "js", "both")


def script_lang() -> str:
    """Lenguaje del codigo que AtlasGeo conserva: 'py' (por defecto), 'js' o 'both'. Lo elige el usuario
    (WebUI → Código, o `lang=` en la herramienta); vive en ~/.atlasgeo/gee.json como `script_lang`."""
    from atlasgeo_ai.tools import gee_auth

    v = str(gee_auth.read_config().get("script_lang") or "py").strip().lower()
    return v if v in SCRIPT_LANGS else "py"


def set_script_lang(lang: str) -> str:
    from atlasgeo_ai.tools import gee_auth

    v = {"python": "py", "javascript": "js", "ambos": "both"}.get(str(lang).strip().lower(), str(lang).strip().lower())
    if v not in SCRIPT_LANGS:
        raise ValueError("lang debe ser py, js o both")
    gee_auth.update_config(script_lang=v)
    return v


def _langs(lang: str | None) -> tuple[str, ...]:
    v = (lang or script_lang()).strip().lower()
    v = {"python": "py", "javascript": "js", "ambos": "both"}.get(v, v)
    return ("js", "py") if v == "both" else (("js",) if v == "js" else ("py",))


def recipes_dir() -> Path:
    """Compatibilidad: las 'recetas' ahora son simplemente el codigo guardado."""
    return scripts_dir()


def _refresh_graph() -> None:
    """Re-indexa el grafo del perfil en segundo plano (Regla 4.2). Nunca rompe al llamador."""
    try:
        from atlasgeo_ai.tools import graphify_mgr

        graphify_mgr.schedule_update()
    except Exception:  # noqa: BLE001 - el grafo es un extra, no debe impedir guardar
        pass


def _index_in_brain(path: Path, description: str = "") -> None:
    """Registra el script en el cerebro de escritura (indice de scripts) para que AtlasGeo sepa que existe.
    Nunca rompe al llamador."""
    try:
        from atlasgeo_ai.executor.sandbox import parse_contract_header
        from atlasgeo_ai.tools import knowledge

        c = parse_contract_header(path.read_text(encoding="utf-8", errors="replace"))
        knowledge.register_validated(path.stem, path, {
            "server": "gee", "descripcion": c.get("DESCRIPTION") or description, "inputs": c.get("INPUTS", ""),
            "outputs": c.get("OUTPUTS", ""), "dependencias": c.get("DEPENDENCIES", ""),
            "epsg_target": c.get("EPSG_TARGET", ""), "lenguaje": path.suffix[1:],
        })
    except Exception:  # noqa: BLE001 - el cerebro es un extra
        pass


def _with_header(name: str, lang: str, code: str, description: str) -> str:
    """Antepone el bloque de contrato (Regla 2.2) si el codigo no trae uno."""
    if "SCRIPT_ID:" in code[:600]:
        return code
    mark = "//" if lang == "js" else "#"
    head = [
        mark + " " + "=" * 78,
        f"{mark} SCRIPT_ID: {name}",
        f"{mark} DESCRIPTION: {description}",
        f'{mark} INPUTS: {{"REGION": "GeoJSON", "START": "AAAA-MM-DD", "END": "AAAA-MM-DD", "SCALE": "m"}}',
        f'{mark} OUTPUTS: {{"imagen": "ee.Image (exportada a Drive o descargada)"}}',
        f"{mark} DEPENDENCIES: [earthengine-api]" if lang == "py" else f"{mark} DEPENDENCIES: [Earth Engine Code Editor]",
        f"{mark} EPSG_TARGET: EPSG:4326",
        mark + " " + "=" * 78,
    ]
    return "\n".join(head) + "\n" + code


def _script_path(name: str, lang: str) -> Path:
    ext = ".py" if lang in ("py", "python") else ".js"
    base = str(name or "").strip()
    if base.lower().endswith(SCRIPT_EXTS):          # solo .py/.js: "ndvi_v1.2" conserva su ".2"
        base = base[:-3]
    return scripts_dir() / f"{slug(base)}{ext}"


def save_script(name: str, lang: str, code: str, *, description: str = "Script GEE guardado desde la WebUI") -> dict[str, Any]:
    if not (name or "").strip():
        raise ValueError("indica un nombre para el script")
    if not (code or "").strip():
        raise ValueError("el script esta vacio")
    if len(code.encode("utf-8")) > MAX_SCRIPT_BYTES:
        raise ValueError("el script supera 512 KB")
    p = _script_path(name, lang)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(_with_header(p.stem, p.suffix[1:], code, description), encoding="utf-8")
    _index_in_brain(p, description)
    _refresh_graph()
    return {"name": p.stem, "lang": p.suffix[1:], "path": str(p)}


def save_run_code(code: str, lang: str, *, workspace: str = "", description: str = "") -> dict[str, Any]:
    """Guarda el codigo que `gee_run_code` va a ejecutar, ANTES de ejecutarlo, para que aparezca en el
    editor de la WebUI al instante. Mismo codigo ya guardado = no se duplica: se reutiliza y se 'toca'
    (mtime) para que vuelva a salir arriba. Nunca lanza: devuelve {} si no se pudo guardar."""
    from atlasgeo_ai.tools import script_registry

    try:
        lg = "js" if str(lang).lower() in ("js", "javascript") else "py"
        text = (code or "").strip()
        if not text or len(code.encode("utf-8")) > MAX_SCRIPT_BYTES:
            return {}
        d = scripts_dir()
        d.mkdir(parents=True, exist_ok=True)
        dup = script_registry.find_duplicate(code, d)     # el hash ignora la cabecera de contrato
        if dup:
            p = d / f"{dup}.{lg}"
            if not p.is_file():
                p = next((q for q in (d / f"{dup}.js", d / f"{dup}.py") if q.is_file()), p)
            if p.is_file():
                p.touch()
                return {"name": p.stem, "lang": p.suffix[1:], "path": str(p), "reused": True}
        desc = description or "Codigo propio ejecutado con gee_run_code (calculo en Google Earth Engine)"
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        name, n = slug(f"gee_run_{workspace or 'codigo'}_{stamp}"), 2
        while (d / f"{name}.js").exists() or (d / f"{name}.py").exists():     # nunca pisar un script visible
            name, n = slug(f"gee_run_{workspace or 'codigo'}_{stamp}_{n}"), n + 1
        return save_script(name, lg, code, description=desc)
    except Exception:  # noqa: BLE001 - guardar no debe impedir ejecutar
        return {}


def update_run_code(script_id: str, code: str, lang: str = "", *, description: str = "") -> dict[str, Any]:
    """EDITA en su sitio el script `script_id` con `code` (o lo crea con ese nombre si no existe), para iterar
    un analisis sobre UN solo archivo, como en el Code Editor. Sin `lang` conserva el del archivo existente.
    Nunca lanza: devuelve {} si no se pudo guardar."""
    try:
        sid = slug(str(script_id).strip())
        want = {"python": "py", "javascript": "js"}.get((lang or "").strip().lower(), (lang or "").strip().lower())
        if want not in ("py", "js"):
            try:
                want = load_saved_code(sid)["lang"]            # conserva el lenguaje del script que se edita
            except ValueError:
                want = script_lang() if script_lang() in ("py", "js") else "py"
        existed = (scripts_dir() / f"{sid}.{want}").is_file()
        desc = description or "Codigo propio ejecutado con gee_run_code (calculo en Google Earth Engine)"
        out = save_script(sid, want, code, description=desc)
        out["updated"] = existed
        return out
    except Exception:  # noqa: BLE001 - guardar no debe impedir ejecutar
        return {}


def load_saved_code(script_id: str, lang: str = "") -> dict[str, Any]:
    """Codigo ya guardado (js o py) por su id, para volver a ejecutarlo sin que el LLM lo reenvie."""
    sid = slug(str(script_id).strip())
    want = {"python": "py", "javascript": "js"}.get((lang or "").strip().lower(), (lang or "").strip().lower())
    order = [want] if want in ("py", "js") else [script_lang() if script_lang() in ("py", "js") else "py"]
    order += [e for e in ("js", "py") if e not in order]
    for ext in order:
        p = scripts_dir() / f"{sid}.{ext}"
        if p.is_file():
            return {"name": p.stem, "lang": ext, "code": p.read_text(encoding="utf-8")}
    raise ValueError(f"no existe el script '{script_id}' (list_generated_scripts(query=...) para ver los guardados)")


def touch_saved(name: str, lang: str) -> dict[str, Any]:
    p = scripts_dir() / f"{name}.{lang}"
    if not p.is_file():
        return {}
    p.touch()                                                  # vuelve a salir arriba en el editor
    return {"name": p.stem, "lang": lang, "path": str(p), "reused": True}


def list_scripts() -> list[dict[str, Any]]:
    d = scripts_dir()
    if not d.is_dir():
        return []
    rows = [p for p in d.iterdir() if p.is_file() and p.suffix.lower() in SCRIPT_EXTS]
    return [{"name": p.stem, "lang": p.suffix[1:], "bytes": p.stat().st_size,
             "updated": datetime.fromtimestamp(p.stat().st_mtime).isoformat(timespec="seconds")}
            for p in sorted(rows, key=lambda q: q.stat().st_mtime, reverse=True)]


def load_script(name: str, lang: str) -> dict[str, Any]:
    p = _script_path(name, lang)
    if not p.is_file():
        raise ValueError(f"no existe el script '{name}'")
    return {"name": p.stem, "lang": p.suffix[1:], "code": p.read_text(encoding="utf-8")}


def delete_script(name: str, lang: str) -> bool:
    p = _script_path(name, lang)
    if p.is_file():
        p.unlink()
        _refresh_graph()
        return True
    return False


def save_recipe(spec: dict[str, Any], geometry: dict[str, Any], *, region_name: str = "", project: str = "",
                name: str = "", lang: str | None = None) -> dict[str, Any]:
    """Guarda SOLO el codigo del analisis, en el lenguaje que eligio el usuario (`lang` o su preferencia:
    py | js | both). Mismo nombre = se actualiza (versiona el anterior); codigo ya guardado = no se repite.
    Cada script queda indexado en el cerebro y en el grafo para que AtlasGeo sepa que existe y lo reutilice."""
    from atlasgeo_ai.tools import script_registry

    name = slug(name) if name else recipe_name(spec, region_name)
    d = scripts_dir()
    d.mkdir(parents=True, exist_ok=True)
    desc = (f"Plantilla GEE {spec.get('sensor', '')} {spec.get('index') or '-'.join(spec.get('bands') or []) or 'bandas'}: "
            "cambia REGION, START, END y SCALE en PARAMETROS para otra zona o periodo")
    out: dict[str, Any] = {"name": name}
    for lg in _langs(lang):
        raw = to_js(spec, geometry, name) if lg == "js" else to_py(spec, geometry, project, name)
        res = script_registry.persist_reusable(
            _with_header(name, lg, raw, desc), name, "gee", desc, lang=lg,
            runtime_root=d.parent, register=False,
        )
        path = res.get("path") or str(d / f"{res.get('duplicate_of', name)}.{lg}")
        out[lg] = path
        if res.get("duplicate_of"):
            out.setdefault("duplicate_of", res["duplicate_of"])
        elif res.get("saved"):                      # solo lo nuevo o modificado se indexa
            _index_in_brain(Path(path), desc)
    _refresh_graph()
    return out


def recipe_name(spec: dict[str, Any], region_name: str = "") -> str:
    """Nombre de la PLANTILLA: sensor + indice/bandas (+ reductor si no es la mediana, + sin mascara).
    No incluye el area ni las fechas: son parametros, asi que otro AOI reutiliza el mismo script."""
    what = spec.get("index") or "-".join(spec.get("bands") or []) or "bandas"
    parts = ["gee", str(spec.get("sensor", "sentinel2")).replace(":", "_").replace("/", "_"), what]
    if (spec.get("reducer") or "median") != "median":
        parts.append(spec["reducer"])
    if spec.get("mask_clouds") is False:
        parts.append("sin_mascara")
    if spec.get("scene_ids") or spec.get("best_scene"):
        parts.append("escena")                       # una sola imagen: no pisa la plantilla del periodo completo
    return slug("_".join(parts))


_SCENE_DATE = re.compile(r"(?<!\d)(20\d{2})(\d{2})(\d{2})(?!\d)")
_SCENE_TILE = re.compile(r"_(T\d{2}[A-Z]{3})$")


def scene_tag(scene_ids: list[str]) -> str:
    """Etiqueta para nombrar archivos de una escena: fecha (+ tile Sentinel-2), p. ej. '2026-08-14_T18LVR'.
    Varias escenas: la primera + '_plusN'. Sin fecha reconocible: el id saneado."""
    ids = [str(s).strip() for s in (scene_ids or []) if str(s).strip()]
    if not ids:
        return ""
    m = _SCENE_DATE.search(ids[0])
    tag = f"{m.group(1)}-{m.group(2)}-{m.group(3)}" if m else slug(ids[0])[:40]
    t = _SCENE_TILE.search(ids[0])
    if t:
        tag += f"_{t.group(1)}"
    return tag + (f"_plus{len(ids) - 1}" if len(ids) > 1 else "")


def list_recipes() -> list[dict[str, Any]]:
    """Codigo guardado agrupado por nombre: [{name, langs, updated}] (mas reciente primero)."""
    by: dict[str, dict[str, Any]] = {}
    for r in list_scripts():
        e = by.setdefault(r["name"], {"name": r["name"], "langs": [], "updated": r["updated"]})
        e["langs"].append(r["lang"])
    return list(by.values())


def load_recipe(name: str) -> dict[str, Any]:
    out: dict[str, Any] = {"name": slug(name)}
    found = False
    for ext in ("js", "py"):
        p = scripts_dir() / f"{slug(name)}.{ext}"
        out[ext] = p.read_text(encoding="utf-8") if p.is_file() else ""
        found = found or p.is_file()
    if not found:
        raise ValueError(f"no existe el codigo guardado '{name}'")
    return out


# ------------------------------------------------------------------------------
# Contexto de la WebUI para el LLM: el area de interes activa (dibujada o de un archivo) y el
# asset propio. Son ENTRADAS del usuario, no resultados. El LLM las lee con gee_status().
# Cada WORKSPACE maneja el suyo (<workspace>/.atlasgeo/gee_context.json): dibujar o elegir un area en un
# workspace no cambia el de otro. Se cruzan solo si el usuario lo pide (pasando `region` o eligiendo un
# archivo de otro workspace). Sin workspace no hay contexto: nunca se hereda el de otro.
# ------------------------------------------------------------------------------

def _workspace_root(workspace: str) -> Path | None:
    """Carpeta del workspace REGISTRADO `workspace` (None si no existe o no tiene ruta)."""
    name = (workspace or "").strip()
    if not name:
        return None
    try:
        from atlasgeo_ai.tools.config_store import AtlasConfig

        raw = str((AtlasConfig().list_workspaces().get(name) or {}).get("path") or "").strip()
    except Exception:  # noqa: BLE001 - sin config legible no hay workspace
        return None
    return Path(raw) if raw else None


def context_path(workspace: str = "") -> Path | None:
    root = _workspace_root(workspace)
    return root / ".atlasgeo" / "gee_context.json" if root else None


def _legacy_context_path() -> Path:
    return user_home() / "gee" / "context.json"


def _read_json(p: Path) -> dict[str, Any]:
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}           # context.json corrupto (lista, texto...): se ignora


def load_context(workspace: str = "") -> dict[str, Any]:
    """AOI y asset activos DE ESE workspace. Sin workspace (o desconocido) devuelve un contexto vacio."""
    ws = (workspace or "").strip()
    p = context_path(ws)
    if p is None:
        return {"aoi": None, "asset": "", "workspace": ws}
    d = _read_json(p)
    if not d:                                         # migracion unica del archivo global antiguo, solo a SU workspace
        old = _read_json(_legacy_context_path())
        if old and (old.get("workspace") or (old.get("aoi") or {}).get("workspace")) == ws:
            d = {"aoi": old.get("aoi"), "asset": old.get("asset") or ""}
    return {"aoi": d.get("aoi"), "asset": d.get("asset") or "", "workspace": ws}


def _write_context(ctx: dict[str, Any], workspace: str) -> dict[str, Any]:
    p = context_path(workspace)
    if p is None:
        raise ValueError("elige un workspace registrado: el area y el asset se guardan en cada workspace")
    data = {"aoi": ctx.get("aoi"), "asset": ctx.get("asset") or "",
            "updated": datetime.now().isoformat(timespec="seconds")}
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")                  # atomico: un corte no deja el contexto a medias
    try:
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, p)
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise
    return load_context(workspace)


def set_aoi_from_file(path: str, region_filter: str = "", workspace: str = "") -> dict[str, Any]:
    """Marca un archivo de poligonos (ya validado) como area activa DEL workspace."""
    info = load_region(path, region_filter)
    ctx = load_context(workspace)
    ctx["aoi"] = {"kind": "file", "path": str(path), "region_filter": region_filter, "name": info["name"],
                  "workspace": workspace, "bbox": info["bbox"], "area_km2": info["area_km2"],
                  "features": info["features"]}
    _write_context(ctx, workspace)
    return info


def set_aoi_from_geometry(geometry: dict[str, Any], directory: Path, name: str = "aoi_dibujada",
                          workspace: str = "") -> dict[str, Any]:
    """Guarda el area dibujada en el mapa como GeoJSON DENTRO de `directory` (carpeta de un workspace)
    y la marca como activa de ESE workspace. Las geometrias dibujadas son datos del usuario."""
    probe = load_region(json.dumps({"type": "Feature", "properties": {}, "geometry": geometry}))
    name = slug(name) or "aoi_dibujada"
    directory.mkdir(parents=True, exist_ok=True)
    p = directory / f"{name}.geojson"
    p.write_text(json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"nombre": name}, "geometry": probe["geometry"]}]}),
        encoding="utf-8")
    ctx = load_context(workspace)
    ctx["aoi"] = {"kind": "drawn", "path": str(p), "region_filter": "", "name": name, "workspace": workspace,
                  "bbox": probe["bbox"], "area_km2": probe["area_km2"], "features": probe["features"]}
    _write_context(ctx, workspace)
    return {**probe, "path": str(p)}


def clear_aoi(workspace: str = "") -> None:
    ctx = load_context(workspace)
    ctx["aoi"] = None
    _write_context(ctx, workspace)


def set_asset(asset: str, workspace: str = "") -> dict[str, Any]:
    asset = (asset or "").strip()
    if asset and not re.match(r"^[A-Za-z0-9_\-./]{3,300}$", asset):
        raise ValueError("el ID del asset solo admite letras, digitos, '_', '-', '.' y '/'")
    ctx = load_context(workspace)
    ctx["asset"] = asset
    return _write_context(ctx, workspace)
