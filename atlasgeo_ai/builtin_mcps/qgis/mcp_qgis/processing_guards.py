"""Guardas y utilidades de ``run_processing``: carga de salidas, recorte enorme, distancias en grados y orden de la busqueda.

Son ayudas: si no se puede calcular una estimacion (CRS, tamano), el algoritmo sigue."""

import logging
import os
from typing import Any

from atlasgeo_ai.builtin_mcps.qgis.mcp_qgis import connection, headless, snippet_runner

logger = logging.getLogger(__name__)


_LOADABLE_EXT = {".tif", ".tiff", ".gpkg", ".shp", ".geojson", ".json", ".vrt", ".img", ".dat", ".jp2", ".nc", ".asc", ".kml", ".csv"}


async def load_outputs(response: Any, algorithm: str, limit: int = 6) -> list[dict]:
    """Carga en el proyecto los archivos que produjo el algoritmo (para que el usuario VEA el resultado). Sin una QGIS
    abierta (se proceso sin la ventana) no hay mapa donde cargarlos: los archivos quedan en disco."""
    out = response.get("output") if isinstance(response, dict) else None
    loaded: list[dict] = []
    if not isinstance(out, dict) or response.get("mode") == headless.MODE_TAG:
        return loaded
    base = algorithm.split(":")[-1]
    for key, value in out.items():
        if len(loaded) >= limit:
            break
        path = str(value)
        if os.path.isfile(path) and os.path.splitext(path)[1].lower() in _LOADABLE_EXT:
            try:
                res = await connection.send("load_layer_from_path", {"path": path, "name": f"{base}_{key}"})
            except Exception as exc:  # noqa: BLE001 - cargar es un extra: nunca rompe el resultado
                res = {"error": str(exc)}
            loaded.append({"output": key, "path": path, **({"layer_id": res.get("layer_id")} if isinstance(res, dict) and res.get("layer_id") else {"load_error": str(res)[:160]})})
    return loaded


_MAX_OUTPUT_GB = float(os.getenv("QGIS_MCP_MAX_OUTPUT_GB", "2") or 2)
# Algoritmos de GDAL que pasan FORMULA a gdal_calc por la linea de comandos.
_GDAL_CALC = {"gdal:rastercalculator"}
_SHELL_REDIRECTS = ("<", ">")


def check_gdal_formula(algorithm: str, parameter: dict) -> None:
    """En Windows, QGIS lanza gdal_calc por la consola: un `<` o `>` en FORMULA se toma como redireccion, gdal_calc no
    escribe nada y QGIS responde exito sin salida. Se rechaza antes con la alternativa en funciones de numpy."""
    formula = str(parameter.get("FORMULA") or "")
    if os.name != "nt" or algorithm not in _GDAL_CALC or not any(c in formula for c in _SHELL_REDIRECTS):
        return
    raise RuntimeError(
        f"{algorithm}: en Windows FORMULA no puede llevar '<' ni '>' (la consola los toma como redireccion y no se "
        "crea la salida). Usa funciones de numpy: less(A,x), less_equal(A,x), greater(A,x), greater_equal(A,x), "
        "logical_and(...). Ejemplo de 5 clases: 1+greater_equal(A,0)+greater_equal(A,0.2)+greater_equal(A,0.4)"
        "+greater_equal(A,0.6).")


