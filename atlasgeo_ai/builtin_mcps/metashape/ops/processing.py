"""Procesamiento como jobs: etapas sueltas (`run_stage`) y pipeline completo desde fotos (`process_photos`)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from atlasgeo_ai.builtin_mcps.metashape.atlasgeo_metashape.ops_stages import EXPORT_NAMES, PIPELINE_PRODUCTS, STAGES
from atlasgeo_ai.builtin_mcps.metashape.ops.common import QUALITIES, job_root, where
from atlasgeo_ai.builtin_mcps.metashape.ops.setup import list_photos_impl
from atlasgeo_ai.builtin_mcps.metashape.session import jobs


def run_stage_impl(project: str | None, stage: str, chunk: Any, params: dict[str, Any], target: str) -> dict[str, Any]:
    if stage not in STAGES:
        return {"error": f"stage debe ser una de {list(STAGES)}."}
    if params.get("quality", "medium") not in QUALITIES:
        return {"error": f"quality debe ser una de {QUALITIES}."}
    if stage == "add_photos":
        info = list_photos_impl(params.get("photos_dir") or "")
        if "error" in info:
            return info
    if stage == "export":
        out = params.get("path") or ""
        if not out:
            return {"error": "Para stage='export' indica product y path de salida."}
        if Path(out).exists() and not params.get("overwrite"):
            return {"error": f"Ya existe {out}. Usa overwrite=true u otra ruta (no se sobrescriben productos)."}
    dest, err = where(target, project)
    if err:
        return err
    params = {k: v for k, v in params.items() if v is not None}
    return jobs.start("run_stage", {"stage": stage, **params}, job_root(project, dest), project=project, chunk=chunk,
                      target=dest, label=stage)


def process_photos_impl(photos_dir: str, output_dir: str, name: str, quality: str, products: list[str] | None,
                        crs_epsg: int | None, overwrite: bool, multispectral: bool, use_sun_sensor: bool,
                        target: str) -> dict[str, Any]:
    if quality not in QUALITIES:
        return {"error": f"quality debe ser una de {QUALITIES}"}
    bad = [p for p in (products or []) if p not in PIPELINE_PRODUCTS]
    if bad:
        return {"error": f"products inválidos {bad}; válidos: {list(PIPELINE_PRODUCTS)}"}
    info = list_photos_impl(photos_dir)
    if "error" in info:
        return info
    if info["count"] < 3:
        return {"error": info["warning"]}
    if not str(output_dir or "").strip():
        return {"error": "output_dir es obligatorio (una cadena vacia escribiria en el directorio de trabajo)."}
    safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in name) or "proyecto"
    out = Path(output_dir).resolve()
    photos = Path(photos_dir).resolve()
    if photos in out.parents or out == photos:
        return {"error": "output_dir no puede estar dentro de photos_dir (no se modifican las fotos originales)."}
    targets = [out / f"{safe}.psx", *(out / EXPORT_NAMES[p].format(safe) for p in (products or PIPELINE_PRODUCTS))]
    existing = [t.name for t in targets if t.exists()]
    if existing and not overwrite:
        return {"error": f"Ya existe {', '.join(existing)} en {out}. Usa otro name u overwrite=true."}
    dest, err = where(target, None, needs_project=False)
    if err:
        return err
    params = {"photos_dir": str(photos), "output_dir": str(out), "name": safe, "quality": quality,
              "products": products or list(PIPELINE_PRODUCTS), "crs_epsg": crs_epsg, "overwrite": overwrite,
              "multispectral": multispectral, "use_sun_sensor": use_sun_sensor}
    res = jobs.start("pipeline", params, out, target=dest, label=safe)
    if "job_id" in res:
        res.update(photos=info["count"], output_dir=str(out), quality=quality)
    return res
