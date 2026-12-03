"""Parte de AtlasGeo AI -- MCP de ArcGIS Pro: simbologia de capas vectoriales y raster en la sesion abierta.

Valida lo que pide el LLM y arma la peticion que aplica el add-in (``set_symbology`` y ``set_raster_symbology`` de
``addin/Module1.cs``). Las opciones usan nombres simples y estables (``natural_breaks``, ``percent_clip``...); aqui
se traducen a los enums del SDK de ArcGIS Pro, que el add-in lee tal cual.
"""

from __future__ import annotations

from typing import Any

VECTOR_MODES = ("single", "unique_values", "graduated")
RASTER_MODES = ("stretch", "classify", "unique_values", "rgb")

# Nombre de AtlasGeo -> enum ClassificationMethod del SDK.
CLASSIFICATION_METHODS = {
    "natural_breaks": "NaturalBreaks",
    "quantile": "Quantile",
    "equal_interval": "EqualInterval",
    "geometrical_interval": "GeometricalInterval",
    "standard_deviation": "StandardDeviation",
}
# Nombre de AtlasGeo -> enum RasterStretchType del SDK.
STRETCH_TYPES = {
    "minimum_maximum": "MinimumMaximum",
    "percent_clip": "PercentMinimumMaximum",
    "standard_deviation": "StandardDeviations",
    "histogram_equalize": "HistogramEqualize",
    "none": "None",
}
MIN_CLASSES = 2
MAX_CLASSES = 32
RGB_BANDS = 3

# Primera version del add-in con set_raster_symbology y los modos de rampa/clasificacion de set_symbology.
SYMBOLOGY_MIN_BRIDGE = "1.10.0"


class SymbologyError(ValueError):
    """Peticion de simbologia invalida: se devuelve al LLM sin tocar ArcGIS Pro."""


def _color(value: Any, name: str) -> list[int] | None:
    if value is None:
        return None
    if not isinstance(value, (list, tuple)) or len(value) not in (3, 4) or not all(
            isinstance(c, int) and 0 <= c <= 255 for c in value):
        raise SymbologyError(f"{name} debe ser [r,g,b] o [r,g,b,a] con enteros de 0 a 255.")
    return list(value)


def _color_map(value: dict[str, Any] | None, name: str) -> dict[str, list[int]] | None:
    if not value:
        return None
    return {str(k): _color(v, f"{name}['{k}']") for k, v in value.items()}


def _ramp(color_ramp: str | None, colors: list[list[int]] | None) -> dict[str, Any]:
    if colors is not None and len(colors) < 2:
        raise SymbologyError("colors necesita al menos 2 colores (inicio y fin de la rampa).")
    if colors and color_ramp:
        raise SymbologyError("Usa color_ramp (rampa de un estilo de Pro) o colors (colores propios), no los dos.")
    return {"color_ramp": color_ramp or None,
            "colors": [_color(c, f"colors[{i}]") for i, c in enumerate(colors)] if colors else None}


def _classification(classes: int, method: str, breaks: list[float] | None) -> dict[str, Any]:
    if method not in CLASSIFICATION_METHODS:
        raise SymbologyError(f"method debe ser uno de {list(CLASSIFICATION_METHODS)}.")
    if not MIN_CLASSES <= int(classes) <= MAX_CLASSES:
        raise SymbologyError(f"classes debe estar entre {MIN_CLASSES} y {MAX_CLASSES}.")
    if breaks is not None:
        if not MIN_CLASSES <= len(breaks) <= MAX_CLASSES:
            raise SymbologyError(f"breaks necesita entre {MIN_CLASSES} y {MAX_CLASSES} limites superiores.")
        if any(low >= high for low, high in zip(breaks, breaks[1:])):
            raise SymbologyError("breaks debe ir en orden creciente y sin repetir valores.")
    return {"classes": int(classes), "method": CLASSIFICATION_METHODS[method],
            "breaks": [float(b) for b in breaks] if breaks else None}


