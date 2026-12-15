"""Parte de AtlasGeo AI -- MCP de ArcGIS Pro: ejecuta codigo Python con arcpy (``run_arcpy_code``).

Lo usan los dos modos de la tool, asi se comportan igual:

* sin ventana: ``worker.py`` (accion ``run_code``), en el Python de ArcGIS Pro y sin proyecto abierto;
* en vivo: ``AtlasGeoCode.pyt`` (herramienta ``RunCode``), que el add-in ejecuta DENTRO de ArcGIS Pro; ahi
  ``PROJECT`` es ``arcpy.mp.ArcGISProject("CURRENT")``: el proyecto abierto, con sus mapas, capas y layouts.

El codigo recibe ``arcpy``, ``ARGS`` (sus datos), ``PROJECT`` y ``MAP`` (el mapa activo, o el primero) cuando hay
proyecto, y puede dejar un resultado estructurado en ``_result``; lo que imprime se devuelve en ``output``. Como en
``execute_code`` de QGIS. La revision de seguridad del codigo la hace ``server.py`` antes de enviarlo. No importa
arcpy: lo recibe de quien lo llama.
"""

from __future__ import annotations

import contextlib
import io
import json
import traceback
from typing import Any

OUTPUT_CHARS = 20_000
TRACEBACK_CHARS = 4_000


def _jsonable(value: Any) -> Any:
    """`_result` tal cual si se puede pasar a JSON; si no, su texto."""
    try:
        json.dumps(value)
        return value
    except (TypeError, ValueError):
        return str(value)


def active_map(project: Any) -> Any:
    """Mapa activo del proyecto (en vivo) o el primero (sin ventana no hay mapa activo); None si no tiene mapas."""
    current = getattr(project, "activeMap", None)
    if current is not None:
        return current
    maps = project.listMaps() if hasattr(project, "listMaps") else []
    return maps[0] if maps else None


def run(code: str, args: dict[str, Any] | None, arcpy_module: Any, project: Any = None) -> dict[str, Any]:
    """Ejecuta `code` y devuelve {ok, output, result?} o {ok: False, error, traceback, output}."""
    namespace: dict[str, Any] = {"__name__": "__atlasgeo_code__", "arcpy": arcpy_module,
                                 "ARGS": dict(args or {}), "_result": None}
    if project is not None:
        namespace["PROJECT"] = project
        namespace["MAP"] = active_map(project)
    captured = io.StringIO()
    try:
        with contextlib.redirect_stdout(captured):
            exec(compile(code, "<run_arcpy_code>", "exec"), namespace)  # revisado por server.py
    except (Exception, SystemExit) as exc:  # noqa: BLE001 - el codigo del usuario puede lanzar cualquier error y se devuelve como resultado
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}", "traceback": traceback.format_exc()[-TRACEBACK_CHARS:],
                "output": captured.getvalue()[-OUTPUT_CHARS:]}
    out: dict[str, Any] = {"ok": True, "output": captured.getvalue()[-OUTPUT_CHARS:]}
    if namespace.get("_result") is not None:
        out["result"] = _jsonable(namespace["_result"])
    return out
