"""Traduccion entre objetos de Metashape y JSON: valores de salida, enums por nombre y rutas de objeto."""

from __future__ import annotations

import re
from typing import Any

from .context import Context, OpError

_MAX_ITEMS = 200
_PATH_SEG = re.compile(r"^([A-Za-z_]\w*)(?:\[(-?\d+)\])?$")
ROOTS = ("app", "document", "chunk")


def to_json(value: Any, depth: int = 2) -> Any:
    """Valor JSON de un objeto de Metashape (vectores -> listas, CRS -> nombre/WKT, objetos -> etiqueta/clave)."""
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, dict):
        return {str(k): to_json(v, depth - 1) for k, v in list(value.items())[:_MAX_ITEMS]}
    if isinstance(value, (list, tuple, set)):
        items = list(value)
        out = [to_json(v, depth - 1) for v in items[:_MAX_ITEMS]]
        if len(items) > _MAX_ITEMS:
            out.append(f"... ({len(items) - _MAX_ITEMS} mas)")
        return out
    cls = type(value).__name__
    if cls in ("Vector", "Matrix"):
        try:
            return [float(x) for x in list(value)]
        except TypeError:
            return str(value)
    if cls == "CoordinateSystem":
        return {"name": getattr(value, "name", None), "authority": getattr(value, "authority", None)}
    if depth < 0:
        return cls
    label = getattr(value, "label", None)
    if label is not None:
        return {"type": cls, "label": label, "key": getattr(value, "key", None)}
    text = str(value)
    return text if len(text) < 400 else text[:400] + "..."


def resolve_value(M: Any, value: Any) -> Any:
    """Convierte nombres de enum ("ElevationData", "Metashape.DataSource.ElevationData") en el valor real.

    Recorre listas y dicts. Un texto que no es un atributo de Metashape se deja tal cual (rutas, etiquetas...)."""
    if isinstance(value, list):
        return [resolve_value(M, v) for v in value]
    if isinstance(value, dict):
        if set(value) == {"epsg"}:
            return M.CoordinateSystem(f"EPSG::{int(value['epsg'])}")
        return {k: resolve_value(M, v) for k, v in value.items()}
    if not isinstance(value, str) or not re.fullmatch(r"(Metashape\.)?[A-Z]\w*(\.[A-Z]\w*)*", value):
        return value
    obj: Any = M
    for part in value.split(".")[1 if value.startswith("Metashape.") else 0:]:
        if not hasattr(obj, part):
            return value
        obj = getattr(obj, part)
    return obj


def resolve_target(ctx: Context, path: str) -> Any:
    """Objeto de Metashape por ruta: `chunk`, `document`, `app`, `chunk.sensors[0]`, `chunk.markers[-1]`..."""
    parts = [p for p in (path or "chunk").strip().split(".") if p]
    if not parts or _PATH_SEG.match(parts[0]) is None or _PATH_SEG.match(parts[0]).group(1) not in ROOTS:
        raise OpError(f"Ruta de objeto no valida '{path}': empieza por {ROOTS} (p. ej. 'chunk.sensors[0]').")
    obj: Any = None
    for i, part in enumerate(parts):
        m = _PATH_SEG.match(part)
        if m is None:
            raise OpError(f"Segmento no valido '{part}' en '{path}'.")
        name, idx = m.group(1), m.group(2)
        if i == 0:
            obj = {"app": ctx.M.app, "document": ctx.doc, "chunk": None}[name]
            if name == "chunk":
                obj = ctx.chunk(int(idx)) if idx is not None else ctx.chunk()
                continue
        else:
            if name.startswith("_") or not hasattr(obj, name):
                raise OpError(f"'{type(obj).__name__}' no tiene '{name}' (ruta '{path}').")
            obj = getattr(obj, name)
        if idx is not None:
            try:
                obj = list(obj)[int(idx)]
            except (TypeError, IndexError) as exc:
                raise OpError(f"Indice {idx} fuera de rango en '{part}' ({exc}).") from exc
    return obj