def vector_request(layer: str, mode: str | None, field: str | None, field_colors: dict[str, Any] | None,
                   fill_color: Any, outline_color: Any, outline_width: float | None, color_ramp: str | None,
                   colors: list[list[int]] | None, invert: bool, classes: int, method: str,
                   breaks: list[float] | None) -> dict[str, Any]:
    """Peticion ``set_symbology`` validada. Sin ``mode``: valores unicos si hay ``field``, si no simbolo unico."""
    mode = mode or ("unique_values" if field else "single")
    if mode not in VECTOR_MODES:
        raise SymbologyError(f"mode debe ser uno de {list(VECTOR_MODES)}.")
    if mode != "single" and not field:
        raise SymbologyError(f"El modo '{mode}' necesita field (el campo que clasifica la capa).")
    if field_colors and mode != "unique_values":
        raise SymbologyError("field_colors solo aplica al modo unique_values.")
    if outline_width is not None and outline_width <= 0:
        raise SymbologyError("outline_width debe ser mayor que 0.")
    return {
        "mode": mode, "field": field or None, "field_colors": _color_map(field_colors, "field_colors"),
        "fill_color": _color(fill_color, "fill_color"), "outline_color": _color(outline_color, "outline_color"),
        "outline_width": outline_width, **_ramp(color_ramp, colors), "invert": bool(invert),
        **(_classification(classes, method, breaks) if mode == "graduated" else {}),
    }


def needs_new_bridge(request: dict[str, Any]) -> bool:
    """La peticion usa algo que solo entiende el add-in 1.10+ (los anteriores solo hacen simbolo unico y valores
    unicos con todos sus colores dados)."""
    if request.get("color_ramp") or request.get("colors"):
        return True
    return request["mode"] == "graduated" or (request["mode"] == "unique_values" and not request.get("field_colors"))


def raster_request(mode: str, bands: list[int] | None, stretch_type: str | None, min_percent: float | None,
                   max_percent: float | None, std_devs: float | None, color_ramp: str | None,
                   colors: list[list[int]] | None, invert: bool, field: str | None, classes: int, method: str,
                   breaks: list[float] | None, value_colors: dict[str, Any] | None) -> dict[str, Any]:
    """Peticion ``set_raster_symbology`` validada (las bandas se numeran desde 1)."""
    if mode not in RASTER_MODES:
        raise SymbologyError(f"mode debe ser uno de {list(RASTER_MODES)}.")
    if bands is not None:
        expected = RGB_BANDS if mode == "rgb" else 1
        if mode not in ("stretch", "rgb") or len(bands) != expected or any(int(b) < 1 for b in bands):
            raise SymbologyError("bands: [B] (desde 1) en el modo stretch o [R,G,B] en el modo rgb.")
    stretching = mode in ("stretch", "rgb")
    if not stretching and (stretch_type or min_percent is not None or max_percent is not None or std_devs is not None):
        raise SymbologyError("stretch_type, min_percent, max_percent y std_devs solo aplican a stretch y rgb.")
    if stretch_type is not None and stretch_type not in STRETCH_TYPES:
        raise SymbologyError(f"stretch_type debe ser uno de {list(STRETCH_TYPES)}.")
    for name, value in (("min_percent", min_percent), ("max_percent", max_percent)):
        if value is not None and not 0 <= value < 50:
            raise SymbologyError(f"{name} es el porcentaje que se recorta en ese extremo: de 0 a menos de 50.")
    if std_devs is not None and std_devs <= 0:
        raise SymbologyError("std_devs debe ser mayor que 0.")
    if mode == "rgb" and (color_ramp or colors):
        raise SymbologyError("El modo rgb no usa rampa de color: cada banda va a un canal.")
    if value_colors and mode != "unique_values":
        raise SymbologyError("value_colors solo aplica al modo unique_values.")
    if field and stretching:
        raise SymbologyError("field solo aplica a classify y unique_values.")
    return {
        "mode": mode, "bands": [int(b) for b in bands] if bands else None,
        "stretch_type": STRETCH_TYPES[stretch_type] if stretch_type else None,
        "min_percent": min_percent, "max_percent": max_percent, "std_devs": std_devs,
        **_ramp(color_ramp, colors), "invert": bool(invert), "field": field or None,
        **(_classification(classes, method, breaks) if mode == "classify" else {}),
        "value_colors": _color_map(value_colors, "value_colors"),
    }
