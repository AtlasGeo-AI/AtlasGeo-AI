"""Validacion de parametros de entrada (bbox, fechas, orbita, limites, escala)."""

from __future__ import annotations

import math
from datetime import date
from typing import Any

from atlasgeo_ai.builtin_mcps.gee.engine.settings import ORBIT_PASSES
from atlasgeo_ai.tools import gee_recipes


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


def _scale_or(scale: Any, default: float) -> float:
    """`scale` si es un numero finito > 0; si no (0, negativo, NaN, inf, texto), el valor por defecto."""
    try:
        s = float(scale)
    except (TypeError, ValueError):
        return float(default)
    return s if math.isfinite(s) and s > 0 else float(default)


def _safe_name(text: str) -> str:
    return gee_recipes.slug(text)
