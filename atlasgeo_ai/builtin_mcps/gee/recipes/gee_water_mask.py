# ==============================================================================
# SCRIPT_ID: gee_water_mask
# DESCRIPTION: Superficie de agua del periodo por umbral de un indice de agua (MNDWI por defecto, NDWI si la
#   coleccion no tiene SWIR) sobre un compuesto sin nubes, recortada al area. Raster 1 = agua o, con vector=true,
#   poligonos de agua con su area en hectareas.
# INPUTS: {"collection": "str id de GEE", "date_start": "AAAA-MM-DD", "date_end": "AAAA-MM-DD", "max_cloud": "float %",
#   "index": "mndwi|ndwi", "threshold": "float", "vector": "bool", "min_area_ha": "float", "cloud_method": "auto|qa|cloudscore"}
# OUTPUTS: {"EXPORT": "ee.Image (1 = agua) o ee.FeatureCollection de poligonos con area_ha", "result": "dict"}
# DEPENDENCIES: [earthengine-api]
# EPSG_TARGET: dinamico (lo fija gee_export con crs; el area se mide en el elipsoide)
# PARAMS: [
#   {"name": "collection", "type": "string", "default": "COPERNICUS/S2_SR_HARMONIZED", "description": "Id de una coleccion optica del catalogo de GEE (gee_catalog) o asset propio"},
#   {"name": "date_start", "type": "string", "required": true, "description": "Inicio del periodo (AAAA-MM-DD)"},
#   {"name": "date_end", "type": "string", "required": true, "description": "Fin del periodo, excluido (AAAA-MM-DD)"},
#   {"name": "max_cloud", "type": "number", "default": 30, "description": "Nubes maximas de la escena (%)"},
#   {"name": "index", "type": "string", "default": "mndwi", "choices": ["mndwi", "ndwi"], "description": "Indice de agua"},
#   {"name": "threshold", "type": "number", "default": 0, "description": "Pixel con indice mayor que este valor = agua"},
#   {"name": "vector", "type": "boolean", "default": false, "description": "Devolver poligonos de agua en vez del raster"},
#   {"name": "min_area_ha", "type": "number", "default": 0, "description": "Con vector=true, descarta poligonos menores (ha)"},
#   {"name": "cloud_method", "type": "string", "default": "auto", "choices": ["auto", "qa", "cloudscore"], "description": "Mascara de nubes"}]
# ==============================================================================

M2_PER_HA = 10_000
MAX_VECTOR_PIXELS = 1e10


def need(name):
    value = PARAMS.get(name)
    if value in (None, ""):
        raise ValueError(f"Falta el parametro '{name}'.")
    return value


if AOI is None:
    raise ValueError("Esta receta necesita el area: pasa region o bbox.")
collection = PARAMS.get("collection", "COPERNICUS/S2_SR_HARMONIZED")
card = gee.card(collection)
index = PARAMS.get("index", "mndwi")
if index not in ("mndwi", "ndwi"):
    raise ValueError("index debe ser mndwi o ndwi.")
if index == "mndwi" and "swir" not in card["roles"]:
    index = "ndwi"                       # sin SWIR (p. ej. ortofotos con NIR) el agua se separa con verde y NIR
col = gee.collection(collection, need("date_start"), need("date_end"), max_cloud=PARAMS.get("max_cloud", 30),
                     cloud_method=PARAMS.get("cloud_method", "auto"))
scenes = col.size().getInfo()
if scenes == 0:
    raise ValueError("No hay escenas para el area y el periodo: amplia las fechas o sube max_cloud.")
water = col.map(lambda img: gee.index(img, index)).median().gt(float(PARAMS.get("threshold", 0))).rename("water").clip(AOI)
result = {"scenes": scenes, "index": index, "threshold": float(PARAMS.get("threshold", 0))}
if PARAMS.get("vector", False):
    scale = card.get("res_m") or 30
    polygons = water.selfMask().reduceToVectors(geometry=AOI, scale=scale, geometryType="polygon", eightConnected=False,
                                                labelProperty="water", maxPixels=MAX_VECTOR_PIXELS, bestEffort=True)
    polygons = polygons.map(lambda f: f.set("area_ha", f.geometry().area(1).divide(M2_PER_HA)))
    min_area = float(PARAMS.get("min_area_ha", 0))
    if min_area > 0:
        polygons = polygons.filter(ee.Filter.gte("area_ha", min_area))
    EXPORT = polygons
    result["vector_scale_m"] = scale
else:
    EXPORT = water
