# ==============================================================================
# SCRIPT_ID: qgis_mcp_outguard
# DESCRIPTION: Guarda de rutas de ESCRITURA del MCP de QGIS (mismo criterio fail-closed que PathGuard de ArcGIS).
#   Solo deja escribir dentro de los workspaces registrados en AtlasGeo (+ QGIS_MCP_ALLOWED_ROOTS), crea la
#   carpeta de salida (los algoritmos gdal:* devolvian exito sin escribir nada si no existia) y comprueba
#   despues que el archivo existe de verdad.
# INPUTS: {"params": "dict de parametros de run_processing", "path": "str ruta de salida"}
# OUTPUTS: {"paths": "list[Path] salidas confirmadas"}
# DEPENDENCIES: []
# EPSG_TARGET: n/a
# ==============================================================================
from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

ENV_ALLOWED_ROOTS = "QGIS_MCP_ALLOWED_ROOTS"

# Valores de OUTPUT que NO son una ruta de archivo (capas temporales, proveedores, "no guardar").
_NOT_A_FILE = ("temporary_output", "memory:", "ogr:", "postgres:", "postgis:", "spatialite:", "sqlite:", "skip_output")


class PathAccessError(ValueError):
    """Ruta de escritura fuera de los workspaces autorizados (o sin ningun workspace configurado)."""


def allowed_roots() -> list[Path]:
    """Raices de .env/entorno MAS las carpetas de los workspaces registrados (registrar un workspace es la
    autorizacion del usuario). Se relee en cada llamada: un workspace nuevo vale sin reiniciar el MCP."""
    raw = [r for r in os.getenv(ENV_ALLOWED_ROOTS, "").split(os.pathsep) if r.strip()]
    try:
        from atlasgeo_ai.tools.config_store import AtlasConfig

        for entry in AtlasConfig().list_workspaces().values():
            p = str((entry or {}).get("path", "")).strip()
            if p:
                raw.append(p)
    except Exception:  # noqa: BLE001 - un registro ilegible no puede impedir arrancar
        logger.warning("No se pudo leer el registro de workspaces; solo valen las raices de %s", ENV_ALLOWED_ROOTS, exc_info=True)
    roots: list[Path] = []
    for r in raw:
        try:
            rp = Path(r).expanduser().resolve()
        except (OSError, ValueError, RuntimeError):
            continue
        if rp not in roots:
            roots.append(rp)
    return roots


def confine(raw_path: str, *, make_parent: bool = True) -> Path:
    """Devuelve la ruta absoluta si esta dentro de un workspace; si no, PathAccessError. Crea la carpeta padre."""
    if raw_path is None or not str(raw_path).strip():
        raise PathAccessError("Se recibio una ruta de salida vacia.")
    try:
        candidate = Path(str(raw_path)).expanduser().resolve()
    except (OSError, ValueError, RuntimeError) as exc:
        raise PathAccessError(f"Ruta invalida: {raw_path!r} ({exc})") from exc
    roots = allowed_roots()
    if not roots:
        raise PathAccessError(
            "No hay ningun workspace registrado ni QGIS_MCP_ALLOWED_ROOTS: no se permite escribir archivos. "
            "Registra un workspace (atlasgeo add-workspace) o crea uno con workspace_create."
        )
    if not any(candidate == r or r in candidate.parents for r in roots):
        raise PathAccessError(
            f"Ruta '{candidate}' fuera de los workspaces autorizados: {', '.join(str(r) for r in roots)}. "
            "Guarda dentro de la carpeta del workspace (p. ej. <workspace>/outputs/...)."
        )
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
