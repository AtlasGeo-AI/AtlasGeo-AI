# ==============================================================================
# SCRIPT_ID: gee_annual_series
# DESCRIPTION: Serie anual de un indice espectral: una banda por anio (p. ej. ndvi_2020, ndvi_2021...) con el
#   compuesto sin nubes de cada anio, opcionalmente solo de unos meses (temporada), recortada al area. Sirve para
#   ver tendencias y cambios entre anios en un solo raster.
# INPUTS: {"collection": "str id de GEE", "index": "str", "year_start": "int", "year_end": "int", "month_start": "int 1-12",
#   "month_end": "int 1-12", "max_cloud": "float %", "reducer": "median|mean|min|max", "cloud_method": "auto|qa|cloudscore"}
# OUTPUTS: {"EXPORT": "ee.Image con una banda por anio", "result": "dict con escenas por anio"}
# DEPENDENCIES: [earthengine-api]
# EPSG_TARGET: dinamico (lo fija gee_export con crs)
# PARAMS: [
#   {"name": "collection", "type": "string", "default": "COPERNICUS/S2_SR_HARMONIZED", "description": "Id de una coleccion optica del catalogo de GEE (gee_catalog) o asset propio"},
#   {"name": "index", "type": "string", "default": "ndvi", "choices": ["ndvi", "ndwi", "mndwi", "ndmi", "nbr", "savi", "evi"], "description": "Indice espectral"},
#   {"name": "year_start", "type": "integer", "required": true, "description": "Primer anio"},
#   {"name": "year_end", "type": "integer", "required": true, "description": "Ultimo anio (incluido)"},
#   {"name": "month_start", "type": "integer", "default": 1, "description": "Primer mes de la temporada (1-12)"},
#   {"name": "month_end", "type": "integer", "default": 12, "description": "Ultimo mes de la temporada (1-12, incluido)"},
#   {"name": "max_cloud", "type": "number", "default": 30, "description": "Nubes maximas de la escena (%)"},
#   {"name": "reducer", "type": "string", "default": "median", "choices": ["median", "mean", "min", "max"], "description": "Como se combinan las escenas de cada anio"},
#   {"name": "cloud_method", "type": "string", "default": "auto", "choices": ["auto", "qa", "cloudscore"], "description": "Mascara de nubes"}]
# ==============================================================================

REDUCERS = {"median": lambda c: c.median(), "mean": lambda c: c.mean(), "min": lambda c: c.min(), "max": lambda c: c.max()}
MAX_YEARS = 50


def need_int(name):
    value = PARAMS.get(name)
    if value in (None, ""):
        raise ValueError(f"Falta el parametro '{name}'.")
    return int(value)


if AOI is None:
    raise ValueError("Esta receta necesita el area: pasa region o bbox.")
collection = PARAMS.get("collection", "COPERNICUS/S2_SR_HARMONIZED")
index = PARAMS.get("index", "ndvi")
reducer = PARAMS.get("reducer", "median")
if reducer not in REDUCERS:
    raise ValueError(f"reducer debe ser uno de {', '.join(REDUCERS)}.")
year_start, year_end = need_int("year_start"), need_int("year_end")
month_start, month_end = int(PARAMS.get("month_start", 1)), int(PARAMS.get("month_end", 12))
if not 0 <= year_end - year_start < MAX_YEARS:
    raise ValueError(f"year_end debe ser mayor o igual que year_start y cubrir menos de {MAX_YEARS} anios.")
if not (1 <= month_start <= 12 and 1 <= month_end <= 12):
    raise ValueError("month_start y month_end van de 1 a 12.")
layers, scenes = [], {}
for year in range(year_start, year_end + 1):
    col = gee.collection(collection, f"{year}-01-01", f"{year + 1}-01-01", max_cloud=PARAMS.get("max_cloud", 30),
                         cloud_method=PARAMS.get("cloud_method", "auto"))
    col = col.filter(ee.Filter.calendarRange(month_start, month_end, "month"))
    scenes[str(year)] = col.size()
    layers.append(REDUCERS[reducer](col.map(lambda img: gee.index(img, index))).rename(f"{index}_{year}"))
scenes = ee.Dictionary(scenes).getInfo()
empty = [y for y, n in scenes.items() if n == 0]
if empty:
    raise ValueError(f"Sin escenas en {', '.join(empty)}: amplia los meses o sube max_cloud.")
EXPORT = ee.Image.cat(layers).clip(AOI)
result = {"scenes_per_year": scenes, "index": index, "bands": [f"{index}_{y}" for y in range(year_start, year_end + 1)]}
