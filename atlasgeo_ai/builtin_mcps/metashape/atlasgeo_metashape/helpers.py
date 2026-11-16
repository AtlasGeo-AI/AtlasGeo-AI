"""Utilidades comunes de las operaciones: llamar a la API con `options` del usuario y validar rutas de salida.

No depende de ningun modulo `ops_*`, para que todos puedan importarlo sin ciclos.
"""

from __future__ import annotations

import os
from typing import Any, Callable, Dict

from .context import Context, OpError
from .serialize import resolve_value


def user_options(ctx: Context, p: Dict[str, Any]) -> Dict[str, Any]:
    """`options` del pedido con los enums de Metashape resueltos por nombre."""
    return resolve_value(ctx.M, p.get("options") or {})


def call_api(fn: Callable, defaults: Dict[str, Any], options: Dict[str, Any], progress: Callable) -> Any:
    """Llama a un metodo de la API con los valores de AtlasGeo sobrescritos por los del usuario."""
    return fn(progress=progress, **{**defaults, **options})


def export_target(p: Dict[str, Any]) -> str:
    """Ruta de salida validada: no sobrescribe sin `overwrite` y crea la carpeta."""
    path = p.get("path") or ""
    if not path:
        raise OpError("Falta path de salida.")
    if os.path.exists(path) and not p.get("overwrite"):
        raise OpError(f"Ya existe {path}. Usa overwrite=true u otra ruta (no se sobrescriben productos).")
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    return path
