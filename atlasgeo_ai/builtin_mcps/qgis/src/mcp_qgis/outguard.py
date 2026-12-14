"""Guarda de rutas de ESCRITURA del MCP de QGIS (el PathGuard comun con ArcGIS Pro). Solo deja escribir
dentro de los workspaces registrados en AtlasGeo (+ QGIS_MCP_ALLOWED_ROOTS), crea la carpeta de
salida (los algoritmos gdal:* devolvian exito sin escribir nada si no existia) y comprueba despues que el
archivo existe de verdad."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from atlasgeo_ai.builtin_mcps.path_guard import PathAccessError, PathGuard

ENV_ALLOWED_ROOTS = "QGIS_MCP_ALLOWED_ROOTS"
_GUARD = PathGuard.from_env(ENV_ALLOWED_ROOTS)

# Valores de OUTPUT que NO son una ruta de archivo (capas temporales, proveedores, "no guardar").
_NOT_A_FILE = ("temporary_output", "memory:", "ogr:", "postgres:", "postgis:", "spatialite:", "sqlite:", "skip_output")

__all__ = ["ENV_ALLOWED_ROOTS", "PathAccessError", "confine", "confined_output", "output_paths", "prepare_outputs",
           "verify_outputs"]


def confine(raw_path: str, *, make_parent: bool = True) -> Path:
    """Devuelve la ruta absoluta si esta dentro de un workspace; si no, PathAccessError. Crea la carpeta padre."""
    candidate = _GUARD.resolve(raw_path)
    if make_parent:
        try:
            candidate.parent.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise PathAccessError(f"No se pudo crear la carpeta de salida {candidate.parent}: {exc}") from exc
    return candidate


def _looks_like_file(value: str) -> bool:
    v = value.strip()
    if not v or v.lower().startswith(_NOT_A_FILE):
        return False
    return "/" in v or "\\" in v or bool(os.path.splitext(v)[1])


def output_paths(params: dict[str, Any] | None) -> list[str]:
    """Valores de `parameter` que son rutas de SALIDA (clave que contiene OUTPUT y valor con forma de ruta)."""
    found: list[str] = []
    for key, value in (params or {}).items():
        if "OUTPUT" in str(key).upper() and isinstance(value, str) and _looks_like_file(value):
            found.append(value)
    return found


def prepare_outputs(params: dict[str, Any] | None) -> list[Path]:
    """Valida cada salida contra los workspaces y crea sus carpetas. Lanza PathAccessError si alguna no vale."""
    return [confine(p) for p in output_paths(params)]


def verify_outputs(paths: list[Path], algorithm: str) -> None:
    """Un algoritmo que dice haber terminado pero no dejo su archivo es un fallo, no un exito."""
    missing = [str(p) for p in paths if not p.exists()]
    if missing:
        raise RuntimeError(
            f"{algorithm} termino sin error pero NO creo la salida: {', '.join(missing)}. "
            "Revisa que las capas de entrada se solapen y que la ruta sea escribible."
        )


def confined_output(path: str) -> tuple[str, dict | None]:
    """Valida una ruta de salida contra los workspaces. Devuelve (ruta absoluta, None) o (ruta original, error)."""
    try:
        return str(confine(path)), None
    except PathAccessError as exc:
        return path, {"error": f"Ruta de salida rechazada: {exc}"}
