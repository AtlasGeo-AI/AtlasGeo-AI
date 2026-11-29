# ==============================================================================
# SCRIPT_ID: gee_index_composite
# DESCRIPTION: Compuesto sin nubes de un indice espectral (NDVI, NDWI, NBR...) de cualquier coleccion optica
#   del catalogo de GEE, recortado al area: una banda con el indice reducido en el periodo (mediana por defecto).
# INPUTS: {"collection": "str id de GEE", "index": "str", "date_start": "AAAA-MM-DD", "date_end": "AAAA-MM-DD",
#   "max_cloud": "float %", "reducer": "median|mean|min|max", "cloud_method": "auto|qa|cloudscore"}
# OUTPUTS: {"EXPORT": "ee.Image de una banda con el indice", "result": "dict con escenas usadas"}
# DEPENDENCIES: [earthengine-api]
# EPSG_TARGET: dinamico (lo fija gee_export con crs)
# PARAMS: [
#   {"name": "collection", "type": "string", "default": "COPERNICUS/S2_SR_HARMONIZED", "description": "Id de una coleccion optica del catalogo de GEE (gee_catalog) o asset propio"},
#   {"name": "index", "type": "string", "default": "ndvi", "choices": ["ndvi", "ndwi", "mndwi", "ndmi", "nbr", "savi", "evi"], "description": "Indice espectral"},
#   {"name": "date_start", "type": "string", "required": true, "description": "Inicio del periodo (AAAA-MM-DD)"},
#   {"name": "date_end", "type": "string", "required": true, "description": "Fin del periodo, excluido (AAAA-MM-DD)"},
#   {"name": "max_cloud", "type": "number", "default": 30, "description": "Nubes maximas de la escena (%)"},
#   {"name": "reducer", "type": "string", "default": "median", "choices": ["median", "mean", "min", "max"], "description": "Como se combinan las escenas"},
#   {"name": "cloud_method", "type": "string", "default": "auto", "choices": ["auto", "qa", "cloudscore"], "description": "Mascara de nubes"}]
# ==============================================================================

REDUCERS = {"median": lambda c: c.median(), "mean": lambda c: c.mean(), "min": lambda c: c.min(), "max": lambda c: c.max()}


def need(name):
    value = PARAMS.get(name)
    if value in (None, ""):
        raise ValueError(f"Falta el parametro '{name}'.")
    return value


if AOI is None:
    raise ValueError("Esta receta necesita el area: pasa region o bbox.")
reducer = PARAMS.get("reducer", "median")
if reducer not in REDUCERS:
    raise ValueError(f"reducer debe ser uno de {', '.join(REDUCERS)}.")
index = PARAMS.get("index", "ndvi")
col = gee.collection(PARAMS.get("collection", "COPERNICUS/S2_SR_HARMONIZED"), need("date_start"), need("date_end"),
                     max_cloud=PARAMS.get("max_cloud", 30), cloud_method=PARAMS.get("cloud_method", "auto"))
scenes = col.size().getInfo()
if scenes == 0:
    raise ValueError("No hay escenas para el area y el periodo: amplia las fechas o sube max_cloud.")
EXPORT = REDUCERS[reducer](col.map(lambda img: gee.index(img, index))).clip(AOI)
result = {"scenes": scenes, "index": index, "reducer": reducer}
