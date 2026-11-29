# ==============================================================================
# SCRIPT_ID: gee_rgb_composite
# DESCRIPTION: Compuesto sin nubes en color verdadero (bandas red, green, blue en reflectancia) o falso color
#   (nir, red, green) de cualquier coleccion optica del catalogo de GEE, recortado al area.
# INPUTS: {"collection": "str id de GEE", "date_start": "AAAA-MM-DD", "date_end": "AAAA-MM-DD", "max_cloud": "float %",
#   "reducer": "median|mean|min|max", "combination": "true_color|false_color", "cloud_method": "auto|qa|cloudscore"}
# OUTPUTS: {"EXPORT": "ee.Image de 3 bandas en reflectancia", "result": "dict con escenas usadas"}
# DEPENDENCIES: [earthengine-api]
# EPSG_TARGET: dinamico (lo fija gee_export con crs)
# PARAMS: [
#   {"name": "collection", "type": "string", "default": "COPERNICUS/S2_SR_HARMONIZED", "description": "Id de una coleccion optica del catalogo de GEE (gee_catalog) o asset propio"},
#   {"name": "date_start", "type": "string", "required": true, "description": "Inicio del periodo (AAAA-MM-DD)"},
#   {"name": "date_end", "type": "string", "required": true, "description": "Fin del periodo, excluido (AAAA-MM-DD)"},
#   {"name": "max_cloud", "type": "number", "default": 30, "description": "Nubes maximas de la escena (%)"},
#   {"name": "reducer", "type": "string", "default": "median", "choices": ["median", "mean", "min", "max"], "description": "Como se combinan las escenas"},
#   {"name": "combination", "type": "string", "default": "true_color", "choices": ["true_color", "false_color"], "description": "Color verdadero (red, green, blue) o falso color (nir, red, green)"},
#   {"name": "cloud_method", "type": "string", "default": "auto", "choices": ["auto", "qa", "cloudscore"], "description": "Mascara de nubes"}]
# ==============================================================================

REDUCERS = {"median": lambda c: c.median(), "mean": lambda c: c.mean(), "min": lambda c: c.min(), "max": lambda c: c.max()}
COMBINATIONS = {"true_color": ["red", "green", "blue"], "false_color": ["nir", "red", "green"]}


def need(name):
    value = PARAMS.get(name)
    if value in (None, ""):
        raise ValueError(f"Falta el parametro '{name}'.")
    return value


if AOI is None:
    raise ValueError("Esta receta necesita el area: pasa region o bbox.")
collection = PARAMS.get("collection", "COPERNICUS/S2_SR_HARMONIZED")
reducer = PARAMS.get("reducer", "median")
combination = PARAMS.get("combination", "true_color")
if reducer not in REDUCERS:
    raise ValueError(f"reducer debe ser uno de {', '.join(REDUCERS)}.")
if combination not in COMBINATIONS:
    raise ValueError(f"combination debe ser uno de {', '.join(COMBINATIONS)}.")
bands = COMBINATIONS[combination]
missing = [b for b in bands if b not in gee.card(collection)["roles"]]
if missing:
    raise ValueError(f"{collection} no tiene bandas para {missing}: elige otra coleccion o combinacion.")
col = gee.collection(collection, need("date_start"), need("date_end"), max_cloud=PARAMS.get("max_cloud", 30),
                     cloud_method=PARAMS.get("cloud_method", "auto"))
scenes = col.size().getInfo()
if scenes == 0:
    raise ValueError("No hay escenas para el area y el periodo: amplia las fechas o sube max_cloud.")
EXPORT = REDUCERS[reducer](col.select(bands)).clip(AOI)
result = {"scenes": scenes, "bands": bands, "reducer": reducer}
