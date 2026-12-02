# ==============================================================================
# SCRIPT_ID: tools_gee_keywords
# DESCRIPTION: Descripcion y palabras clave de un script de Earth Engine para el cerebro, sin LLM ni tokens. Manda lo
#   que escribe el usuario en el encabezado (primer comentario = descripcion; linea `// tags: a, b` = palabras clave);
#   lo que falte se completa leyendo el codigo con reglas fijas: sensor por la coleccion, indices por su nombre y la
#   operacion por la funcion de Earth Engine (clasificacion, vectorizado, tendencia...). Asi un script que trajo un
#   colega y nunca paso por AtlasGeo tambien se encuentra al buscar.
# INPUTS: {"code": "str script JS"}
# OUTPUTS: {"list": "palabras clave (las del usuario primero)"}
# DEPENDENCIES: []
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import re

RULES_VERSION = 2              # subirla al cambiar las reglas: el rastreo vuelve a leer todo una vez
HEADER_LINES = 30
TAGS_LINE = re.compile(r"^\s*//\s*(?:tags|palabras clave|keywords)\s*:\s*(.+)$", re.IGNORECASE)

# Coleccion (prefijo del id) o sensor de las tools de AtlasGeo -> palabras clave.
_SENSORS = (
    ("COPERNICUS/S2", "sentinel-2"), ("COPERNICUS/S1", "sentinel-1 radar sar"), ("COPERNICUS/S3", "sentinel-3"),
    ("COPERNICUS/S5P", "sentinel-5p atmosfera"), ("LANDSAT/LC09", "landsat-9"), ("LANDSAT/LC08", "landsat-8"),
    ("LANDSAT/LE07", "landsat-7"), ("LANDSAT/LT05", "landsat-5"), ("LANDSAT/LT04", "landsat-4"),
    ("MODIS/", "modis"), ("VIIRS", "viirs"), ("NOAA/VIIRS", "luces nocturnas"),
    ("USGS/SRTMGL1", "dem elevacion srtm"), ("NASA/NASADEM", "dem elevacion"), ("COPERNICUS/DEM", "dem elevacion"),
    ("JAXA/ALOS", "alos"), ("UCSB-CHG/CHIRPS", "precipitacion chirps"), ("NASA/GPM", "precipitacion gpm"),
    ("ECMWF/ERA5", "clima era5"), ("ESA/WorldCover", "cobertura worldcover"), ("GOOGLE/DYNAMICWORLD", "cobertura dynamic world"),
    ("JRC/GSW", "agua superficial"), ("nubes.sentinel2", "sentinel-2"), ("nubes.landsat89", "landsat-8 landsat-9"),
    ("nubes.landsat457", "landsat-4 landsat-5 landsat-7"),
)
# Nombres de indices: si aparecen en el codigo (variable, banda o clave de EXPORT) el script los calcula. Cada uno
# lleva su tema, para que se encuentre tambien cuando el usuario pide por lo que mide ("severidad de quema").
_INDICES = {
    "ndvi": "vegetacion", "gndvi": "vegetacion", "evi": "vegetacion", "savi": "vegetacion", "msavi": "vegetacion",
    "ndre": "vegetacion clorofila", "rvi": "vegetacion radar", "ndwi": "agua", "mndwi": "agua",
    "nbr": "quema incendio severidad", "dnbr": "quema incendio severidad", "ndmi": "humedad",
    "ndbi": "urbano construido", "ndsi": "nieve", "bsi": "suelo desnudo", "lst": "temperatura superficial",
}
# Funcion de Earth Engine -> operacion.
_OPERATIONS = (
    (r"smileRandomForest", "clasificacion supervisada random forest"), (r"smileCart", "clasificacion supervisada cart"),
    (r"smileSvm|libsvm", "clasificacion supervisada svm"), (r"smileGradientTreeBoost", "clasificacion supervisada gradient boost"),
    (r"smileNaiveBayes", "clasificacion supervisada naive bayes"), (r"ee\.Clusterer|wekaKMeans", "clasificacion no supervisada kmeans"),
    (r"\.classify\(", "clasificacion"), (r"errorMatrix|confusionMatrix", "matriz de confusion exactitud"),
    (r"reduceToVectors", "vectorizar"), (r"\.sample\(|sampleRegions", "muestreo"),
    (r"reduceRegions?\(", "estadistica zonal"), (r"ee\.Terrain|\.slope\(|Terrain\.products", "pendiente terreno"),
    (r"hillshade", "sombreado"), (r"linearFit|sensSlope|linearRegression", "tendencia regresion"),
    (r"TemporalSegmentation\.Ccdc", "ccdc cambios"), (r"LandTrendr", "landtrendr cambios"),
    (r"cobertura\.mosaico|qualityMosaic|\.mosaic\(", "mosaico"), (r"\.median\(", "mediana compuesto"),
    (r"cobertura\.mediana", "mediana compuesto"), (r"ui\.Chart", "grafico serie de tiempo"),
    (r"focal(Mean|Median|Max|Min|Mode)", "filtro focal"), (r"connectedPixelCount", "limpieza de pixeles"),
    (r"\.glcmTexture\(", "textura glcm"), (r"ee\.Kernel", "kernel convolucion"),
    (r"cumulativeCost|\.distance\(", "distancia"), (r"fastDistanceTransform", "distancia"),
)
_OPERATIONS_RE = tuple((re.compile(p), kw) for p, kw in _OPERATIONS)
_WORDS = re.compile(r"[A-Za-z0-9]+")


def user_tags(code: str) -> list[str]:
    """Palabras clave que el usuario escribio en el encabezado (`// tags: a, b`)."""
    for line in (code or "").splitlines()[:HEADER_LINES]:
        match = TAGS_LINE.match(line)
        if match:
            return [t.strip().lower() for t in re.split(r"[,;]", match.group(1)) if t.strip()]
    return []


def from_code(code: str) -> list[str]:
    """Palabras clave deducidas del codigo: sensores, indices y operaciones."""
    text = code or ""
    found: list[str] = []
    found += [kw for prefix, kw in _SENSORS if prefix in text]
    words = {w.lower() for w in _WORDS.findall(text)}
    for index, theme in _INDICES.items():
        if index in words:
            found += [index, theme]
    found += [kw for pattern, kw in _OPERATIONS_RE if pattern.search(text)]
    return list(dict.fromkeys(found))


def keywords(code: str) -> list[str]:
    """Las del usuario primero y despues las del codigo, sin repetir."""
    return list(dict.fromkeys(user_tags(code) + from_code(code)))