async def check_clip_size(algorithm: str, parameter: dict) -> None:
    """Rechaza un recorte por mascara cuyo raster de salida superaria `_MAX_OUTPUT_GB`.

    Con CROP_TO_CUTLINE, `gdal:cliprasterbymasklayer` genera un raster del tamano de la extension de la mascara,
    no de la del raster de entrada. La estimacion es una ayuda: si no se puede calcular, el recorte sigue."""
    if algorithm != "gdal:cliprasterbymasklayer" or not parameter.get("CROP_TO_CUTLINE", True):
        return
    if not isinstance(parameter.get("INPUT"), str) or not isinstance(parameter.get("MASK"), str):
        return
    try:
        est = (await snippet_runner.run_snippet(snippet_runner.build_snippet("estimate_clip", input=parameter["INPUT"], mask=parameter["MASK"]))).get("estimate")
    except Exception:  # noqa: BLE001 - la comprobacion es opcional: si falla se ejecuta sin ella
        logger.debug("No se pudo estimar el tamano del recorte; se ejecuta sin comprobarlo", exc_info=True)
        return
    if est and est.get("gb", 0) > _MAX_OUTPUT_GB:
        raise RuntimeError(
            f"Recorte rechazado: la extension de la mascara produciria un raster de ~{est['gb']:.1f} GB "
            f"({est['width']}x{est['height']} px), por encima del limite de {_MAX_OUTPUT_GB:g} GB "
            "(QGIS_MCP_MAX_OUTPUT_GB). Recorta antes la mascara a la extension del raster (native:clip o "
            "native:extractbyextent) o usa CROP_TO_CUTLINE=false."
        )


# Algoritmos cuyo parametro DISTANCE va en las unidades del CRS de INPUT.
_DISTANCE_ALGS = frozenset({
    "native:buffer", "native:multiringconstantbuffer", "native:singlesidedbuffer", "native:wedgebuffers",
    "native:taperedbuffer", "native:offsetline", "native:simplifygeometries", "native:densifygeometriesgivenaninterval",
})
# En un CRS geografico la distancia son grados (1 grado ~ 111 km): por encima de este valor casi siempre es un error de unidades.
_MAX_PLAUSIBLE_DEGREES = 1.0


async def check_geographic_distance(algorithm: str, parameter: dict, confirm_geographic: bool) -> None:
    """Exige reproyectar (o `confirm_geographic`) antes de un algoritmo de distancia sobre una capa en grados.

    La comprobacion es una ayuda: si no se puede leer el CRS de la capa, el algoritmo sigue."""
    dist = parameter.get("DISTANCE")
    if confirm_geographic or algorithm not in _DISTANCE_ALGS or not isinstance(dist, (int, float)) or isinstance(dist, bool):
        return
    if abs(dist) <= _MAX_PLAUSIBLE_DEGREES or not isinstance(parameter.get("INPUT"), str):
        return
    try:
        crs = await snippet_runner.run_snippet(snippet_runner.build_snippet("layer_crs", layer=parameter["INPUT"]))
    except Exception:  # noqa: BLE001 - la comprobacion es opcional: si falla se ejecuta sin ella
        logger.debug("No se pudo leer el CRS de %r; se ejecuta sin comprobarlo", parameter["INPUT"], exc_info=True)
        return
    if crs.get("geographic"):
        raise RuntimeError(
            f"{algorithm}: DISTANCE={dist} se interpretaria en GRADOS porque la capa de entrada esta en {crs.get('authid')} "
            "(coordenadas geograficas; 1 grado ~ 111 km). Reproyecta antes a un CRS proyectado (UTM de la zona, "
            "native:reprojectlayer) y repite, o pasa confirm_geographic=true si de verdad quieres grados."
        )


# Prioridad de los proveedores de algoritmos en los resultados de busqueda (menor = antes).
_PROVIDER_PRIORITY = {"native": 0, "qgis": 1, "gdal": 2, "grass": 3, "grass7": 3, "saga": 4}
_UNKNOWN_PROVIDER_PRIORITY = len(_PROVIDER_PRIORITY)


def prefer_native(res: Any) -> Any:
    """Ordena los resultados de busqueda para que los algoritmos nativos vayan antes que GDAL, GRASS y SAGA."""
    if not isinstance(res, list):
        return res

    def priority(alg: Any) -> int:
        provider = str(alg.get("id", "")).split(":")[0] if isinstance(alg, dict) else ""
        return _PROVIDER_PRIORITY.get(provider, _UNKNOWN_PROVIDER_PRIORITY)

    return sorted(res, key=priority)
