# ==============================================================================
# SCRIPT_ID: lidar_core_io
# DESCRIPTION: Lectura de LAS/LAZ y su cabecera, validaciones de entrada/salida, RAM disponible y escritura atómica.
# INPUTS: {}
# OUTPUTS: {}
# DEPENDENCIES: [numpy, laspy, rasterio, scipy, pdal (opcional)]
# EPSG_TARGET: dynamic (CRS de la nube; proyectado en metros)
# ==============================================================================
"""Lectura de LAS/LAZ y su cabecera, validaciones de entrada/salida, RAM disponible y escritura atómica."""

from __future__ import annotations

import contextlib
import math
import os
from typing import Any

import numpy as np

from atlasgeo_ai.builtin_mcps.lidar.core import pdal_cli
from atlasgeo_ai.builtin_mcps.lidar.core.deps import MAX_GRID_CELLS, _LASPY_AVAILABLE, laspy


_same_file = pdal_cli.same_file

_SAME_FILE_ERROR = "output_path no puede ser el mismo archivo de entrada (nunca se sobrescriben datos originales)."


def _require_laz_backend(path: str) -> None:
    """Error claro si es un .laz y laspy no tiene backend de compresión: el mensaje original de laspy
    ("No LazBackend selected") confunde y suele atribuirse a PDAL, que no tiene nada que ver."""
    if str(path).lower().endswith(".laz") and not laspy.LazBackend.detect_available():
        raise RuntimeError("No se puede leer un .laz: falta el backend de compresión de laspy (lazrs). Instálalo con "
                           "`atlasgeo install extras lidar`. PDAL no es necesario para esto.")


def _read_las(path: str):
    _require_laz_backend(path)
    return pdal_cli.read_las(path)


def _ensure_parent(path: str) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)


def _gb(n_bytes: float) -> str:
    return f"{n_bytes / 2**30:.1f} GB"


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
            "(1.0 = ~111 km) y el resultado no tendría sentido. Reproyecta la nube a un CRS proyectado en metros "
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


def _estimate_point_count(path: str) -> int | None:
    """Puntos de la nube según el header (sin leerla); None si no se puede leer."""
    if not _LASPY_AVAILABLE:
        return None
    try:
        with pdal_cli.open_las(path) as reader:
            return int(reader.header.point_count)
    except Exception:  # noqa: BLE001
        return None


# RAM que pide generar un raster con la nube ENTERA (TIN de PDAL o promedio en Python): todos los puntos en memoria
# (coordenadas en float64 + atributos + la malla de Delaunay) y varias copias de la rejilla (DEM, conteos, relleno).
RAM_BYTES_PER_POINT = 100

RAM_BYTES_PER_CELL = 40

RAM_USABLE = 0.8                       # parte de la RAM libre que se permite usar


def _ram_available() -> int | None:
    try:
        import psutil
        return int(psutil.virtual_memory().available)
    except Exception:  # noqa: BLE001
        return None


def _ram_error(path: str, resolution: float, what: str = "El MDT") -> str | None:
    """Mensaje si generar el raster con la nube entera no cabe en la RAM libre AHORA (None si cabe o no se sabe).
    Evita colgar el equipo: el usuario debe elegir teselas o una resolución más gruesa."""
    free = _ram_available()
    n = _estimate_point_count(path)
    if free is None or n is None:
        return None
    cells = _header_cells(path, resolution) or 0
    need = n * RAM_BYTES_PER_POINT + cells * RAM_BYTES_PER_CELL
    if need <= free * RAM_USABLE:
        return None
    coarser = cells * RAM_BYTES_PER_CELL > need / 2          # la rejilla pesa más que los puntos: ayuda subir la resolución
    return (f"{what} con la nube entera ({n:,} puntos a {resolution:g} m) necesita ~{_gb(need)} de RAM y ahora hay "
            f"{_gb(free)} libres: se detuvo para no colgar el equipo. Usa «Por teselas» (RAM acotada)"
            + (", una resolución más gruesa" if coarser else "")
            + " o clasifica sin «Nube completa» (nube adelgazada); cerrar otros programas también libera RAM.")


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


def _dim(las, name: str):
    """Dimensión opcional del LAS como float64 o None si el formato no la trae."""
    if name in las.point_format.dimension_names:
        return np.asarray(las[name], dtype=np.float64)
    return None
