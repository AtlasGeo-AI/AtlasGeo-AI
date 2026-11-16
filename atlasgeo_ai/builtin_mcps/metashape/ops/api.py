"""Toda la API: catalogo (buscar/detalle), llamada generica por ruta de objeto y codigo libre."""

from __future__ import annotations

from typing import Any

from atlasgeo_ai.builtin_mcps.metashape.core import catalog
from atlasgeo_ai.builtin_mcps.metashape.ops.common import job_root, where
from atlasgeo_ai.builtin_mcps.metashape.session import jobs, manager

KINDS = ("class", "method", "property", "constant", "function")


def search_impl(query: str, limit: int, kind: str | None) -> dict[str, Any]:
    if kind and kind not in KINDS:
        return {"error": f"kind debe ser uno de {KINDS}."}
    return catalog.search(query, max(1, min(limit, 50)), kind)


def details_impl(name: str) -> dict[str, Any]:
    return catalog.details(name)


def call_impl(object_path: str, method: str, args: list[Any] | None, kwargs: dict[str, Any] | None,
              value: Any, set_property: bool, project: str | None, chunk: Any, target: str, as_job: bool,
              timeout: float) -> dict[str, Any]:
    if not method:
        return {"error": "Falta method (nombre del metodo o propiedad)."}
    dest, err = where(target, project, needs_project=not object_path.startswith("app"))
    if err:
        return err
    body: dict[str, Any] = {"target": object_path or "chunk", "method": method, "args": args or [],
                            "kwargs": kwargs or {}}
    if set_property:
        body["value"] = value
    if as_job:
        return jobs.start("call", body, job_root(project, dest), project=project, chunk=chunk, target=dest, label=method)
    return manager.call("call", body, project=project, chunk=chunk, target=dest, timeout=timeout)


def run_code_impl(code: str, project: str | None, chunk: Any, target: str, timeout: float) -> dict[str, Any]:
    if not (code or "").strip():
        return {"error": "code vacio."}
    dest, err = where(target, project, needs_project=False)
    if err:
        return err
    return manager.call("run_code", {"code": code}, project=project, chunk=chunk, target=dest, timeout=timeout)
