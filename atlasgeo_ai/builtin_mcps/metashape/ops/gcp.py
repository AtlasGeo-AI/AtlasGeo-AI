"""Puntos de control (GCP), deteccion de dianas y metricas de calidad."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from atlasgeo_ai.builtin_mcps.metashape.ops.common import TIMEOUT_LARGO_S, job_root, where
from atlasgeo_ai.builtin_mcps.metashape.session import jobs, manager


def import_markers_impl(project: str | None, path: str, chunk: Any, params: dict[str, Any], target: str,
                        timeout: float) -> dict[str, Any]:
    if not Path(path).is_file():
        return {"error": f"No existe el archivo de puntos {path}."}
    dest, err = where(target, project)
    if err:
        return err
    body = {"path": str(Path(path).resolve()), **{k: v for k, v in params.items() if v is not None}}
    return manager.call("import_markers", body, project=project, chunk=chunk, target=dest, timeout=timeout)


def detect_markers_impl(project: str | None, chunk: Any, target_type: str, tolerance: int,
                        options: dict[str, Any] | None, target: str) -> dict[str, Any]:
    dest, err = where(target, project)
    if err:
        return err
    return jobs.start("detect_markers", {"target_type": target_type, "tolerance": tolerance, "options": options or {}},
                      job_root(project, dest), project=project, chunk=chunk, target=dest, label="detect_markers")


def quality_impl(project: str | None, chunk: Any, target: str) -> dict[str, Any]:
    dest, err = where(target, project)
    if err:
        return err
    return manager.call("quality", {}, project=project, chunk=chunk, target=dest, timeout=TIMEOUT_LARGO_S)
