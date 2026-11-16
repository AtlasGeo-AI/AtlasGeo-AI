"""Multiespectral: calibracion de reflectancia y exportacion de bandas/indices (jobs)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from atlasgeo_ai.builtin_mcps.metashape.ops.common import job_root, where
from atlasgeo_ai.builtin_mcps.metashape.session import jobs


def calibrate_impl(project: str | None, chunk: Any, use_panels: bool, use_sun_sensor: bool, locate_panels: bool,
                   target: str) -> dict[str, Any]:
    if not (use_panels or use_sun_sensor):
        return {"error": "Activa use_panels y/o use_sun_sensor."}
    dest, err = where(target, project)
    if err:
        return err
    return jobs.start("calibrate_reflectance", {"use_panels": use_panels, "use_sun_sensor": use_sun_sensor,
                                                "locate_panels": locate_panels},
                      job_root(project, dest), project=project, chunk=chunk, target=dest, label="calibrate_reflectance")


def _check_output(path: str, overwrite: bool) -> dict[str, Any] | None:
    if not path:
        return {"error": "Falta path de salida (.tif)."}
    if Path(path).exists() and not overwrite:
        return {"error": f"Ya existe {path}. Usa overwrite=true u otra ruta (no se sobrescriben productos)."}
    return None


def export_index_impl(project: str | None, chunk: Any, formula: str | list[str], path: str, overwrite: bool,
                      options: dict[str, Any] | None, target: str) -> dict[str, Any]:
    err = _check_output(path, overwrite)
    if err:
        return err
    if not formula:
        return {"error": "Falta formula (p. ej. '(B5-B3)/(B5+B3)'; los nombres B1..Bn los da metashape_project_info "
                         "con detail=true)."}
    dest, err2 = where(target, project)
    if err2:
        return err2
    return jobs.start("export_index", {"formula": formula, "path": str(Path(path).resolve()), "overwrite": overwrite,
                                       "options": options or {}},
                      job_root(project, dest), project=project, chunk=chunk, target=dest, label="export_index")


def export_bands_impl(project: str | None, chunk: Any, path: str, overwrite: bool, save_alpha: bool,
                      options: dict[str, Any] | None, target: str) -> dict[str, Any]:
    err = _check_output(path, overwrite)
    if err:
        return err
    dest, err2 = where(target, project)
    if err2:
        return err2
    return jobs.start("export_bands", {"path": str(Path(path).resolve()), "overwrite": overwrite,
                                       "save_alpha": save_alpha, "options": options or {}},
                      job_root(project, dest), project=project, chunk=chunk, target=dest, label="export_bands")
