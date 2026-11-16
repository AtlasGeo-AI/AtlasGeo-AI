"""Operacion `batch`: ejecuta un workflow (Batch Process) fase por fase y, al terminar, deja junto al proyecto el
reporte PDF de Metashape y el resumen de AtlasGeo (pasos, tiempos, calidad)."""

from __future__ import annotations

import os
import time
from typing import Any, Dict

from . import batch
from .context import Context, OpError
from .dispatch import op
from .ops_quality import quality


@op("batch", writes=True)
def run_batch(ctx: Context, p: Dict[str, Any]) -> Dict[str, Any]:
    pasos = p.get("pasos") or []
    if not pasos:
        raise OpError("El workflow no tiene pasos.")
    project = getattr(ctx.doc, "path", "")
    if not project:
        raise OpError("El proyecto no esta guardado (.psx): los workflows guardan tras cada paso para poder retomar.")
    desde = int(p.get("desde") or 1)
    if not 1 <= desde <= len(pasos):
        raise OpError(f"desde_paso debe estar entre 1 y {len(pasos)}.")
    inicio = time.time()
    ctx.update(force=True, workflow=p.get("workflow"), desde=desde)
    estado = batch.run(ctx, pasos, desde=desde, guarda=bool(p.get("guarda_proyecto", True)),
                       calibracion_fija=bool(p.get("calibracion_fija")))
    productos: Dict[str, Any] = {"project": project, "pasos": estado}
    if p.get("reporte", True):
        productos.update(_report(ctx, p, project, estado, inicio))
    ctx.finish(productos)
    return productos


def _report(ctx: Context, p: Dict[str, Any], project: str, estado: list, inicio: float) -> Dict[str, Any]:
    """PDF de Metashape (si hay camaras alineadas) y resumen de AtlasGeo. Si el reporte falla, el workflow no se
    marca como fallido."""
    paths = batch.summary_paths(project)
    out: Dict[str, Any] = {}
    ctx.stage("Reporte", 99.0, "generando reporte")
    chunk = ctx.chunk(required=False)
    try:
        calidad = quality(ctx, {}) if chunk is not None else {}
    except Exception as exc:  # noqa: BLE001
        calidad = {"error": str(exc)[:200]}
    if chunk is not None and calidad.get("aligned"):
        try:
            chunk.exportReport(path=paths["pdf"], title=f"{p.get('workflow') or 'Workflow'} · AtlasGeo")
            out["reporte_metashape"] = paths["pdf"]
        except Exception as exc:  # noqa: BLE001
            out["reporte_metashape_error"] = str(exc)[:200]
    resumen = {"workflow": p.get("workflow"), "version": p.get("version"), "proyecto": project,
               "inicio": time.strftime("%Y-%m-%d %H:%M", time.localtime(inicio)),
               "fin": time.strftime("%Y-%m-%d %H:%M"), "duracion_min": round((time.time() - inicio) / 60, 1),
               "pasos": estado, "calidad": calidad, **out}
    try:
        batch.write_summary(paths["json"], resumen)
        out["reporte_atlasgeo"] = paths["md"] if os.path.isfile(paths["md"]) else paths["json"]
    except OSError as exc:
        out["reporte_atlasgeo_error"] = str(exc)[:200]
    out["calidad"] = {k: calidad.get(k) for k in ("aligned", "cameras", "aligned_pct", "dem_resolution_m",
                                                  "orthomosaic_resolution_m")}
    return out
