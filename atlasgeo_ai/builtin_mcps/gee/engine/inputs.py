"""Validacion de parametros de entrada (bbox, fechas, orbita, sensor, escenas) y estimacion de descarga."""

from __future__ import annotations

import math
from datetime import date
from typing import Any

from atlasgeo_ai.builtin_mcps.gee.engine.settings import MAX_DOWNLOAD_BYTES, MAX_GRID, ORBIT_PASSES
from atlasgeo_ai.tools import gee_recipes
from atlasgeo_ai.tools.gee_recipes import ASSET_PREFIX, PRESETS


def _check_bbox(bbox: Any) -> str | None:
    try:
        minx, miny, maxx, maxy = (float(v) for v in bbox)
    except (TypeError, ValueError):
        return "bbox debe ser [minx, miny, maxx, maxy] con 4 numeros (lon/lat WGS84)."
    if not (-180 <= minx < maxx <= 180 and -90 <= miny < maxy <= 90):
        return "bbox invalido: usa lon/lat en WGS84 con min < max (¿invertiste lon y lat?)."
    return None


def _check_dates(date_start: str, date_end: str) -> str | None:
    try:
        d0, d1 = date.fromisoformat(date_start[:10]), date.fromisoformat(date_end[:10])
    except (ValueError, TypeError):
        return "Las fechas deben ser ISO 8601 (AAAA-MM-DD)."
    if d0 >= d1:
        return "date_start debe ser anterior a date_end."
    return None


def _clamp_limit(limit: Any, default: int, hi: int) -> int:
    try:
        n = int(limit)
    except (TypeError, ValueError):
        return default
    return default if n <= 0 else min(n, hi)


def _check_orbit(orbit_pass: str) -> tuple[str, str | None]:
    o = (orbit_pass or "").strip().upper()
    if o and o not in ORBIT_PASSES:
        return (
            o,
            f"orbit_pass debe ser {' o '.join(ORBIT_PASSES)} (o vacio para ambas).",
        )
    return o, None


def _preset(sensor: str) -> tuple[dict[str, Any] | None, str | None]:
    s = gee_recipes.normalize_sensor(sensor)
    if s.startswith(ASSET_PREFIX):
        asset = s[len(ASSET_PREFIX) :].strip()
        if not asset:
            return (
                None,
                "Indica el id del asset: sensor='asset:users/tu_usuario/mi_imagen' o 'asset:projects/<proyecto>/assets/<nombre>'.",
            )
        return gee_recipes.custom_preset(asset), None
    p = PRESETS.get(s)
    if p is None:
        return (
            None,
            f"Sensor '{sensor}' no soportado. Disponibles: {', '.join(sorted(PRESETS))} o 'asset:<id de tu asset en GEE>'.",
        )
    return p, None


def estimate_download(
    bbox: list[float], scale: float, n_bands: int, bytes_per_px: int = 4
) -> dict[str, Any]:
    """Tamano aproximado de la descarga directa y escala minima para que quepa en el limite de GEE.
    `bytes_per_px`: 4 (float32, lo que se pide siempre) o 1 (RGB de 8 bits)."""
    minx, miny, maxx, maxy = (float(v) for v in bbox)
    mid_lat = math.radians((miny + maxy) / 2)
    width_m = (maxx - minx) * 111_320 * max(math.cos(mid_lat), 0.01)
    height_m = (maxy - miny) * 110_540
    cols, rows = math.ceil(width_m / scale), math.ceil(height_m / scale)
    per_px = max(n_bands, 1) * max(int(bytes_per_px), 1)
    size = cols * rows * per_px
    fits = size <= MAX_DOWNLOAD_BYTES and max(cols, rows) <= MAX_GRID
    min_scale = max(
        math.sqrt(width_m * height_m * per_px / MAX_DOWNLOAD_BYTES),
        max(width_m, height_m) / MAX_GRID,
    )
    return {
        "cols": cols,
        "rows": rows,
        "bytes": size,
        "mb": round(size / 1048576, 1),
        "fits": fits,
        "min_scale_m": math.ceil(min_scale * 1.01),  # el redondeo de filas/columnas podia dejarlo apenas por encima
    }


def _scale_or(scale: Any, default: float) -> float:
    """`scale` si es un numero finito > 0; si no (0, negativo, NaN, inf, texto), el valor por defecto."""
    try:
        s = float(scale)
    except (TypeError, ValueError):
        return float(default)
    return s if math.isfinite(s) and s > 0 else float(default)


def _safe_name(text: str) -> str:
    return gee_recipes.slug(text)


def _check_scene_ids(scene_ids: Any) -> tuple[list[str], str | None]:
    if scene_ids is None or scene_ids == "":
        return [], None
    if isinstance(scene_ids, str):
        scene_ids = [scene_ids]
    try:
        ids = [str(s).strip() for s in scene_ids if str(s).strip()]
    except TypeError:
        return [], "scene_ids debe ser una lista de `id` de escena (los que devuelve gee_search)."
    return ids, None
