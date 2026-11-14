# ==============================================================================
# SCRIPT_ID: lidar_mcp_server
# DESCRIPTION: Servidor MCP para procesamiento de nubes de puntos LiDAR (LAS/LAZ).
#   Usa `laspy` como dependencia principal (portable, sin binarios nativos). PDAL
#   es OPCIONAL (grupo `lidar-pdal`, típicamente instalado vía conda, no pip): si
#   está presente, `classify_ground` lo usa automáticamente (motor "inteligente",
#   filtros reales SMRF/PMF/CSF); si no, degrada a la heurística de
#   grilla+umbral de laspy. OJO: SMRF/PMF/CSF NO son streamables: PDAL también
#   carga la nube en RAM para clasificar el suelo. Si `laspy`
#   y/o `rasterio` no están instalados, el servidor arranca igual (degradación
#   elegante) y cada tool devuelve un mensaje de error accionable en vez de un
#   ImportError crudo.
# INPUTS: {"path/input_path": "str ruta a archivo .las/.laz", "output_path": "str ruta de salida"}
# OUTPUTS: {"dict": "estadísticas/resultado por tool (ver docstrings)"}
# DEPENDENCIES: [laspy>=2.5.0, numpy>=1.26.0, rasterio>=1.3.0 (opcional, generate_dem), pdal>=3.4 (opcional, classify_ground via conda)]
# EPSG_TARGET: dynamic (se lee del header LAS cuando está presente)
# ==============================================================================
"""Servidor MCP de LiDAR (nubes de puntos LAS/LAZ).

`laspy` es la dependencia principal (portable, sin binarios nativos) y cubre
todas las tools incluso sin PDAL. PDAL es opcional: cuando está instalado
(normalmente vía `conda install -c conda-forge python-pdal`, ver grupo extra
`lidar-pdal` en pyproject.toml, NO instalable con pip en la mayoría de
entornos Windows), `classify_ground` lo detecta y USA AUTOMÁTICAMENTE
(`engine="auto"`, el default) porque sus filtros `filters.smrf`/`filters.pmf`
son muchísimo mejores que la heurística propia. IMPORTANTE: esos filtros NO
son streamables (PDAL los ejecuta en modo estándar, con la nube en memoria),
así que PDAL mejora la CALIDAD de la clasificación, no el uso de RAM; para
nubes que no caben en memoria hay que trabajar por zonas/teselas
(`classify_ml` por zonas, `generate_dem` por teselas). Sin PDAL, `classify_ground` y `generate_dem` siguen usando
heurísticas simples documentadas como tales (grilla + umbral de elevación
local), que NO reemplazan un SMRF/PMF completo.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import math
import os
from typing import Any

from mcp.server.fastmcp import FastMCP

from atlasgeo_ai.builtin_mcps import get_logger
from atlasgeo_ai.builtin_mcps.geo_env import use_bundled_geo_data

# PROJ_LIB/GDAL_DATA globales (PostgreSQL, QGIS...) rompen rasterio: usar sus datos propios.
use_bundled_geo_data()

# Logging centralizado en ~/.atlasgeo/logs/lidar.log (prohibido loguear dentro
# de builtin_mcps/, ver AGENTS.md).
log = get_logger("lidar-mcp", server_name="lidar")

mcp = FastMCP("LiDAR-Server")

# ------------------------------------------------------------------------------
# Degradación elegante: dependencias pesadas opcionales.
# ------------------------------------------------------------------------------
try:
    import numpy as np

    _NUMPY_AVAILABLE = True
except ImportError:  # pragma: no cover
    np = None  # type: ignore[assignment]
    _NUMPY_AVAILABLE = False

try:
    import laspy

    _LASPY_AVAILABLE = True
except ImportError:  # pragma: no cover
    laspy = None  # type: ignore[assignment]
    _LASPY_AVAILABLE = False

try:
    import rasterio
    from rasterio.transform import from_origin

    _RASTERIO_AVAILABLE = True
except ImportError:  # pragma: no cover
    rasterio = None  # type: ignore[assignment]
    from_origin = None  # type: ignore[assignment]
    _RASTERIO_AVAILABLE = False

# PDAL (opcional, "motor inteligente" de classify_ground): el paquete pip
# 'pdal' NO se puede instalar en la mayoría de entornos Windows via pip/uv
# porque requiere compilar contra la librería nativa libpdal (nmake/MSVC) ya
# instalada en el sistema. La vía soportada es `conda install -c conda-forge
# python-pdal` (ver grupo opcional `lidar-pdal` en pyproject.toml). El
# servidor arranca igual si falta: classify_ground degrada a la heurística de
# laspy y lo indica en el campo "method" del resultado.
try:
    import pdal
except ImportError:  # pragma: no cover
    pdal = None  # type: ignore[assignment]

# Alternativa sin el paquete pip: el ejecutable `pdal` (QGIS/OSGeo4W, conda o PATH) se usa por línea de comandos.
from atlasgeo_ai.builtin_mcps.lidar import pdal_cli  # noqa: E402

_PDAL_EXE = pdal_cli.find_pdal_exe()
_PDAL_AVAILABLE = pdal is not None or _PDAL_EXE is not None


_LASPY_ERROR = "Falta instalar 'laspy'. Instala el extra de LiDAR: `atlasgeo install extras lidar`."
_NUMPY_ERROR = "Falta instalar 'numpy'. Instala el extra de LiDAR: `atlasgeo install extras lidar`."
_RASTERIO_ERROR = "Falta instalar 'rasterio'. Instala el extra de LiDAR: `atlasgeo install extras lidar`."
_PDAL_ERROR = (
    "No se encontró PDAL (opcional). AtlasGeo usa el ejecutable `pdal` si existe en QGIS/OSGeo4W, conda o el PATH "
    "(o indícalo con la variable ATLASGEO_PDAL_EXE); el paquete pip 'pdal' no se instala en Windows sin libpdal nativo. "
    "Opciones: instalar QGIS/OSGeo4W (incluye pdal.exe) o `conda install -c conda-forge pdal python-pdal`."
)

# Umbral de puntos a partir del cual `classify_ground` AVISA (engine_note) de que la nube es grande.
# Con PDAL disponible se prefiere PDAL siempre (mejor algoritmo: SMRF/PMF/CSF), no por memoria: esos
# filtros NO son streamables y PDAL también carga la nube en RAM (`laspy.read` también). El umbral solo
# decide cuándo recomendar trabajar por zonas/teselas. Configurable por env PDAL_THRESHOLD_POINTS.
PDAL_THRESHOLD_POINTS = int(os.getenv("PDAL_THRESHOLD_POINTS", "5000000"))

# Valor «sin dato» único de los GeoTIFF del módulo (definido en pdal_cli).
NODATA = pdal_cli.NODATA

# Tope de celdas de una grilla densa en RAM (float64 x varios arrays). Por encima se deriva al modo por teselas
# (DEM) o se devuelve un error accionable (CHM, vegetación). Configurable por env ATLASGEO_LIDAR_MAX_GRID_CELLS.
try:
    MAX_GRID_CELLS = int(os.getenv("ATLASGEO_LIDAR_MAX_GRID_CELLS", "50000000"))
except ValueError:  # pragma: no cover
    MAX_GRID_CELLS = 50_000_000
# Tope de puntos del kNN exacto (cKDTree en RAM) y del kNN aproximado en Python puro (sin scipy).
MAX_KNN_POINTS = int(os.getenv("ATLASGEO_LIDAR_MAX_KNN_POINTS", "30000000"))
MAX_KNN_POINTS_NO_SCIPY = 200_000
# Iteraciones máximas del relleno de huecos del MDT por dilatación (cada una recorre toda la grilla).
MAX_FILL_ITER = 50
# Tope de puntos de la vista previa (se envían como JSON al navegador).
MAX_PREVIEW_POINTS = 1_000_000
# Tope de teselas del modo por teselas (una extensión absurda por coordenadas atípicas daría millones).
MAX_TILES = 50_000

_same_file = pdal_cli.same_file

# Nombres ASPRS estándar de clase LAS (subconjunto más común).
_ASPRS_CLASSES = {
    0: "created_never_classified",
    1: "unclassified",
    2: "ground",
    3: "low_vegetation",
    4: "medium_vegetation",
    5: "high_vegetation",
    6: "building",
    7: "low_point_noise",
    9: "water",
    17: "bridge_deck",
    18: "high_noise",
}


def _missing_deps() -> list[str]:
    missing = []
    if not _LASPY_AVAILABLE:
        missing.append(_LASPY_ERROR)
    if not _NUMPY_AVAILABLE:
        missing.append(_NUMPY_ERROR)
    return missing


def _grid_index(x: "np.ndarray", y: "np.ndarray", cell_size: float) -> tuple["np.ndarray", int, float, float]:
    """Asigna cada punto (x,y) a una celda de grilla de tamaño `cell_size`.

    Devuelve (id_celda_por_punto, n_columnas, minx, miny).
    """
    minx, miny = float(x.min()), float(y.min())
    ix = np.floor((x - minx) / cell_size).astype(np.int64)
    iy = np.floor((y - miny) / cell_size).astype(np.int64)
    ncols = int(ix.max()) + 1
    nrows = int(iy.max()) + 1
    if ncols * nrows >= 2**62:
        raise ValueError(f"cell_size={cell_size:g} es demasiado pequeño para la extensión de la nube "
                         f"({ncols} x {nrows} celdas): sube cell_size.")
    cell_id = iy * ncols + ix
    return cell_id, ncols, minx, miny


def _read_las(path: str):
    """laspy.read con un error CLARO si el archivo es .laz y no hay backend de compresión.

    Sin `lazrs`/`laszip` laspy no puede leer .laz (aunque PDAL no tenga nada que ver): el
    mensaje original ("No LazBackend selected") confunde y suele atribuirse a PDAL.
    """
    if str(path).lower().endswith(".laz") and not laspy.LazBackend.detect_available():
        raise RuntimeError(
            "No se puede leer un .laz: falta el backend de compresión de laspy (lazrs). Instálalo con "
            "`atlasgeo install extras lidar`. PDAL NO es necesario para esto."
        )
    return pdal_cli.read_las(path)


def _header_crs(path: str):
    """CRS del header LAS sin cargar la nube (None si no hay o no se puede leer)."""
    if not _LASPY_AVAILABLE:
        return None
    try:
        with pdal_cli.open_las(path) as reader:
            return reader.header.parse_crs()
    except Exception:  # noqa: BLE001
        return None


def _geographic_error(crs: Any, allow_geographic: bool, what: str = "cell_size/resolution") -> str | None:
    """Error accionable si el CRS es geográfico (grados): una celda de 1.0 serían ~111 km, no 1 m."""
    if allow_geographic or crs is None:
        return None
    try:
        if not bool(crs.is_geographic):
            return None
    except Exception:  # noqa: BLE001
        return None
    try:
        epsg = crs.to_epsg()
    except Exception:  # noqa: BLE001
        epsg = None
    label = f"EPSG:{epsg}" if epsg else "CRS geográfico"
    return (f"La nube está en un CRS geográfico ({label}, unidades en grados): {what} se interpretaría en grados "
            "(1.0 = ~111 km) y el resultado sería basura. Reproyecta la nube a un CRS proyectado en metros "
            "(p. ej. la zona UTM) o pasa allow_geographic=True si de verdad quieres celdas/distancias en grados.")


def _check_projected(path: str, allow_geographic: bool, what: str = "cell_size/resolution") -> str | None:
    """Valida (leyendo solo el header) que la nube esté en un CRS proyectado; devuelve el error o None."""
    if allow_geographic:
        return None
    return _geographic_error(_header_crs(path), allow_geographic, what)


def _header_cells(path: str, resolution: float) -> int | None:
    """Celdas de la grilla densa del bbox del header (cota superior de cualquier subconjunto de puntos)."""
    if not _LASPY_AVAILABLE or not resolution or resolution <= 0:
        return None
    try:
        with pdal_cli.open_las(path) as reader:
            h = reader.header
            cols = max(1, int(np.ceil((float(h.maxs[0]) - float(h.mins[0])) / resolution)))
            rows = max(1, int(np.ceil((float(h.maxs[1]) - float(h.mins[1])) / resolution)))
            return cols * rows
    except Exception:  # noqa: BLE001
        return None


def _atomic_replace(tmp: str, dst: str) -> None:
    os.replace(tmp, dst)


def _rm_quiet(path: str) -> None:
    try:
        os.remove(path)
    except OSError:
        pass


def _pos(v: Any) -> bool:
    """¿Es un número finito y > 0? (NaN, inf, 0, negativos y valores no numéricos dan False.)"""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return False
    return math.isfinite(f) and f > 0


@contextlib.contextmanager
def _atomic_out(path: str):
    """Entrega una ruta temporal junto a `path` (misma extensión: laspy decide LAS/LAZ por ella) y la mueve a `path`
    solo si el bloque termina bien: un fallo a medias nunca deja una salida truncada ni pisa una anterior."""
    folder, base = os.path.split(os.path.abspath(path))
    stem, ext = os.path.splitext(base)
    tmp = os.path.join(folder, f".{stem}.atlasgeo_part{ext}")
    try:
        yield tmp
        os.replace(tmp, path)
    except BaseException:
        _rm_quiet(tmp)
        raise


def _grid_cells_error(cells: int | None, what: str = "La grilla") -> str | None:
    """Error accionable si la grilla densa no cabe en RAM (`MAX_GRID_CELLS`); None si cabe o no se pudo estimar."""
    if cells is not None and cells > MAX_GRID_CELLS:
        return (f"{what} tendría {cells:,} celdas (> {MAX_GRID_CELLS:,}) y no cabe en RAM: sube resolution/cell_size, "
                "recorta la nube (clip_points) o procésala por teselas/zonas.")
    return None


def _las_info_impl(path: str) -> dict[str, Any]:
    """Lógica plana (sin async/MCP) de `las_info`, reutilizable por la WebUI.

    Ver docstring de la tool `las_info` para el contrato completo.
    """
    missing = _missing_deps()
    if missing:
        return {"error": "No se puede leer el archivo LiDAR. " + " ".join(missing)}
    if not os.path.isfile(path):
        return {"error": f"No existe el archivo: {path}"}

    try:
        # Solo header + histograma por bloques: nunca la nube entera en RAM (LAS de varios GB).
        if str(path).lower().endswith(".laz") and not laspy.LazBackend.detect_available():
            raise RuntimeError(
                "No se puede leer un .laz: falta el backend de compresión de laspy (lazrs). Instálalo con "
                "`atlasgeo install extras lidar`. PDAL NO es necesario para esto."
            )
        hist = np.zeros(256, dtype=np.int64)
        with pdal_cli.open_las(path) as reader:
            header = reader.header
            for chunk in reader.chunk_iterator(2_000_000):
                hist += np.bincount(np.asarray(chunk.classification, dtype=np.int64), minlength=256)[:256]
        class_histogram = {
            f"{c}_{_ASPRS_CLASSES.get(c, 'reserved_or_user_defined')}": int(n) for c, n in enumerate(hist) if n
        }

        epsg = None
        crs_wkt = None
        crs_obj = None
        crs_geographic = None
        try:
            crs = header.parse_crs()
            if crs is not None:
                crs_obj = crs
                epsg = crs.to_epsg()
                crs_wkt = crs.to_wkt()
                crs_geographic = bool(crs.is_geographic)
        except Exception as exc:  # noqa: BLE001
            log.warning(f"[lidar] no se pudo parsear CRS de {path}: {exc}")

        return {
            "path": path,
            "point_count": int(header.point_count),
            "point_format_id": int(header.point_format.id),
            "las_version": str(header.version),
            "bbox": {
                "min": [float(v) for v in header.mins],
                "max": [float(v) for v in header.maxs],
            },
            "epsg": epsg,
            "crs_wkt": crs_wkt,
            "crs_geographic": crs_geographic,
            "crs_warning": _geographic_error(crs_obj, False, "cualquier cell_size/resolution") if crs_geographic else None,
            "classification_histogram": class_histogram,
        }
    except Exception as exc:  # noqa: BLE001
        log.error(f"[lidar] error en las_info({path}): {exc}")
        return {"error": f"No se pudo leer '{path}': {exc}"}


@mcp.tool()
async def las_info(path: str) -> dict[str, Any]:
    """Inspecciona un archivo LAS/LAZ y devuelve sus metadatos principales.

    Úsala como primer paso antes de cualquier otra operación LiDAR: confirma
    que el archivo es legible y expone el número de puntos, el histograma de
    clases presentes (ASPRS), el bounding box 3D, el EPSG/CRS declarado en el
    header (si existe) y el formato de punto (point format id).
    """
    return await asyncio.to_thread(_las_info_impl, path)


def _estimate_point_count(path: str) -> int | None:
    """Cuenta puntos leyendo SOLO el header LAS (`laspy.open`, sin cargar la
    nube completa en memoria) — barato incluso para archivos muy grandes.
    Devuelve None si `laspy` no está disponible o el header no es legible."""
    if not _LASPY_AVAILABLE:
        return None
    try:
        with pdal_cli.open_las(path) as reader:
            return int(reader.header.point_count)
    except Exception:  # noqa: BLE001
        return None


def _classify_ground_laspy_impl(
    input_path: str,
    output_path: str,
    cell_size: float = 1.0,
    height_threshold: float = 0.5,
    allow_geographic: bool = False,
) -> dict[str, Any]:
    """Heurística simple de grilla + umbral local (motor 'laspy'). NO es un
    SMRF/PMF completo. Ver docstring de la tool `classify_ground`."""
    missing = _missing_deps()
    if missing:
        return {"error": "No se puede clasificar el suelo. " + " ".join(missing)}
    if not os.path.isfile(input_path):
        return {"error": f"No existe el archivo: {input_path}"}
    if _same_file(input_path, output_path):
        return {"error": "output_path no puede ser el mismo archivo de entrada (nunca se sobrescriben datos originales)."}
    if not _pos(cell_size):
        return {"error": "cell_size debe ser > 0."}
    geo = _check_projected(input_path, allow_geographic, "cell_size")
    if geo:
        return {"error": geo}

    try:
        las = _read_las(input_path)
        x = np.asarray(las.x, dtype=np.float64)
        y = np.asarray(las.y, dtype=np.float64)
        z = np.asarray(las.z, dtype=np.float64)

        cell_id, _, _, _ = _grid_index(x, y, cell_size)
        _, inverse, counts = np.unique(cell_id, return_inverse=True, return_counts=True)

        cell_min = np.full(counts.shape[0], np.inf)
        np.minimum.at(cell_min, inverse, z)
        local_min = cell_min[inverse]

        is_ground = (z - local_min) <= height_threshold
        classification = np.where(is_ground, 2, 1).astype(np.uint8)
        las.classification = classification

        os.makedirs(os.path.dirname(os.path.abspath(output_path)) or ".", exist_ok=True)
        with _atomic_out(output_path) as tmp_out:
            las.write(tmp_out)

        ground_count = int(is_ground.sum())
        total = int(len(z))
        return {
            "input_path": input_path,
            "output_path": output_path,
            "method": "heuristica_grilla_umbral_local",
            "engine": "laspy",
            "cell_size": cell_size,
            "height_threshold": height_threshold,
            "total_points": total,
            "ground_points": ground_count,
            "ground_pct": round(100.0 * ground_count / total, 2) if total else 0.0,
        }
    except Exception as exc:  # noqa: BLE001
        log.error(f"[lidar] error en classify_ground(laspy, {input_path}): {exc}")
        return {"error": f"Falló la clasificación de suelo: {exc}"}


def _classify_ground_pdal_impl(
    input_path: str,
    output_path: str,
    method: str = "smrf",
    cell: float = 1.0,
    slope: float = 0.15,
    window: float = 18.0,
    threshold: float = 0.5,
    scalar: float = 1.25,
    allow_geographic: bool = False,
) -> dict[str, Any]:
    """Clasifica el suelo con un filtro REAL de PDAL (motor 'pdal'): pipeline
    `readers.las -> filters.smrf|pmf|csf -> filters.stats -> writers.las`.

    Parámetros SMRF (`filters.smrf`, el método por defecto — Pingel et al.
    2013, "An improved simple morphological filter"):
    - `cell`: tamaño de celda (m) de la grilla morfológica.
    - `slope`: pendiente máxima del terreno esperada (m/m), controla cuánto
      puede "crecer" la superficie de suelo entre celdas vecinas.
    - `window`: tamaño máximo de ventana (m) del filtro morfológico; controla
      el tamaño de objetos (vegetación/edificios) que se pueden eliminar.
    - `threshold`: distancia vertical máxima (m) sobre la superficie inicial
      para que un punto siga considerándose suelo.
    - `scalar`: factor de escalado adicional sobre el umbral por iteración.

    Si `method="pmf"` (Progressive Morphological Filter, Zhang et al. 2003),
    se usa `filters.pmf` reinterpretando los mismos parámetros como
    `cell_size`/`slope`/`max_window_size`/`initial_distance`.

    Si `method="csf"` (Cloth Simulation Filter) se usa `filters.csf` con
    `resolution=cell` y `threshold` (`slope/window/scalar` no aplican).

    No requiere `laspy`/`numpy` para clasificar: PDAL lee/escribe el LAS por
    su cuenta. OJO: smrf/pmf/csf NO son streamables, PDAL carga la nube en
    memoria; no es una vía out-of-core (ver `PDAL_THRESHOLD_POINTS`).
    """
    if not _PDAL_AVAILABLE:
        return {"error": "No se puede clasificar el suelo con PDAL. " + _PDAL_ERROR}
    if not os.path.isfile(input_path):
        return {"error": f"No existe el archivo: {input_path}"}
    if method not in ("smrf", "pmf", "csf"):
        return {"error": "pdal_method debe ser 'smrf', 'pmf' o 'csf'."}
    if _same_file(input_path, output_path):
        return {"error": "output_path no puede ser el mismo archivo de entrada (nunca se sobrescriben datos originales)."}
    for pname, pval in (("cell_size", cell), ("pdal_window", window), ("pdal_scalar", scalar)):
        if not _pos(pval):
            return {"error": f"{pname} debe ser > 0."}
    if not (math.isfinite(slope) and slope >= 0 and math.isfinite(threshold) and threshold >= 0):
        return {"error": "pdal_slope y pdal_threshold deben ser >= 0."}
    geo = _check_projected(input_path, allow_geographic, "cell_size")
    if geo:
        return {"error": geo}

    try:
        if method == "smrf":
            classify_stage: dict[str, Any] = {
                "type": "filters.smrf",
                "cell": cell,
                "slope": slope,
                "window": window,
                "threshold": threshold,
                "scalar": scalar,
            }
            params_used = {"cell": cell, "slope": slope, "window": window, "threshold": threshold, "scalar": scalar}
        elif method == "csf":
            classify_stage = {"type": "filters.csf", "resolution": cell, "threshold": threshold, "smooth": True}
            params_used = {"resolution": cell, "threshold": threshold}
        else:
            classify_stage = {
                "type": "filters.pmf",
                "cell_size": cell,
                "slope": slope,
                "max_window_size": window,
                "initial_distance": threshold,
            }
            params_used = {"cell_size": cell, "slope": slope, "max_window_size": window, "initial_distance": threshold}

        os.makedirs(os.path.dirname(os.path.abspath(output_path)) or ".", exist_ok=True)
        pipeline_spec = {
            "pipeline": [
                {"type": "readers.las", "filename": input_path},
                classify_stage,
                # conteo por clase por estadística (no se materializa el array de puntos en Python)
                {"type": "filters.stats", "dimensions": "Classification", "count": "Classification"},
                {"type": "writers.las", "filename": output_path, "forward": "all"},
            ]
        }
        if pdal is not None:
            pipeline = pdal.Pipeline(json.dumps(pipeline_spec))
            executed = int(pipeline.execute())
            meta = pipeline.metadata
            if isinstance(meta, str):
                try:
                    meta = json.loads(meta)
                except ValueError:
                    meta = {}
            counts = pdal_cli.class_counts(meta if isinstance(meta, dict) else {})
            total = sum(counts.values()) or executed
            ground_count = counts.get(2, 0)
            backend = "python-pdal"
        else:
            counts = pdal_cli.class_counts(pdal_cli.run_pipeline(_PDAL_EXE, pipeline_spec))
            total = sum(counts.values())
            ground_count = counts.get(2, 0)
            backend = pdal_cli.pdal_version(_PDAL_EXE)

        return {
            "pdal_backend": backend,
            "input_path": input_path,
            "output_path": output_path,
            "method": f"PDAL filters.{method}",
            "engine": "pdal",
            "pdal_params": params_used,
            "total_points": total,
            "ground_points": ground_count,
            "ground_pct": round(100.0 * ground_count / total, 2) if total else 0.0,
        }
    except pdal_cli.PipelineCancelled:
        raise
    except Exception as exc:  # noqa: BLE001
        log.exception(f"[lidar] error en classify_ground(pdal, {input_path}): {exc}")
        return {"error": f"Falló la clasificación de suelo con PDAL: {exc}"}


def _classify_ground_impl(
    input_path: str,
    output_path: str,
    cell_size: float = 1.0,
    height_threshold: float = 0.5,
    engine: str = "auto",
    pdal_method: str = "smrf",
    pdal_slope: float = 0.15,
    pdal_window: float = 18.0,
    pdal_threshold: float = 0.5,
    pdal_scalar: float = 1.25,
    allow_geographic: bool = False,
) -> dict[str, Any]:
    """Lógica plana (sin async/MCP) de `classify_ground`, reutilizable por la
    WebUI. Elige AUTOMÁTICAMENTE el mejor motor disponible ("ser inteligente"
    sin que el usuario tenga que decidir):

    - `engine="auto"` (por defecto): usa PDAL (`filters.smrf`/`pmf`/`csf`, un
      filtro real, muy superior a la heurística) si está instalado; si no,
      degrada a la heurística de grilla+umbral de `laspy`. La preferencia por
      PDAL es por CALIDAD, no por memoria: esos filtros no son streamables y
      PDAL también carga la nube en RAM. Si la nube supera
      `PDAL_THRESHOLD_POINTS` puntos solo se AVISA (engine_note) y se
      recomienda trabajar por zonas/teselas.
    - `engine="pdal"`: fuerza PDAL (error claro si no está instalado).
    - `engine="laspy"`: fuerza la heurística de `laspy` (con aviso si la nube
      es grande para ese motor).

    Ver docstring de la tool `classify_ground` para el contrato completo.
    """
    if engine not in ("auto", "pdal", "laspy"):
        return {"error": "engine debe ser 'auto', 'pdal' o 'laspy'."}
    if pdal_method not in ("smrf", "pmf", "csf"):
        return {"error": "pdal_method debe ser 'smrf', 'pmf' o 'csf'."}
    if not os.path.isfile(input_path):
        return {"error": f"No existe el archivo: {input_path}"}
    if _same_file(input_path, output_path):
        return {"error": "output_path no puede ser el mismo archivo de entrada (nunca se sobrescriben datos originales)."}

    point_count = _estimate_point_count(input_path)
    large_cloud = point_count is not None and point_count > PDAL_THRESHOLD_POINTS
    engine_note: str | None = None

    if engine == "pdal":
        if not _PDAL_AVAILABLE:
            return {"error": "engine='pdal' solicitado pero PDAL no está disponible. "
                     "SIN PDAL sí puedes clasificar: llama de nuevo con engine='auto' (o sin indicar engine) y "
                     "se usa la heurística de laspy. " + _PDAL_ERROR}
        use_pdal = True
    elif engine == "laspy":
        use_pdal = False
        if large_cloud:
            engine_note = (
                f"{point_count} puntos supera el umbral de {PDAL_THRESHOLD_POINTS}: laspy carga toda la nube "
                "en RAM; el rendimiento puede ser pobre. Para nubes grandes clasifica por zonas (classify_ml / WebUI)."
            )
    else:  # auto
        use_pdal = _PDAL_AVAILABLE
        if use_pdal and large_cloud:
            engine_note = (
                f"Nube grande ({point_count} puntos > {PDAL_THRESHOLD_POINTS}): se usa PDAL por la calidad de "
                "SMRF/PMF, pero esos filtros NO son streamables: PDAL también carga la nube en RAM. Si falta "
                "memoria, clasifica por zonas (classify_ml / WebUI)."
            )
        elif not use_pdal and large_cloud:
            engine_note = (
                f"{point_count} puntos supera el umbral de {PDAL_THRESHOLD_POINTS} y PDAL no está "
                "disponible; laspy carga toda la nube en RAM y la heurística de grilla es poco fiable a esta "
                "escala. Instala PDAL (conda install -c conda-forge pdal) o clasifica por zonas."
            )

    if use_pdal:
        rep = _classify_ground_pdal_impl(
            input_path,
            output_path,
            method=pdal_method,
            cell=cell_size,
            slope=pdal_slope,
            window=pdal_window,
            threshold=pdal_threshold,
            scalar=pdal_scalar,
            allow_geographic=allow_geographic,
        )
    else:
        rep = _classify_ground_laspy_impl(input_path, output_path, cell_size, height_threshold, allow_geographic)

    if "error" not in rep:
        rep["point_count_estimate"] = point_count
        if engine_note:
            rep["engine_note"] = engine_note
    return rep


@mcp.tool()
async def classify_ground(
    input_path: str,
    output_path: str,
    cell_size: float = 1.0,
    height_threshold: float = 0.5,
    engine: str = "auto",
    pdal_method: str = "smrf",
    pdal_slope: float = 0.15,
    pdal_window: float = 18.0,
    pdal_threshold: float = 0.5,
    pdal_scalar: float = 1.25,
    allow_geographic: bool = False,
) -> dict[str, Any]:
    """Clasifica puntos de suelo (clase 2 ASPRS) eligiendo automáticamente el
    mejor motor disponible.

    - Si PDAL está instalado (`engine="auto"` o `"pdal"`), usa un filtro REAL
      de PDAL: `filters.smrf` (Simple Morphological Filter, por defecto),
      `filters.pmf` (`pdal_method="pmf"`) o `filters.csf` (`pdal_method="csf"`,
      Cloth Simulation: `cell_size` = resolución de la tela, `pdal_threshold`)
      — mucho más robusto ante outliers aislados y pendientes pronunciadas
      que la heurística propia. Parámetros del filtro: `pdal_slope` (m/m),
      `pdal_window` (m, ventana máxima), `pdal_threshold` (m) y `pdal_scalar`
      (solo SMRF); `cell_size` es la celda de la grilla morfológica.
    - Las distancias/celdas están en unidades del CRS: con una nube en grados
      (CRS geográfico) devuelve error salvo `allow_geographic=True`.
    - Si PDAL NO está instalado, degrada a una heurística simple de grilla +
      umbral local (`cell_size`/`height_threshold`): para cada celda toma la
      elevación mínima y marca como suelo lo que está a menos de
      `height_threshold` metros por encima. ADVERTENCIA: esto NO es un
      SMRF/PMF completo y puede fallar en pendientes pronunciadas, vegetación
      muy densa u outliers aislados clasificados erróneamente como suelo.
    - Para nubes muy grandes (> `PDAL_THRESHOLD_POINTS`, por defecto 5M
      puntos) solo se AVISA (`engine_note`): ni PDAL (smrf/pmf/csf no son
      streamables) ni laspy evitan cargar la nube en RAM; usa zonas/teselas.
    - `engine="pdal"`/`"laspy"` fuerza el motor (error claro si PDAL no está
      instalado y se fuerza `"pdal"`).

    El resultado indica qué motor se usó en `"method"` (`"PDAL filters.smrf"`,
    `"PDAL filters.pmf"` o `"heuristica_grilla_umbral_local"`) y, si aplica,
    un `"engine_note"` explicando por qué. Escribe el resultado en
    `output_path` (LAS/LAZ), nunca sobrescribe `input_path`.
    """
    return await asyncio.to_thread(
        _classify_ground_impl,
        input_path,
        output_path,
        cell_size,
        height_threshold,
        engine,
        pdal_method,
        pdal_slope,
        pdal_window,
        pdal_threshold,
        pdal_scalar,
        allow_geographic,
    )


def _point_density_impl(path: str, cell_size: float = 1.0, allow_geographic: bool = False) -> dict[str, Any]:
    """Lógica plana (sin async/MCP) de `point_density`, reutilizable por la WebUI.

    Ver docstring de la tool `point_density` para el contrato completo.
    """
    missing = _missing_deps()
    if missing:
        return {"error": "No se puede calcular densidad. " + " ".join(missing)}
    if not os.path.isfile(path):
        return {"error": f"No existe el archivo: {path}"}
    if not _pos(cell_size):
        return {"error": "cell_size debe ser > 0."}
    geo = _check_projected(path, allow_geographic, "cell_size (y la densidad en puntos/m²)")
    if geo:
        return {"error": geo}

    try:
        las = _read_las(path)
        x = np.asarray(las.x, dtype=np.float64)
        y = np.asarray(las.y, dtype=np.float64)

        cell_id, _, _, _ = _grid_index(x, y, cell_size)
        _, counts = np.unique(cell_id, return_counts=True)

        cell_area = cell_size * cell_size
        density = counts / cell_area

        return {
            "path": path,
            "cell_size": cell_size,
            "total_points": int(len(x)),
            "occupied_cells": int(counts.shape[0]),
            "density_points_per_m2": {
                "min": round(float(density.min()), 3),
                "max": round(float(density.max()), 3),
                "mean": round(float(density.mean()), 3),
                "std": round(float(density.std()), 3),
            },
        }
    except Exception as exc:  # noqa: BLE001
        log.error(f"[lidar] error en point_density({path}): {exc}")
        return {"error": f"Falló el cálculo de densidad: {exc}"}


@mcp.tool()
async def point_density(path: str, cell_size: float = 1.0, allow_geographic: bool = False) -> dict[str, Any]:
    """Calcula la densidad de puntos (puntos/m²) en una grilla sobre la nube LiDAR.

    Divide el área en celdas de `cell_size` metros de lado, cuenta los puntos
    por celda y devuelve estadísticas (mínimo, máximo, media y desviación) de
    puntos por m². Útil para detectar huecos de cobertura antes de generar un
    DEM o clasificar el suelo. Requiere CRS proyectado en metros (con grados
    devuelve error salvo `allow_geographic=True`).
    """
    return await asyncio.to_thread(_point_density_impl, path, cell_size, allow_geographic)


def _has_class_sample(path: str, classes: list[int], windows: int = 100, n: int = 20000) -> bool | None:
    """¿Hay puntos de esas clases? Revisa `windows` tramos repartidos por el archivo (≈2 M de puntos, segundos incluso en 7 GB)
    en vez de leerlo entero. None = no se pudo comprobar (no bloquea)."""
    try:
        with pdal_cli.open_las(path) as r:
            total = int(r.header.point_count)
            if total <= windows * n:
                return bool(np.isin(np.asarray(r.read().classification), classes).any())
            for k in range(windows):
                r.seek(int(total * (k + 0.5) / windows) - n // 2)
                if np.isin(np.asarray(r.read_points(n).classification), classes).any():
                    return True
            return False
    except Exception:  # noqa: BLE001
        return None


def _point_counts(path: str | Any, classes: list[int], x0: float, y_top: float, res: float, h: int, w: int,
                  chunked: bool = True) -> tuple[np.ndarray, np.ndarray]:
    """(puntos de `classes` por celda, puntos de cualquier clase por celda) en la rejilla de origen (x0, y_top).
    `path` puede ser una ruta (se lee por bloques, poca RAM) o un LasData ya leído."""
    ground = np.zeros(h * w, dtype=np.int32)
    every = np.zeros(h * w, dtype=np.int32)

    def add(x, y, cls):
        col = np.floor((x - x0) / res).astype(np.int64)
        row = np.floor((y_top - y) / res).astype(np.int64)
        ok = (col >= 0) & (col < w) & (row >= 0) & (row < h)
        idx = row[ok] * w + col[ok]
        every[:] += np.bincount(idx, minlength=h * w).astype(np.int32)
        g = np.isin(cls[ok], classes)
        ground[:] += np.bincount(idx[g], minlength=h * w).astype(np.int32)

    if isinstance(path, str):
        with pdal_cli.open_las(path) as r:
            for ch in r.chunk_iterator(4_000_000):
                pdal_cli.check_cancel()
                add(np.asarray(ch.x), np.asarray(ch.y), np.asarray(ch.classification))
    else:
        add(np.asarray(path.x), np.asarray(path.y), np.asarray(path.classification))
    return ground.reshape(h, w), every.reshape(h, w)


def _postprocess_dem(dem: np.ndarray, ground: np.ndarray, every: np.ndarray, res: float, nod: float,
                     clean_objects: bool, clean_max_slope: float, fill_gaps: bool) -> tuple[np.ndarray, dict[str, Any]]:
    """Retoques del MDT por malla: alisa huellas de edificios (dem_clean) y rellena con superficie suave los huecos sin
    suelo, dejando sin dato lo que queda fuera de la cobertura del vuelo (dem_gaps). Requiere scipy (ImportError)."""
    from atlasgeo_ai.builtin_mcps.lidar import dem_clean, dem_gaps

    info: dict[str, Any] = {}
    if clean_objects:
        dem, info["object_traces"] = dem_clean.clean_object_traces(dem, ground, res, nod, max_slope_deg=clean_max_slope,
                                                                   tick=pdal_cli.check_cancel)
    if fill_gaps:
        dem, info["gaps"] = dem_gaps.fill_gaps_smooth(dem, ground, res, nod, count_all=every, tick=pdal_cli.check_cancel)
    valid = (dem != nod) & np.isfinite(dem)
    info["ground_spacing_m"] = dem_gaps.ground_spacing(ground, valid, res)
    return dem, info


def _clean_dem_file(input_path: str, output_path: str, classes: list[int], resolution: float,
                    max_slope_deg: float = 8.0, clean_objects: bool = True, fill_gaps: bool = True) -> dict[str, Any]:
    """Retoca en el sitio el MDT (ver _postprocess_dem). Cuenta los puntos por celda recorriendo la nube por bloques (poca
    RAM) y respeta la cancelación del Job. La escritura es ATÓMICA (archivo temporal + os.replace): si algo falla,
    `output_path` queda intacto. Requiere scipy (ImportError si falta)."""
    with rasterio.open(output_path) as ds:
        dem, prof, tr = ds.read(1), ds.profile, ds.transform
        nod = ds.nodata if ds.nodata is not None else NODATA
    h, w = dem.shape
    ground, every = _point_counts(input_path, classes, tr.c, tr.f, resolution, h, w)
    fixed, stats = _postprocess_dem(dem, ground, every, resolution, nod, clean_objects, max_slope_deg, fill_gaps)
    prof.update(dtype="float32", nodata=nod)
    if not prof.get("tiled"):
        prof.pop("blockxsize", None)
        prof.pop("blockysize", None)
    tmp_out = output_path + ".clean.tmp.tif"
    try:
        with rasterio.open(tmp_out, "w", **prof) as dst:
            dst.write(fixed, 1)
        _atomic_replace(tmp_out, output_path)
    except BaseException:
        _rm_quiet(tmp_out)
        raise
    return stats


def _dem_tin_pdal_impl(input_path: str, output_path: str, resolution: float, classes: list[int],
                       clean_objects: bool = True, clean_max_slope: float = 8.0, fill_gaps: bool = True) -> dict[str, Any]:
    """MDT por MALLA: PDAL filtra las clases pedidas, triangula (Delaunay/TIN) y rasteriza la malla a `resolution` m.
    Interpola de verdad entre puntos de suelo (sin huecos por celdas sin puntos), sin cargar la nube en RAM de Python.

    Todo se calcula sobre un archivo TEMPORAL junto a `output_path` y solo al terminar bien se reemplaza (os.replace):
    un fallo (o una cancelación) nunca borra ni deja a medias un GeoTIFF previo del usuario. Si falta scipy el TIN se
    conserva sin la limpieza de huellas (`object_traces` explica el motivo)."""
    limits = ",".join(f"Classification[{int(c)}:{int(c)}]" for c in classes)
    os.makedirs(os.path.dirname(os.path.abspath(output_path)) or ".", exist_ok=True)
    tmp_tif = output_path + ".tin.tmp.tif"
    spec = {"pipeline": [
        {"type": "readers.las", "filename": input_path},
        {"type": "filters.range", "limits": limits},
        {"type": "filters.delaunay"},
        {"type": "filters.faceraster", "resolution": float(resolution)},
        {"type": "writers.raster", "filename": tmp_tif, "gdaldriver": "GTiff", "data_type": "float32", "nodata": NODATA},
    ]}
    try:
        pdal_cli.run_pipeline(_PDAL_EXE, spec)
        try:                                     # el borde exterior de la malla se interpola sin vecinos: se recorta 1 celda
            from scipy import ndimage

            with rasterio.open(tmp_tif) as ds0:
                b0, prof0 = ds0.read(1), ds0.profile
                if not prof0.get("tiled"):
                    prof0.pop("blockxsize", None)
                    prof0.pop("blockysize", None)
                nod = ds0.nodata if ds0.nodata is not None else NODATA
            ok0 = b0 != nod
            trimmed = ndimage.binary_erosion(ok0, iterations=1, border_value=0)
            if trimmed.sum() > 0:
                b0 = np.where(trimmed, b0, nod).astype(b0.dtype)
                with rasterio.open(tmp_tif, "w", **prof0) as dst0:
                    dst0.write(b0, 1)
        except ImportError:
            pass
        post: dict[str, Any] = {}
        if clean_objects or fill_gaps:
            try:
                post = _clean_dem_file(input_path, tmp_tif, classes, resolution, clean_max_slope, clean_objects, fill_gaps)
            except ImportError as exc:           # sin scipy: se entrega el TIN sin retoques (no se descarta)
                post = {"object_traces": {"skipped": f"retoques del MDT omitidos: falta scipy ({exc})"}}
                log.warning(f"[lidar] {post['object_traces']['skipped']}")
        traces = post.get("object_traces")
        with rasterio.open(tmp_tif) as ds:
            band = ds.read(1, masked=True)
            valid = band.compressed()
            if not valid.size:
                raise RuntimeError("la malla no produjo celdas con datos")
            epsg = ds.crs.to_epsg() if ds.crs else None
            rep = {
                "input_path": input_path, "output_path": output_path, "surface": "dtm", "method": "tin-pdal",
                "resolution": resolution, "shape": [ds.height, ds.width], "epsg": epsg,
                "crs_warning": None if epsg else "El GeoTIFF no tiene CRS asignado (revisa el CRS de la nube).",
                "elevation_min": round(float(valid.min()), 3), "elevation_max": round(float(valid.max()), 3),
                "points_used": None, "object_traces": traces, "gaps": post.get("gaps"),
                "ground_spacing_m": post.get("ground_spacing_m"),
            }
        _atomic_replace(tmp_tif, output_path)
        return rep
    except Exception as exc:  # noqa: BLE001
        _rm_quiet(tmp_tif)                       # solo el temporal: el archivo previo del usuario no se toca
        if isinstance(exc, pdal_cli.PipelineCancelled):
            raise                                # cancelado por el usuario: no caer al promedio por celda
        return {"error": f"TIN con PDAL falló: {exc}"}
    except BaseException:
        _rm_quiet(tmp_tif)
        raise


def _generate_dem_impl(
    input_path: str,
    output_path: str,
    resolution: float = 1.0,
    surface: str = "dtm",
    classes: list[int] | None = None,
    method: str = "auto",
    clean_objects: bool = True,
    clean_max_slope: float = 8.0,
    fill_gaps: bool = True,
) -> dict[str, Any]:
    """Lógica plana (sin async/MCP) de `generate_dem`, reutilizable por la WebUI.
    `clean_objects` (solo MDT con malla TIN): alisa las huellas de edificios/objetos (ver dem_clean).
    `fill_gaps` (solo MDT con malla TIN): rellena con superficie suave los huecos sin suelo y deja sin dato lo que queda
    fuera de la cobertura del vuelo (ver dem_gaps).

    Ver docstring de la tool `generate_dem` para el contrato completo.
    `method`: "tin" = malla Delaunay + rasterizado con PDAL (solo DTM; error si no hay PDAL o puntos), "mean" = promedio por
    celda (sin interpolar), "auto" (defecto) = TIN si PDAL está disponible y hay puntos, si no promedio por celda.
    `classes`: si se indica, SOLO esas clases ASPRS entran en la superficie (estricto: sin fallback a todos los puntos;
    error si ninguna existe). Con None se mantiene el comportamiento clásico (DTM = clase 2, o todo si no hay suelo).
    """
    missing = _missing_deps()
    if missing:
        return {"error": "No se puede generar el DEM. " + " ".join(missing)}
    if not _RASTERIO_AVAILABLE:
        return {"error": "No se puede generar el DEM (GeoTIFF). " + _RASTERIO_ERROR}
    if surface not in ("dtm", "dsm"):
        return {"error": "surface debe ser 'dtm' o 'dsm'."}
    if not os.path.isfile(input_path):
        return {"error": f"No existe el archivo: {input_path}"}
    if method not in ("auto", "tin", "mean"):
        return {"error": "method debe ser 'auto', 'tin' o 'mean'."}
    if not _pos(resolution):
        return {"error": "resolution debe ser > 0."}
    if _same_file(input_path, output_path):
        return {"error": "output_path no puede ser el mismo archivo de entrada (nunca se sobrescriben datos originales)."}
    cells = _header_cells(input_path, resolution)
    if cells is not None and cells > MAX_GRID_CELLS:
        # la grilla densa no cabe en RAM: se procesa por teselas (RAM acotada) en vez de reventar la memoria
        rep = _generate_dem_tiled_impl(input_path, output_path, resolution, surface, list(classes) if classes else None,
                                       clean_objects=clean_objects, clean_max_slope=clean_max_slope, fill_gaps=fill_gaps)
        if "error" not in rep:
            rep["engine_note"] = (f"La grilla ({cells:,} celdas) supera el tope de {MAX_GRID_CELLS:,}: se generó por "
                                  "teselas (puede haber diferencias mínimas en los bordes de las teselas).")
        return rep

    if surface == "dtm" and method != "mean":
        if _PDAL_EXE is None:
            if method == "tin":
                return {"error": "method='tin' requiere PDAL. " + _PDAL_ERROR}
        else:
            tin = _dem_tin_pdal_impl(input_path, output_path, resolution, list(classes) if classes else [2], clean_objects,
                                   clean_max_slope, fill_gaps)
            if "error" not in tin or method == "tin":
                return tin
            log.warning(f"[lidar] {tin['error']}; se usa el promedio por celda")

    try:
        pdal_cli.check_cancel()
        las = _read_las(input_path)
        x_all = np.asarray(las.x, dtype=np.float64)
        y_all = np.asarray(las.y, dtype=np.float64)
        z_all = np.asarray(las.z, dtype=np.float64)
        pdal_cli.check_cancel()

        if classes:
            sel_mask = np.isin(np.asarray(las.classification), list(classes))
            if not sel_mask.any():
                return {"error": f"La nube no tiene puntos de las clases {sorted(classes)}. "
                                 "Clasifica el suelo primero o elige otras clases visibles."}
            x, y, z = x_all[sel_mask], y_all[sel_mask], z_all[sel_mask]
        elif surface == "dtm":
            ground_mask = np.asarray(las.classification) == 2
            if not ground_mask.any():
                log.warning(
                    f"[lidar] {input_path} no tiene puntos clase 2 (ground); "
                    "usando todos los puntos para el DTM. Corre classify_ground primero."
                )
                ground_mask = np.ones_like(x_all, dtype=bool)
            x, y, z = x_all[ground_mask], y_all[ground_mask], z_all[ground_mask]
        else:
            x, y, z = x_all, y_all, z_all

        minx, maxx = float(x.min()), float(x.max())
        miny, maxy = float(y.min()), float(y.max())
        cols = max(1, int(np.ceil((maxx - minx) / resolution)))
        rows = max(1, int(np.ceil((maxy - miny) / resolution)))

        col_idx = np.clip(((x - minx) / resolution).astype(np.int64), 0, cols - 1)
        row_idx = np.clip(((maxy - y) / resolution).astype(np.int64), 0, rows - 1)  # fila 0 = norte
        cell_id = row_idx * cols + col_idx

        pdal_cli.check_cancel()
        arr = np.full(rows * cols, -9999.0, dtype=np.float64)
        if surface == "dsm":
            np.maximum.at(arr, cell_id, z)
            filled_ids = np.unique(cell_id)
        else:
            sums = np.zeros(rows * cols, dtype=np.float64)
            counts = np.zeros(rows * cols, dtype=np.int64)
            np.add.at(sums, cell_id, z)
            np.add.at(counts, cell_id, 1)
            filled_ids = np.unique(cell_id)
            arr[filled_ids] = sums[filled_ids] / counts[filled_ids]

        dem = arr.reshape(rows, cols).astype(np.float32)

        epsg = None
        crs = None
        try:
            crs = las.header.parse_crs()
            if crs is not None:
                epsg = crs.to_epsg()
        except Exception as exc:  # noqa: BLE001
            log.warning(f"[lidar] no se pudo parsear CRS para generate_dem: {exc}")

        transform = from_origin(minx, maxy, resolution, resolution)
        os.makedirs(os.path.dirname(os.path.abspath(output_path)) or ".", exist_ok=True)
        with _atomic_out(output_path) as tmp_out:
            with rasterio.open(
                tmp_out,
                "w",
                driver="GTiff",
                height=rows,
                width=cols,
                count=1,
                dtype="float32",
                crs=crs,
                transform=transform,
                nodata=-9999.0,
            ) as dst:
                dst.write(dem, 1)

        valid = dem[dem != -9999.0]
        return {
            "input_path": input_path,
            "output_path": output_path,
            "surface": surface,
            "resolution": resolution,
            "shape": [rows, cols],
            "epsg": epsg,
            "crs_warning": None if epsg else "No se encontró CRS en el header LAS; el GeoTIFF se escribió sin CRS asignado.",
            "elevation_min": round(float(valid.min()), 3) if valid.size else None,
            "elevation_max": round(float(valid.max()), 3) if valid.size else None,
            "points_used": int(len(x)),
        }
    except pdal_cli.PipelineCancelled:
        raise
    except Exception as exc:  # noqa: BLE001
        log.error(f"[lidar] error en generate_dem({input_path}): {exc}")
        return {"error": f"Falló la generación del DEM: {exc}"}


def _generate_dem_tiled_impl(
    input_path: str,
    output_path: str,
    resolution: float = 1.0,
    surface: str = "dtm",
    classes: list[int] | None = None,
    tile_m: float = 500.0,
    progress: Any = None,
    clean_objects: bool = True,
    clean_max_slope: float = 8.0,
    fill_gaps: bool = True,
) -> dict[str, Any]:
    """MDT/DSM POR TESELAS (opcional): usa poca RAM porque cada tesela se lee, se calcula, se escribe en su ventana del
    GeoTIFF final y se libera. La rejilla es global (las teselas encajan exactas); cada tesela se calcula con un margen de
    puntos para que la malla TIN no se «corte» en el borde. Puede dejar diferencias mínimas en los bordes de las teselas
    respecto al cálculo de toda la nube (por eso NO es el modo por defecto)."""
    import shutil
    import tempfile

    from rasterio.windows import Window

    progress = progress or (lambda _m: None)
    missing = _missing_deps()
    if missing:
        return {"error": "No se puede generar el DEM. " + " ".join(missing)}
    if surface not in ("dtm", "dsm"):
        return {"error": "surface debe ser 'dtm' o 'dsm'."}
    if not os.path.isfile(input_path):
        return {"error": f"No existe el archivo: {input_path}"}
    if not _pos(resolution):
        return {"error": "resolution debe ser > 0."}
    if _same_file(input_path, output_path):
        return {"error": "output_path no puede ser el mismo archivo de entrada (nunca se sobrescriben datos originales)."}
    if not _pos(tile_m):
        tile_m = 500.0


    from atlasgeo_ai.builtin_mcps.lidar import ml_classify

    classes = list(classes) if classes else ([2] if surface == "dtm" else None)
    use_pdal = surface == "dtm" and _PDAL_EXE is not None
    try:
        with pdal_cli.open_las(input_path) as r:
            h = r.header
            minx, miny, maxx, maxy = float(h.mins[0]), float(h.mins[1]), float(h.maxs[0]), float(h.maxs[1])
            try:
                crs = h.parse_crs()
            except Exception:  # noqa: BLE001
                crs = None
        epsg = crs.to_epsg() if crs is not None else None
        cols = max(1, int(np.ceil((maxx - minx) / resolution)))
        rows = max(1, int(np.ceil((maxy - miny) / resolution)))
    except Exception as exc:  # noqa: BLE001 - archivo corrupto/vacío o extensión degenerada
        return {"error": f"No se pudo leer la cabecera de '{input_path}': {exc}"}
    # una tesela es una grilla densa en RAM: nunca más de MAX_GRID_CELLS celdas por tesela
    tile_cells = max(50, int(round(float(tile_m) / resolution)))
    tile_cells = min(tile_cells, max(50, int(math.isqrt(MAX_GRID_CELLS))))
    n_tiles = (-(-cols // tile_cells)) * (-(-rows // tile_cells))
    if n_tiles > MAX_TILES:
        return {"error": f"La extensión de la nube daría {n_tiles:,} teselas (> {MAX_TILES:,}): sube resolution "
                         "o recorta la nube (¿coordenadas atípicas en el LAS?)."}
    wins = []
    for r0 in range(0, rows, tile_cells):
        for c0 in range(0, cols, tile_cells):
            nc, nr = min(tile_cells, cols - c0), min(tile_cells, rows - r0)
            wins.append((c0, r0, nc, nr, minx + c0 * resolution, maxy - (r0 + nr) * resolution,
                         minx + (c0 + nc) * resolution, maxy - r0 * resolution))
    buf = max(10.0, 10.0 * resolution)
    boxes = {i: [w[4] - buf, w[5] - buf, w[6] + buf, w[7] + buf] for i, w in enumerate(wins)}
    tmp = tempfile.mkdtemp(prefix="atlasgeo_dem_tiles_")
    done = 0
    skipped: list[str] = []
    lo, hi = float("inf"), float("-inf")
    try:
        progress(f"Por teselas: {len(wins)} tesela(s) de ≈{tile_cells * resolution:g} m (malla {cols}×{rows})")
        files = ml_classify._split_zone_files(input_path, boxes, tmp, progress=progress)
        os.makedirs(os.path.dirname(os.path.abspath(output_path)) or ".", exist_ok=True)
        with rasterio.open(output_path, "w", driver="GTiff", height=rows, width=cols, count=1, dtype="float32", crs=crs,
                           transform=from_origin(minx, maxy, resolution, resolution), nodata=-9999.0, tiled=True,
                           blockxsize=256, blockysize=256, compress="deflate") as dst:
            for i, (c0, r0, nc, nr, x0, y0, x1, y1) in enumerate(wins):
                pdal_cli.check_cancel()
                progress("")
                path = files.get(i)
                if not path or not os.path.isfile(path):
                    continue
                arr = None
                if use_pdal:
                    tif = os.path.join(tmp, f"tile_{i}.tif")
                    limits = ",".join(f"Classification[{int(c)}:{int(c)}]" for c in classes)
                    mg = int(np.ceil(min(buf, 8.0) / resolution)) if (clean_objects or fill_gaps) else 0   # margen: ver el hueco entero
                    ox, oy, bw, bh = x0 - mg * resolution, y0 - mg * resolution, nc + 2 * mg, nr + 2 * mg
                    spec = {"pipeline": [
                        {"type": "readers.las", "filename": path},
                        {"type": "filters.range", "limits": limits},
                        {"type": "filters.delaunay"},
                        {"type": "filters.faceraster", "resolution": float(resolution), "origin_x": ox, "origin_y": oy,
                         "width": bw, "height": bh},
                        {"type": "writers.raster", "filename": tif, "gdaldriver": "GTiff", "data_type": "float32", "nodata": -9999.0},
                    ]}
                    try:
                        pdal_cli.run_pipeline(_PDAL_EXE, spec)
                        with rasterio.open(tif) as ds:
                            arr = ds.read(1)
                        if (clean_objects or fill_gaps) and arr.shape == (bh, bw):
                            cnt, every = _point_counts(_read_las(path), classes, ox, oy + bh * resolution, resolution, bh, bw)
                            arr, _st = _postprocess_dem(arr, cnt, every, resolution, -9999.0, clean_objects, clean_max_slope,
                                                        fill_gaps)
                        if mg:
                            arr = arr[mg:mg + nr, mg:mg + nc]
                    except pdal_cli.PipelineCancelled:
                        raise
                    except Exception as exc:  # noqa: BLE001
                        skipped.append(f"tesela {i + 1}: {str(exc)[:120]}")     # p. ej. sin suficiente suelo para triangular
                    finally:
                        try:
                            os.remove(tif)
                        except OSError:
                            pass
                else:
                    las = _read_las(path)
                    xs, ys, zs = (np.asarray(las.x, dtype=np.float64), np.asarray(las.y, dtype=np.float64),
                                  np.asarray(las.z, dtype=np.float64))
                    m = (xs >= x0) & (xs < x1) & (ys > y0) & (ys <= y1)
                    if classes:
                        m &= np.isin(np.asarray(las.classification), classes)
                    if m.any():
                        ci = np.clip(((xs[m] - minx) / resolution).astype(np.int64) - c0, 0, nc - 1)
                        ri = np.clip(((maxy - ys[m]) / resolution).astype(np.int64) - r0, 0, nr - 1)
                        cell = ri * nc + ci
                        acc = np.full(nr * nc, -9999.0, dtype=np.float64)
                        ids = np.unique(cell)
                        if surface == "dsm":
                            np.maximum.at(acc, cell, zs[m])
                        else:
                            sums = np.zeros(nr * nc)
                            cnt = np.zeros(nr * nc, dtype=np.int64)
                            np.add.at(sums, cell, zs[m])
                            np.add.at(cnt, cell, 1)
                            acc[ids] = sums[ids] / cnt[ids]
                        arr = acc.reshape(nr, nc).astype(np.float32)
                try:
                    os.remove(path)
                except OSError:
                    pass
                if arr is None:
                    continue
                valid = arr[arr != -9999.0]
                if valid.size:
                    dst.write(arr.astype(np.float32), 1, window=Window(c0, r0, nc, nr))
                    done += 1
                    lo, hi = min(lo, float(valid.min())), max(hi, float(valid.max()))
                progress(f"{surface.upper()} por teselas: {i + 1} de {len(wins)}")
        if not done:
            try:
                os.remove(output_path)
            except OSError:
                pass
            why = f" ({skipped[0]})" if skipped else ""
            return {"error": "Ninguna tesela produjo datos: ¿la nube tiene suelo clasificado (clase 2)?" + why}
        return {
            "input_path": input_path, "output_path": output_path, "surface": surface,
            "method": "tin-pdal-tiles" if use_pdal else "mean-tiles", "resolution": resolution, "shape": [rows, cols],
            "epsg": epsg, "crs_warning": None if epsg else "El GeoTIFF no tiene CRS asignado (revisa el CRS de la nube).",
            "elevation_min": round(lo, 3), "elevation_max": round(hi, 3), "points_used": None,
            "tiles": len(wins), "tiles_with_data": done, "tiles_skipped": skipped,
        }
    except pdal_cli.PipelineCancelled:
        try:
            os.remove(output_path)
        except OSError:
            pass
        raise
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


@mcp.tool()
async def generate_dem(
    input_path: str,
    output_path: str,
    resolution: float = 1.0,
    surface: str = "dtm",
) -> dict[str, Any]:
    """Genera un GeoTIFF (DTM o DSM) a partir de una nube de puntos LAS/LAZ.

    `surface="dtm"` usa solo los puntos clasificados como suelo (clase 2 —
    corre `classify_ground` antes si el archivo aún no está clasificado). Con PDAL es una malla TIN: los huecos sin suelo
    (vegetación densa, edificios) se rellenan con una superficie suave y lo que queda fuera de la cobertura del vuelo
    queda sin dato; sin PDAL, promedio por celda. `surface="dsm"` usa todos los puntos y toma la elevación máxima por
    celda (superficie superior: dosel/techos). Usa una resolución al menos igual a la separación de los puntos de suelo
    (`ground_spacing_m` en la respuesta): más fina deja facetas.
    Requiere `laspy` y `rasterio`; si falta `rasterio` degrada con un mensaje
    claro.
    """
    return await asyncio.to_thread(_generate_dem_impl, input_path, output_path, resolution, surface)


# ------------------------------------------------------------------------------
# filter_points: elimina/filtra puntos no deseados (clasificación, elevación,
# outliers estadísticos) y escribe siempre un LAS nuevo (nunca sobrescribe).
# ------------------------------------------------------------------------------


def _approx_mean_knn_distance(x: "np.ndarray", y: "np.ndarray", z: "np.ndarray", k: int) -> "np.ndarray":
    """Aproxima, para cada punto, la distancia media a sus `k` vecinos 3D más
    cercanos usando la misma grilla espacial que el resto del servidor
    (`_grid_index`-like binning por celdas XY), en vez de un árbol espacial
    exacto (`scipy.spatial.cKDTree`).

    LIMITACIÓN DOCUMENTADA: `scipy` no es una dependencia del proyecto (evita
    sumar un paquete pesado solo para esto), así que la búsqueda de vecinos
    se limita a una ventana de celdas 3x3 alrededor de cada punto, ampliada
    hasta 9x9 si no se encuentran `k` vecinos. En nubes con densidad muy
    irregular (huecos grandes, clusters dispersos) esto puede subestimar la
    distancia real a los k-vecinos más cercanos frente a un kNN exacto. Para
    nubes LiDAR con densidad razonablemente uniforme (el caso típico) la
    aproximación es suficiente para detectar puntos claramente aislados
    (ruido/outliers dispersos), que es el uso previsto de este filtro.
    """
    n = x.shape[0]
    if n <= k:
        # Sin suficientes puntos para estimar una distribución de vecinos;
        # no se puede evaluar el criterio SOR de forma significativa.
        return np.zeros(n, dtype=np.float64)

    minx, maxx = float(x.min()), float(x.max())
    miny, maxy = float(y.min()), float(y.max())
    area = max((maxx - minx) * (maxy - miny), 1e-9)
    density = n / area
    target_per_cell = max(2 * k, 8)
    cell_size = max(float((target_per_cell / density) ** 0.5), 1e-6)

    ix = np.floor((x - minx) / cell_size).astype(np.int64)
    iy = np.floor((y - miny) / cell_size).astype(np.int64)

    buckets: dict[tuple[int, int], list[int]] = {}
    for idx in range(n):
        buckets.setdefault((int(ix[idx]), int(iy[idx])), []).append(idx)

    mean_dist = np.zeros(n, dtype=np.float64)
    max_ring = 4
    for idx in range(n):
        cx, cy = int(ix[idx]), int(iy[idx])
        candidates: list[int] = []
        ring = 1
        while ring <= max_ring:
            candidates = []
            for dx in range(-ring, ring + 1):
                for dy in range(-ring, ring + 1):
                    bucket = buckets.get((cx + dx, cy + dy))
                    if bucket:
                        candidates.extend(bucket)
            if len(candidates) - 1 >= k:
                break
            ring += 1
        candidates = [c for c in candidates if c != idx]
        if not candidates:
            # Punto sin vecinos ni en la ventana máxima: casi con certeza un
            # outlier aislado -> se le asigna una distancia grande a propósito.
            mean_dist[idx] = cell_size * (max_ring * 2 + 1)
            continue
        cand_arr = np.asarray(candidates, dtype=np.int64)
        dx_ = x[cand_arr] - x[idx]
        dy_ = y[cand_arr] - y[idx]
        dz_ = z[cand_arr] - z[idx]
        dists = np.sqrt(dx_ * dx_ + dy_ * dy_ + dz_ * dz_)
        dists.sort()
        take = dists[:k] if dists.shape[0] >= k else dists
        mean_dist[idx] = float(take.mean())
    return mean_dist


def _filter_points_impl(
    input_path: str,
    output_path: str,
    keep_classifications: list[int] | None = None,
    remove_classifications: list[int] | None = None,
    min_z: float | None = None,
    max_z: float | None = None,
    statistical_outlier_removal: bool = False,
    sor_k: int = 8,
    sor_std_ratio: float = 2.0,
) -> dict[str, Any]:
    """Lógica plana (sin async/MCP) de `filter_points`, reutilizable por la WebUI.

    Ver docstring de la tool `filter_points` para el contrato completo.
    """
    missing = _missing_deps()
    if missing:
        return {"error": "No se puede filtrar la nube. " + " ".join(missing)}
    if not os.path.isfile(input_path):
        return {"error": f"No existe el archivo: {input_path}"}
    if keep_classifications and remove_classifications:
        return {"error": "Usa 'keep_classifications' o 'remove_classifications', no ambos a la vez."}
    if sor_k < 1:
        return {"error": "sor_k debe ser >= 1."}
    if _same_file(input_path, output_path):
        return {"error": "output_path no puede ser el mismo archivo de entrada (nunca se sobrescriben datos originales)."}
    if not math.isfinite(float(sor_std_ratio)):
        return {"error": "sor_std_ratio debe ser un número finito."}

    try:
        las = _read_las(input_path)
        total = int(len(las.points))
        if total == 0:
            return {"error": f"El archivo no tiene puntos: {input_path}"}

        mask = np.ones(total, dtype=bool)
        removed_by_criterion: dict[str, int] = {}

        classification = np.asarray(las.classification)

        if keep_classifications:
            keep_set = [int(c) for c in keep_classifications]
            m = np.isin(classification, keep_set)
            removed_by_criterion["keep_classifications"] = int(total - int(m.sum()))
            mask &= m
        if remove_classifications:
            rem_set = [int(c) for c in remove_classifications]
            m = ~np.isin(classification, rem_set)
            removed_by_criterion["remove_classifications"] = int(total - int(m.sum()))
            mask &= m

        z = np.asarray(las.z, dtype=np.float64)
        if min_z is not None:
            m = z >= float(min_z)
            removed_by_criterion["min_z"] = int(total - int(m.sum()))
            mask &= m
        if max_z is not None:
            m = z <= float(max_z)
            removed_by_criterion["max_z"] = int(total - int(m.sum()))
            mask &= m

        sor_info: dict[str, Any] | None = None
        if statistical_outlier_removal:
            x = np.asarray(las.x, dtype=np.float64)
            y = np.asarray(las.y, dtype=np.float64)
            idx_alive = np.where(mask)[0]
            removed_by_sor = 0
            if statistical_outlier_removal and idx_alive.size > MAX_KNN_POINTS_NO_SCIPY:
                return {"error": f"El filtro de ruido estadístico (SOR) de filter_points es de Python puro y no escala: "
                                 f"{idx_alive.size:,} puntos > {MAX_KNN_POINTS_NO_SCIPY:,}. Usa classify_noise (PDAL/scipy), "
                                 "o recorta/filtra antes por clase y altura."}
            if idx_alive.size > sor_k:
                mean_dist = _approx_mean_knn_distance(
                    x[idx_alive], y[idx_alive], z[idx_alive], sor_k
                )
                mu = float(mean_dist.mean())
                sigma = float(mean_dist.std())
                threshold = mu + sor_std_ratio * sigma
                keep_sor = mean_dist <= threshold
                removed_by_sor = int((~keep_sor).sum())
                sor_mask_full = np.zeros(total, dtype=bool)
                sor_mask_full[idx_alive] = keep_sor
                mask &= sor_mask_full
            removed_by_criterion["statistical_outlier_removal"] = removed_by_sor
            sor_info = {
                "k": sor_k,
                "std_ratio": sor_std_ratio,
                "removed": removed_by_sor,
                "method": "aproximado por grilla (ver limitación en el docstring; NO es cKDTree/scipy exacto)",
            }

        kept = int(mask.sum())
        removed = total - kept

        new_las = las[mask]
        os.makedirs(os.path.dirname(os.path.abspath(output_path)) or ".", exist_ok=True)
        with _atomic_out(output_path) as tmp_out:
            new_las.write(tmp_out)

        return {
            "input_path": input_path,
            "output_path": output_path,
            "total_points": total,
            "kept_points": kept,
            "removed_points": removed,
            "removed_pct": round(100.0 * removed / total, 2) if total else 0.0,
            # Nota: cada valor es cuántos puntos NO cumplen ese criterio de forma
            # individual (no son necesariamente disjuntos entre sí); el conteo
            # autoritativo del resultado final es `removed_points`/`kept_points`.
            "removed_by_criterion": removed_by_criterion,
            "statistical_outlier_removal": sor_info,
        }
    except Exception as exc:  # noqa: BLE001
        log.error(f"[lidar] error en filter_points({input_path}): {exc}")
        return {"error": f"Falló el filtrado de puntos: {exc}"}


@mcp.tool()
async def filter_points(
    input_path: str,
    output_path: str,
    keep_classifications: list[int] | None = None,
    remove_classifications: list[int] | None = None,
    min_z: float | None = None,
    max_z: float | None = None,
    statistical_outlier_removal: bool = False,
    sor_k: int = 8,
    sor_std_ratio: float = 2.0,
) -> dict[str, Any]:
    """Elimina/filtra puntos no deseados de una nube LAS/LAZ y guarda el resultado.

    Combina varios criterios opcionales (se aplican todos en cascada, AND
    lógico) y NUNCA sobrescribe `input_path`: siempre escribe un archivo LAS
    nuevo en `output_path`.

    - `keep_classifications`: conserva SOLO puntos con esas clases ASPRS (ej.
      `[2]` para quedarte con el suelo tras `classify_ground`).
    - `remove_classifications`: elimina esas clases y conserva el resto (no
      la combines con `keep_classifications`: son mutuamente excluyentes).
    - `min_z`/`max_z`: filtra por rango de elevación (mismas unidades que el
      LAS, normalmente metros).
    - `statistical_outlier_removal`: filtro de outliers estadístico (SOR).
      Para cada punto (entre los que sobreviven los filtros anteriores)
      calcula la distancia media a sus `sor_k` vecinos 3D más cercanos y
      descarta los puntos cuya distancia media exceda
      `media + sor_std_ratio * desviación_estándar` de esa distribución.
      ADVERTENCIA: es una aproximación por grilla (NO usa
      `scipy.spatial.cKDTree`, ya que `scipy` no es dependencia del
      proyecto); puede subestimar la distancia real en nubes muy
      irregulares. Ver `_approx_mean_knn_distance` para el detalle.

    Devuelve conteos de puntos totales/conservados/eliminados y, cuando es
    posible, cuántos puntos no cumplió cada criterio individualmente.
    """
    return await asyncio.to_thread(
        _filter_points_impl,
        input_path,
        output_path,
        keep_classifications,
        remove_classifications,
        min_z,
        max_z,
        statistical_outlier_removal,
        sor_k,
        sor_std_ratio,
    )


# ------------------------------------------------------------------------------
# las_preview: muestra ligera (X/Y normalizados 0-1 + clasificación) para
# dibujar la nube en un <canvas> del navegador SIN mandar millones de puntos.
# Consumida por la WebUI vía POST /api/lidar/preview (atlasgeo_ai/views/webui/
# server.py), no por un Job de consola (los Jobs solo emiten líneas de texto).
# ------------------------------------------------------------------------------


def _dem_preview_impl(path: str, max_side: int = 300) -> dict[str, Any]:
    """Rejilla LIGERA de un GeoTIFF (DTM/DSM/CHM) para verla en 3D en la WebUI: se remuestrea (promedio) a <= `max_side`
    celdas por lado y se devuelve como puntos [x_norm, y_norm, 0, z_norm] igual que `_las_preview_impl`, con el rango real
    de alturas en `extent` para medir el relieve. El GeoTIFF original no se toca."""
    if not _RASTERIO_AVAILABLE:
        return {"error": "No se puede leer el GeoTIFF. " + _RASTERIO_ERROR}
    if not os.path.isfile(path):
        return {"error": f"No existe el archivo: {path}"}
    try:
        import numpy as _np
        from rasterio.enums import Resampling

        with rasterio.open(path) as ds:
            big = max(ds.width, ds.height, 1)
            k = max(1.0, big / max(int(max_side), 16))
            out_w, out_h = max(1, round(ds.width / k)), max(1, round(ds.height / k))
            arr = ds.read(1, out_shape=(out_h, out_w), resampling=Resampling.average, masked=True)
            left, bottom, right, top = ds.bounds
            res = ds.res
            crs = ds.crs.to_string() if ds.crs else ""
            full_cells = int(ds.width * ds.height)
        data = _np.ma.filled(arr.astype("float64"), _np.nan)
        valid = _np.isfinite(data)
        if not valid.any():
            return {"error": "El raster no tiene celdas con datos."}
        zmin, zmax = float(data[valid].min()), float(data[valid].max())
        rows, cols = _np.nonzero(valid)
        zn = (data[rows, cols] - zmin) / ((zmax - zmin) or 1.0)
        xn = (cols + 0.5) / out_w
        yn = 1.0 - (rows + 0.5) / out_h
        points = [[round(float(a), 5), round(float(b), 5), 0, round(float(c), 4)] for a, b, c in zip(xn, yn, zn)]
        return {
            "path": path, "dem": True, "points": points, "classification_counts": {},
            "sampled": True, "total_points": full_cells, "sample_size": len(points),
            "grid": [out_w, out_h], "cell_size": [float(res[0]), float(res[1])], "crs": crs,
            "bbox": {"min": [left, bottom], "max": [right, top]},
            "extent": {"x": right - left, "y": top - bottom, "z": zmax - zmin, "z_min": zmin, "z_max": zmax},
        }
    except Exception as exc:  # noqa: BLE001
        log.error(f"[lidar] error en dem_preview({path}): {exc}")
        return {"error": f"No se pudo leer el raster '{path}': {exc}"}


def _las_preview_impl(path: str, max_points: int = 30000, ref_path: str | None = None) -> dict[str, Any]:
    """Lógica plana (sin async/MCP) de `las_preview`, reutilizable por la WebUI.

    Lee la nube, y si supera `max_points` toma una muestra ALEATORIA (nunca se
    envían millones de puntos al navegador: sería inmanejable para un canvas
    2D). Las coordenadas X/Y se normalizan a [0, 1] (resta el mínimo, divide
    por el rango) para que el frontend no tenga que lidiar con coordenadas
    UTM/geográficas reales al dibujar.
    """
    missing = _missing_deps()
    if missing:
        return {"error": "No se puede generar la previsualización. " + " ".join(missing)}
    if not os.path.isfile(path):
        return {"error": f"No existe el archivo: {path}"}
    if max_points < 1:
        return {"error": "max_points debe ser >= 1."}
    max_points = min(int(max_points), MAX_PREVIEW_POINTS)   # el navegador no puede con millones de puntos

    try:
        # Lectura por BLOQUES (nunca la nube entera en RAM): muestrea al vuelo y cuenta las clases de todos los puntos.
        if str(path).lower().endswith(".laz") and not laspy.LazBackend.detect_available():
            raise RuntimeError("No se puede leer un .laz: falta el backend de compresión (atlasgeo install extras lidar).")
        rng = np.random.default_rng()
        with pdal_cli.open_las(path) as reader:
            h = reader.header
            total = int(h.point_count)
            if total == 0:
                return {"error": f"El archivo no tiene puntos: {path}"}
            frac = min(1.0, max_points * 1.05 / total)
            hist = np.zeros(256, dtype=np.int64)
            xs_l, ys_l, zs_l, cs_l = [], [], [], []
            for chunk in reader.chunk_iterator(2_000_000):
                cls_c = np.asarray(chunk.classification, dtype=np.int64)
                hist += np.bincount(cls_c, minlength=256)[:256]
                pick = np.flatnonzero(rng.random(cls_c.shape[0]) < frac) if frac < 1.0 else np.arange(cls_c.shape[0])
                xs_l.append(np.asarray(chunk.x)[pick]); ys_l.append(np.asarray(chunk.y)[pick])
                zs_l.append(np.asarray(chunk.z)[pick]); cs_l.append(cls_c[pick])
            minx, miny, minz = (float(v) for v in h.mins)
            maxx, maxy, maxz = (float(v) for v in h.maxs)
        if ref_path and os.path.isfile(ref_path):
            # resultado PARCIAL: se normaliza con la extensión de la nube completa para que encaje con el original
            with pdal_cli.open_las(ref_path) as ref_reader:
                minx, miny, minz = (float(v) for v in ref_reader.header.mins)
                maxx, maxy, maxz = (float(v) for v in ref_reader.header.maxs)
        xs, ys, zs, cls = (np.concatenate(v) for v in (xs_l, ys_l, zs_l, cs_l))
        if xs.shape[0] > max_points:
            keep = np.sort(rng.choice(xs.shape[0], size=max_points, replace=False))
            xs, ys, zs, cls = xs[keep], ys[keep], zs[keep], cls[keep]
        classification_counts = {str(int(c)): int(n) for c, n in enumerate(hist) if n}
        sampled = total > max_points
        range_x = (maxx - minx) or 1.0
        range_y = (maxy - miny) or 1.0
        norm_x = (xs - minx) / range_x
        norm_y = (ys - miny) / range_y
        norm_z = (zs - minz) / ((maxz - minz) or 1.0)

        points = [
            [round(float(nx), 5), round(float(ny), 5), int(c), round(float(nz), 4)]
            for nx, ny, c, nz in zip(norm_x, norm_y, cls, norm_z)
        ]

        return {
            "path": path,
            "points": points,
            "classification_counts": classification_counts,
            "sampled": sampled,
            "total_points": total,
            "sample_size": len(points),
            "bbox": {"min": [minx, miny], "max": [maxx, maxy]},
            "extent": {"x": range_x, "y": range_y, "z": maxz - minz, "z_min": minz, "z_max": maxz},
        }
    except Exception as exc:  # noqa: BLE001
        log.error(f"[lidar] error en las_preview({path}): {exc}")
        return {"error": f"No se pudo generar la previsualización de '{path}': {exc}"}


@mcp.tool()
async def las_preview(path: str, max_points: int = 30000) -> dict[str, Any]:
    """Genera una muestra ligera de una nube LAS/LAZ para visualizarla (p.ej.
    en un canvas 2D): hasta `max_points` puntos [x_norm, y_norm, clasificación, z_norm]
    con X/Y/Z normalizados a [0,1], más el histograma de clases presentes. Si la
    nube tiene más de `max_points` puntos, se submuestrea aleatoriamente.
    """
    return await asyncio.to_thread(_las_preview_impl, path, max_points)


# ------------------------------------------------------------------------------
# canopy_height_model: CHM = DSM - DTM sobre UNA grilla común (F4). Hacerlo con
# dos generate_dem separados desalinea las grillas (el DTM usa solo puntos de
# suelo, cuyo bbox es distinto del de todos los puntos), por eso se calcula aquí.
# ------------------------------------------------------------------------------


def _fill_nodata_nearest(arr: "np.ndarray", nodata: float, max_iter: int = 50) -> "np.ndarray":
    """Rellena celdas sin dato con el promedio de sus vecinas 8-conectadas
    (dilatación iterativa, sin scipy). Deja sin dato lo que no alcance en max_iter."""
    out = arr.copy()
    for _ in range(max_iter):
        empty = out == nodata
        if not empty.any():
            break
        padded = np.pad(out, 1, constant_values=nodata)
        acc = np.zeros_like(out, dtype=np.float64)
        cnt = np.zeros_like(out, dtype=np.int64)
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                if dy == 0 and dx == 0:
                    continue
                nb = padded[1 + dy : 1 + dy + out.shape[0], 1 + dx : 1 + dx + out.shape[1]]
                ok = nb != nodata
                acc += np.where(ok, nb, 0.0)
                cnt += ok
        fillable = empty & (cnt > 0)
        if not fillable.any():
            break
        out[fillable] = (acc[fillable] / cnt[fillable]).astype(out.dtype)
    return out


def _chm_from_rasters_impl(dsm_path: str, mdt_path: str, output_path: str, max_height: float = 120.0,
                           vegetation_threshold: float = 2.0) -> dict[str, Any]:
    """CHM = DSM - MDT a partir de los GeoTIFF que ya generó el flujo por zonas (misma rejilla global y resolución):
    no relee la nube. Usa la intersección de ambas extensiones; si las rejillas no coinciden, devuelve error."""
    if not _RASTERIO_AVAILABLE:
        return {"error": "No se puede generar el CHM (GeoTIFF). " + _RASTERIO_ERROR}
    try:
        from rasterio.windows import Window

        with rasterio.open(dsm_path) as ds, rasterio.open(mdt_path) as dm:
            res = ds.res[0]
            if abs(ds.res[0] - dm.res[0]) > 1e-9 or abs(ds.res[1] - dm.res[1]) > 1e-9:
                return {"error": "El DSM y el MDT tienen distinta resolución: vuelve a procesar ambos con la misma."}
            left, right = max(ds.bounds.left, dm.bounds.left), min(ds.bounds.right, dm.bounds.right)
            bottom, top = max(ds.bounds.bottom, dm.bounds.bottom), min(ds.bounds.top, dm.bounds.top)
            if right <= left or top <= bottom:
                return {"error": "El DSM y el MDT no se solapan."}
            if abs(((ds.bounds.left - dm.bounds.left) / res) % 1) > 1e-3 and abs(((ds.bounds.left - dm.bounds.left) / res) % 1 - 1) > 1e-3:
                return {"error": "El DSM y el MDT no comparten rejilla: vuelve a procesar ambos."}
            cols, rows = int(round((right - left) / res)), int(round((top - bottom) / res))
            win_s = Window(round((left - ds.bounds.left) / res), round((ds.bounds.top - top) / res), cols, rows)
            win_m = Window(round((left - dm.bounds.left) / res), round((dm.bounds.top - top) / res), cols, rows)
            dsm, dtm = ds.read(1, window=win_s, masked=True), dm.read(1, window=win_m, masked=True)
            crs = ds.crs or dm.crs
        nodata = -9999.0
        bad = np.ma.getmaskarray(dsm) | np.ma.getmaskarray(dtm)
        chm = np.where(bad, nodata, np.clip(dsm.filled(0) - dtm.filled(0), 0.0, max_height)).astype(np.float32)
        os.makedirs(os.path.dirname(os.path.abspath(output_path)) or ".", exist_ok=True)
        with rasterio.open(output_path, "w", driver="GTiff", height=rows, width=cols, count=1, dtype="float32", crs=crs,
                           transform=from_origin(left, top, res, res), nodata=nodata, compress="deflate") as dst:
            dst.write(chm, 1)
        heights = chm[chm != nodata]
        veg = heights[heights >= vegetation_threshold]
        return {
            "output_path": output_path, "resolution": res, "shape": [rows, cols], "source": "raster",
            "height_max": round(float(heights.max()), 3) if heights.size else None,
            "height_mean": round(float(heights.mean()), 3) if heights.size else None,
            "vegetation_threshold_m": vegetation_threshold,
            "vegetation_cover_pct": round(100.0 * veg.size / heights.size, 2) if heights.size else None,
        }
    except Exception as exc:  # noqa: BLE001
        log.error(f"[lidar] error en CHM desde rasters ({dsm_path}, {mdt_path}): {exc}")
        return {"error": f"Falló el CHM desde MDT/DSM: {exc}"}


def _canopy_height_impl(
    input_path: str,
    output_path: str,
    resolution: float = 1.0,
    max_height: float = 120.0,
    vegetation_threshold: float = 2.0,
) -> dict[str, Any]:
    """Lógica plana de `canopy_height_model` (reutilizable por la WebUI)."""
    missing = _missing_deps()
    if missing:
        return {"error": "No se puede generar el CHM. " + " ".join(missing)}
    if not _RASTERIO_AVAILABLE:
        return {"error": "No se puede generar el CHM (GeoTIFF). " + _RASTERIO_ERROR}
    if not os.path.isfile(input_path):
        return {"error": f"No existe el archivo: {input_path}"}
    if not _pos(resolution):
        return {"error": "resolution debe ser > 0."}
    big = _grid_cells_error(_header_cells(input_path, resolution), "El CHM")
    if big:
        return {"error": big}
    if _same_file(input_path, output_path):
        return {"error": "output_path no puede ser el mismo archivo de entrada (nunca se sobrescriben datos originales)."}

    try:
        las = _read_las(input_path)
        x = np.asarray(las.x, dtype=np.float64)
        y = np.asarray(las.y, dtype=np.float64)
        z = np.asarray(las.z, dtype=np.float64)
        ground = np.asarray(las.classification) == 2
        if not ground.any():
            return {
                "error": "La nube no tiene puntos de suelo (clase 2): corre classify_ground primero "
                "para poder calcular el modelo de altura del dosel."
            }

        minx, maxy = float(x.min()), float(y.max())
        cols = max(1, int(np.ceil((float(x.max()) - minx) / resolution)))
        rows = max(1, int(np.ceil((maxy - float(y.min())) / resolution)))
        col = np.clip(((x - minx) / resolution).astype(np.int64), 0, cols - 1)
        row = np.clip(((maxy - y) / resolution).astype(np.int64), 0, rows - 1)
        cell = row * cols + col
        nodata = -9999.0

        dsm = np.full(rows * cols, nodata, dtype=np.float64)
        np.maximum.at(dsm, cell, z)  # -9999 es menor que cualquier z real razonable

        sums = np.zeros(rows * cols)
        counts = np.zeros(rows * cols, dtype=np.int64)
        np.add.at(sums, cell[ground], z[ground])
        np.add.at(counts, cell[ground], 1)
        dtm = np.full(rows * cols, nodata, dtype=np.float64)
        have = counts > 0
        dtm[have] = sums[have] / counts[have]

        dsm = dsm.reshape(rows, cols)
        dtm = _fill_nodata_nearest(dtm.reshape(rows, cols), nodata)
        valid = (dsm != nodata) & (dtm != nodata)
        chm = np.where(valid, np.clip(dsm - dtm, 0.0, max_height), nodata).astype(np.float32)

        crs = None
        epsg = None
        try:
            crs = las.header.parse_crs()
            if crs is not None:
                epsg = crs.to_epsg()
        except Exception as exc:  # noqa: BLE001
            log.warning(f"[lidar] no se pudo parsear CRS para canopy_height_model: {exc}")

        os.makedirs(os.path.dirname(os.path.abspath(output_path)) or ".", exist_ok=True)
        with _atomic_out(output_path) as tmp_out:
            with rasterio.open(
                tmp_out, "w", driver="GTiff", height=rows, width=cols, count=1, dtype="float32",
                crs=crs, transform=from_origin(minx, maxy, resolution, resolution), nodata=nodata,
            ) as dst:
                dst.write(chm, 1)

        heights = chm[chm != nodata]
        veg = heights[heights >= vegetation_threshold]
        return {
            "input_path": input_path,
            "output_path": output_path,
            "resolution": resolution,
            "shape": [rows, cols],
            "epsg": epsg,
            "crs_warning": None if epsg else "Sin CRS en el header LAS; el GeoTIFF se escribió sin CRS.",
            "height_max": round(float(heights.max()), 3) if heights.size else None,
            "height_mean": round(float(heights.mean()), 3) if heights.size else None,
            "vegetation_threshold_m": vegetation_threshold,
            "vegetation_cover_pct": round(100.0 * veg.size / heights.size, 2) if heights.size else None,
            "vegetation_height_mean": round(float(veg.mean()), 3) if veg.size else None,
            "ground_points": int(ground.sum()),
        }
    except Exception as exc:  # noqa: BLE001
        log.error(f"[lidar] error en canopy_height_model({input_path}): {exc}")
        return {"error": f"Falló el modelo de altura del dosel: {exc}"}


@mcp.tool()
async def canopy_height_model(
    input_path: str,
    output_path: str,
    resolution: float = 1.0,
    max_height: float = 120.0,
    vegetation_threshold: float = 2.0,
) -> dict[str, Any]:
    """Genera el modelo de altura del dosel (CHM = DSM - DTM) como GeoTIFF sobre una
    grilla común, más estadísticas: altura máxima/media y % de cobertura vegetal
    (celdas >= `vegetation_threshold` m). Requiere una nube con suelo clasificado
    (corre classify_ground antes). Los huecos del DTM se rellenan con vecinas.
    """
    return await asyncio.to_thread(
        _canopy_height_impl, input_path, output_path, resolution, max_height, vegetation_threshold
    )


# ------------------------------------------------------------------------------
# clip_points: recorta una nube por rectángulo (bbox en el CRS de la nube).
# ------------------------------------------------------------------------------


def _clip_points_impl(input_path: str, output_path: str, bbox: list[float]) -> dict[str, Any]:
    """Lógica plana de `clip_points` (reutilizable por la WebUI)."""
    missing = _missing_deps()
    if missing:
        return {"error": "No se puede recortar la nube. " + " ".join(missing)}
    if not os.path.isfile(input_path):
        return {"error": f"No existe el archivo: {input_path}"}
    try:
        bbox = [float(v) for v in bbox]
    except (TypeError, ValueError):
        return {"error": "bbox debe ser [minx, miny, maxx, maxy] con 4 números."}
    if len(bbox) != 4 or not all(math.isfinite(v) for v in bbox) or bbox[0] >= bbox[2] or bbox[1] >= bbox[3]:
        return {"error": "bbox debe ser [minx, miny, maxx, maxy] con min < max (en el CRS de la nube)."}
    if _same_file(input_path, output_path):
        return {"error": "output_path no puede ser el mismo archivo de entrada (nunca se sobrescriben datos originales)."}

    try:
        las = _read_las(input_path)
        x = np.asarray(las.x, dtype=np.float64)
        y = np.asarray(las.y, dtype=np.float64)
        mask = (x >= bbox[0]) & (x <= bbox[2]) & (y >= bbox[1]) & (y <= bbox[3])
        total, kept = int(mask.size), int(mask.sum())
        if kept == 0:
            return {"error": "El bbox no contiene ningún punto (revisa que esté en el CRS de la nube).",
                    "cloud_bounds": [float(x.min()), float(y.min()), float(x.max()), float(y.max())]}
        new_las = las[mask]
        os.makedirs(os.path.dirname(os.path.abspath(output_path)) or ".", exist_ok=True)
        with _atomic_out(output_path) as tmp_out:
            new_las.write(tmp_out)
        return {"input_path": input_path, "output_path": output_path, "bbox": bbox,
                "total_points": total, "kept_points": kept,
                "kept_pct": round(100.0 * kept / total, 2)}
    except Exception as exc:  # noqa: BLE001
        log.error(f"[lidar] error en clip_points({input_path}): {exc}")
        return {"error": f"Falló el recorte de la nube: {exc}"}


@mcp.tool()
async def clip_points(input_path: str, output_path: str, bbox: list[float]) -> dict[str, Any]:
    """Recorta una nube LAS/LAZ por rectángulo `bbox=[minx, miny, maxx, maxy]` (en el CRS
    de la nube) y escribe un LAS nuevo (nunca sobrescribe el original)."""
    return await asyncio.to_thread(_clip_points_impl, input_path, output_path, bbox)


# ------------------------------------------------------------------------------
# Clasificaciones rápidas (botones de la WebUI): ruido (clase 7) y vegetación por
# altura sobre el suelo (clases 3/4/5). PDAL cuando está; numpy/scipy si no.
# ------------------------------------------------------------------------------


def _class_hist(classification: "np.ndarray") -> dict[str, int]:
    vals, counts = np.unique(classification, return_counts=True)
    return {str(int(v)): int(c) for v, c in zip(vals, counts)}


def _classify_noise_impl(
    input_path: str, output_path: str, mean_k: int = 8, multiplier: float = 3.0
) -> dict[str, Any]:
    """Marca como ruido (clase 7) los puntos aislados: distancia media a sus `mean_k` vecinos
    mayor que media + `multiplier` x desviación. Usa `filters.outlier` de PDAL si existe."""
    missing = _missing_deps()
    if missing:
        return {"error": "No se puede clasificar el ruido. " + " ".join(missing)}
    if not os.path.isfile(input_path):
        return {"error": f"No existe el archivo: {input_path}"}
    if _same_file(input_path, output_path):
        return {"error": "input_path y output_path no pueden coincidir (no se sobrescribe el original)."}
    if not (isinstance(mean_k, (int, float)) and math.isfinite(mean_k) and mean_k >= 1):
        return {"error": "mean_k debe ser un entero >= 1."}
    mean_k = int(mean_k)
    if not math.isfinite(float(multiplier)):
        return {"error": "multiplier debe ser un número finito."}
    try:
        os.makedirs(os.path.dirname(os.path.abspath(output_path)) or ".", exist_ok=True)
        if _PDAL_EXE is None:
            # sin PDAL el kNN corre en RAM (cKDTree) o en Python puro: se rechaza una nube que no cabe, ANTES de leerla
            import importlib.util

            n_hdr = _estimate_point_count(input_path)
            cap = MAX_KNN_POINTS if importlib.util.find_spec("scipy") is not None else MAX_KNN_POINTS_NO_SCIPY
            if n_hdr is not None and n_hdr > cap:
                return {"error": f"La nube tiene {n_hdr:,} puntos (> {cap:,}) y classify_noise sin PDAL no cabe en RAM / "
                                 "no escala. Instala PDAL (ATLASGEO_PDAL_EXE) o recorta la nube con clip_points."}
            if n_hdr is not None and n_hdr <= mean_k:
                return {"error": f"La nube tiene {n_hdr} puntos: muy pocos para mean_k={mean_k}."}
        if _PDAL_EXE is not None:
            spec = {"pipeline": [
                {"type": "readers.las", "filename": input_path},
                {"type": "filters.outlier", "method": "statistical", "mean_k": mean_k, "multiplier": multiplier},
                {"type": "filters.stats", "dimensions": "Classification", "count": "Classification"},
                {"type": "writers.las", "filename": output_path, "forward": "all"},
            ]}
            counts = pdal_cli.class_counts(pdal_cli.run_pipeline(_PDAL_EXE, spec))
            total = sum(counts.values())
            noise = counts.get(7, 0)
            return {"input_path": input_path, "output_path": output_path, "method": "PDAL filters.outlier",
                    "engine": "pdal", "total_points": total, "noise_points": noise,
                    "noise_pct": round(100.0 * noise / total, 3) if total else 0.0}
        las = _read_las(input_path)
        x, y, z = (np.asarray(v, dtype=np.float64) for v in (las.x, las.y, las.z))
        try:
            from scipy.spatial import cKDTree

            pts = np.column_stack([x, y, z])
            d, _ = cKDTree(pts).query(pts, k=mean_k + 1)
            mean_d = d[:, 1:].mean(axis=1)
            method = "kNN estadistico (scipy)"
        except ImportError:
            mean_d = _approx_mean_knn_distance(x, y, z, mean_k)
            method = "kNN estadistico (aproximado por grilla)"
        is_noise = mean_d > (mean_d.mean() + multiplier * mean_d.std())
        cls = np.asarray(las.classification).copy()
        cls[is_noise] = 7
        las.classification = cls
        with _atomic_out(output_path) as tmp_out:
            las.write(tmp_out)
        total = int(len(z))
        return {"input_path": input_path, "output_path": output_path, "method": method, "engine": "laspy",
                "total_points": total, "noise_points": int(is_noise.sum()),
                "noise_pct": round(100.0 * float(is_noise.sum()) / total, 3) if total else 0.0}
    except Exception as exc:  # noqa: BLE001
        log.error(f"[lidar] error en classify_noise({input_path}): {exc}")
        return {"error": f"Falló la clasificación de ruido: {exc}"}


def _classify_vegetation_impl(
    input_path: str, output_path: str, low: float = 0.5, high: float = 2.0, cell_size: float = 1.0
) -> dict[str, Any]:
    """Vegetación por altura sobre el suelo: 3 (baja, < `low`), 4 (media, hasta `high`), 5 (alta, > `high`).
    Solo reclasifica puntos sin clasificar (0/1); exige suelo clasificado (clase 2, ver classify_ground)."""
    missing = _missing_deps()
    if missing:
        return {"error": "No se puede clasificar la vegetación. " + " ".join(missing)}
    if not os.path.isfile(input_path):
        return {"error": f"No existe el archivo: {input_path}"}
    if _same_file(input_path, output_path):
        return {"error": "input_path y output_path no pueden coincidir (no se sobrescribe el original)."}
    if not (math.isfinite(low) and math.isfinite(high) and 0 < low < high):
        return {"error": "Debe cumplirse 0 < low < high."}
    if not _pos(cell_size):
        return {"error": "cell_size debe ser > 0."}
    big = _grid_cells_error(_header_cells(input_path, cell_size), "La grilla de vegetación")
    if big:
        return {"error": big}
    try:
        las = _read_las(input_path)
        x, y, z = (np.asarray(v, dtype=np.float64) for v in (las.x, las.y, las.z))
        cls = np.asarray(las.classification).copy()
        ground = cls == 2
        if not ground.any():
            return {"error": "La nube no tiene suelo clasificado (clase 2): ejecuta antes classify_ground."}
        ix = np.floor((x - x.min()) / cell_size).astype(np.int64)
        iy = np.floor((y - y.min()) / cell_size).astype(np.int64)
        shape = (int(iy.max()) + 1, int(ix.max()) + 1)
        big = _grid_cells_error(shape[0] * shape[1], "La grilla de vegetación")
        if big:
            return {"error": big}
        nodata = -9999.0
        acc, cnt = np.zeros(shape), np.zeros(shape)
        np.add.at(acc, (iy[ground], ix[ground]), z[ground])
        np.add.at(cnt, (iy[ground], ix[ground]), 1.0)
        dtm = np.where(cnt > 0, acc / np.maximum(cnt, 1), nodata)
        # cada iteración recorre toda la grilla: el trabajo total queda acotado (grillas grandes = menos iteraciones)
        dtm = _fill_nodata_nearest(dtm, nodata, max_iter=max(1, min(max(shape), int(2e9 // max(1, shape[0] * shape[1])))))
        base = dtm[iy, ix]
        hag = z - base
        free = ((cls == 0) | (cls == 1)) & (base != nodata)
        veg = np.where(hag < low, 3, np.where(hag <= high, 4, 5)).astype(cls.dtype)
        cls = np.where(free, veg, cls)
        las.classification = cls
        os.makedirs(os.path.dirname(os.path.abspath(output_path)) or ".", exist_ok=True)
        with _atomic_out(output_path) as tmp_out:
            las.write(tmp_out)
        hist = _class_hist(cls)
        return {"input_path": input_path, "output_path": output_path, "method": "altura sobre el suelo (DTM por grilla)",
                "engine": "laspy", "thresholds_m": {"low": low, "high": high}, "total_points": int(len(z)),
                "low_vegetation": hist.get("3", 0), "medium_vegetation": hist.get("4", 0),
                "high_vegetation": hist.get("5", 0)}
    except Exception as exc:  # noqa: BLE001
        log.error(f"[lidar] error en classify_vegetation({input_path}): {exc}")
        return {"error": f"Falló la clasificación de vegetación: {exc}"}


@mcp.tool()
async def classify_noise(input_path: str, output_path: str, mean_k: int = 8, multiplier: float = 3.0) -> dict[str, Any]:
    """Clasifica como ruido (clase 7) los puntos aislados (outliers estadísticos). Usa PDAL si está; si no, scipy/numpy."""
    return await asyncio.to_thread(_classify_noise_impl, input_path, output_path, mean_k, multiplier)


@mcp.tool()
async def classify_vegetation(
    input_path: str, output_path: str, low: float = 0.5, high: float = 2.0, cell_size: float = 1.0
) -> dict[str, Any]:
    """Clasifica vegetación baja (3), media (4) y alta (5) por altura sobre el suelo. Requiere suelo (clase 2):
    ejecuta antes classify_ground. `low`/`high` son los umbrales en metros."""
    return await asyncio.to_thread(_classify_vegetation_impl, input_path, output_path, low, high, cell_size)


@mcp.tool()
async def classify_ml(
    input_path: str, output_path: str, model: str = "auto", min_building_height: float = 2.5,
    save_model: str = "", only_unclassified: bool = False,
) -> dict[str, Any]:
    """Clasifica la nube con machine learning SIN calibrar umbrales: suelo (2), vegetación baja/media/alta (3/4/5),
    edificios (6) y ruido (7/18). `model="auto"` (default) aprende de la propia nube (auto-entrenamiento con puntos
    seguros); o el nombre de un modelo guardado (`train_lidar_model` / `save_model`). Devuelve conteo por clase,
    parámetros estimados, validación y confianza. Requiere scikit-learn + scipy."""
    from atlasgeo_ai.builtin_mcps.lidar import ml_classify

    return await asyncio.to_thread(
        lambda: ml_classify.classify_ml(input_path, output_path, model, min_building_height=min_building_height,
                                        save_model=save_model, only_unclassified=only_unclassified)
    )


@mcp.tool()
async def train_lidar_model(training_paths: list[str], name: str, add: bool = True) -> dict[str, Any]:
    """Entrena un modelo de clasificación con nubes YA clasificadas (etiquetas ASPRS reales, p.ej. las oficiales de la
    zona). Se guarda en ~/.atlasgeo/lidar/models y se aplica con classify_ml(model=name) a otras hojas. Con `add=True`
    (defecto) y un `name` existente, el modelo ACUMULA: suma las nubes nuevas a lo que ya aprendió; `add=False` lo
    reemplaza desde cero."""
    from atlasgeo_ai.builtin_mcps.lidar import ml_classify

    return await asyncio.to_thread(lambda: ml_classify.train_model(training_paths, name, add=add))


@mcp.tool()
async def list_lidar_models() -> dict[str, Any]:
    """Lista los modelos de clasificación LiDAR guardados (nombre, clases, F1)."""
    from atlasgeo_ai.builtin_mcps.lidar import ml_classify

    err = ml_classify.deps_error()
    return {"error": err} if err else {"models": await asyncio.to_thread(ml_classify.list_models)}


if __name__ == "__main__":
    mcp.run(transport="stdio")
