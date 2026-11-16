"""Proyectos: info, abrir en tu ventana, crear e importar rasters (ortomosaico/DEM)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from atlasgeo_ai.builtin_mcps.metashape.ops.common import TIMEOUT_CORTO_S, TIMEOUT_INFO_S, TIMEOUT_LARGO_S, where
from atlasgeo_ai.builtin_mcps.metashape.session import manager

RASTER_TYPES = ("orthomosaic", "dem")


def info_impl(project: str | None, chunk: Any, detail: bool, target: str) -> dict[str, Any]:
    dest, err = where(target, project)
    if err:
        return err
    return manager.call("project_info", {"detail": detail}, project=project, chunk=chunk, target=dest, timeout=TIMEOUT_INFO_S)


def open_impl(path: str, read_only: bool) -> dict[str, Any]:
    if not Path(path).is_file():
        return {"error": f"No existe el proyecto {path}."}
    return manager.call("open_project", {"path": str(Path(path).resolve()), "read_only": read_only},
                        target="live", timeout=TIMEOUT_LARGO_S, gui=True)


def create_impl(path: str, chunk_label: str | None, crs_epsg: int | None, overwrite: bool,
                target: str) -> dict[str, Any]:
    dest, err = where(target, None, needs_project=False)
    if err:
        return err
    p = Path(path)
    if p.suffix.lower() not in (".psx", ".psz"):
        return {"error": "path debe terminar en .psx (o .psz)."}
    if p.exists() and not overwrite:
        return {"error": f"Ya existe {p}. Usa overwrite=true u otro nombre (no se sobrescriben proyectos)."}
    return manager.call("create_project", {"path": str(p.resolve()), "chunk_label": chunk_label,
                                           "crs_epsg": crs_epsg, "overwrite": overwrite}, target=dest, timeout=TIMEOUT_CORTO_S)


def import_raster_impl(project: str | None, path: str, raster_type: str, crs_epsg: int | None, new_chunk: bool,
                       chunk_label: str | None, chunk: Any, options: dict[str, Any] | None, target: str,
                       timeout: float) -> dict[str, Any]:
    if raster_type not in RASTER_TYPES:
        return {"error": f"raster_type debe ser uno de {RASTER_TYPES}."}
    if not Path(path).is_file():
        return {"error": f"No existe el raster {path}."}
    dest, err = where(target, project)
    if err:
        return err
    return manager.call("import_raster", {"path": str(Path(path).resolve()), "raster_type": raster_type,
                                          "crs_epsg": crs_epsg, "new_chunk": new_chunk, "chunk_label": chunk_label,
                                          "options": options or {}},
                        project=project, chunk=chunk, target=dest, timeout=timeout)
