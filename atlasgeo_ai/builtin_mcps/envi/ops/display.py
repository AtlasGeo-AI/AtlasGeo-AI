"""Mostrar rasters como capas en la vista de la sesion de ENVI."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from atlasgeo_ai.builtin_mcps.envi.core import install
from atlasgeo_ai.builtin_mcps.envi.idl import codegen, results
from atlasgeo_ai.builtin_mcps.envi.session import manager

DISPLAY_TIMEOUT_S = 300.0   # abrir y mostrar es rapido; el margen cubre rasters grandes en disco lento


def display_impl(paths: list[str]) -> dict[str, Any]:
    exe, err = install.need_exe()
    if err:
        return err
    missing = [p for p in paths if not Path(p).exists()]
    if missing:
        return {"error": f"No existen: {missing}"}
    body = ["v = e.GetView()"]
    try:
        for p in paths:
            body += [
                f"r = e.OpenRaster({codegen.path_lit(p)})",
                "l = v.CreateLayer(r)",
                "printf, u, 'OUT'+tab+'shown'+tab+r.URI+tab+strtrim(string(r.NCOLUMNS),2)+'x'"
                "+strtrim(string(r.NROWS),2)+'x'+strtrim(string(r.NBANDS),2)",
            ]
    except ValueError as exc:
        return {"error": f"Ruta no valida: {exc}"}
    body.append("v.Zoom, /full_extent")
    res = manager.run_body(exe, body, DISPLAY_TIMEOUT_S, gui=True)
    if "error" in res:
        return {"status": "error", **res}
    outputs, error, done = results.parse_lines(res["lines"])
    if error or not done:
        return {"status": "error", "error": error or "ENVI no pudo mostrar el raster."}
    return {"status": "ok", "shown": outputs.get("shown"), "elapsed_s": res["elapsed_s"]}


def show_into(result: dict[str, Any], rasters: list[str]) -> None:
    """Carga en la vista lo producido y anota en `result` si se mostro (un fallo al mostrar no tumba la tarea)."""
    if not rasters:
        return
    shown = display_impl(rasters)
    result["displayed"] = shown.get("status") == "ok"
    if shown.get("error"):
        result["display_error"] = shown["error"]
