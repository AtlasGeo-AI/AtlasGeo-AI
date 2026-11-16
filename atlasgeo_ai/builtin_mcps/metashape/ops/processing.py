"""Procesamiento como jobs: etapas sueltas (`run_stage`) y pipeline completo desde fotos (`process_photos`)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from atlasgeo_ai.builtin_mcps.metashape.atlasgeo_metashape.crs import ALTURAS_FOTOS, GEOIDES
from atlasgeo_ai.builtin_mcps.metashape.atlasgeo_metashape.ops_stages import EXPORT_NAMES, PIPELINE_PRODUCTS, STAGES
from atlasgeo_ai.builtin_mcps.metashape.ops.common import (
    QUALITIES,
    job_root,
    where,
    workspace_epsg,
    workspace_fotogrametria,
)
from atlasgeo_ai.builtin_mcps.metashape.ops.setup import list_photos_impl
from atlasgeo_ai.builtin_mcps.metashape.session import jobs


def _check_altura(geoide: str | None, altura_fotos: str | None) -> dict[str, Any] | None:
    if geoide and str(geoide).upper().replace(" ", "") not in GEOIDES:
        return {"error": f"geoide debe ser uno de {list(GEOIDES)} (o vacio: solo UTM)."}
    if altura_fotos and altura_fotos not in ALTURAS_FOTOS:
        return {"error": f"altura_fotos debe ser una de {list(ALTURAS_FOTOS)}."}
    return None


def _altura_efectiva(geoide: str | None, altura_fotos: str | None, cfg: dict[str, Any]) -> dict[str, Any]:
    """Geoide y tipo de altura: lo pedido en el chat manda; si no, lo configurado en el workspace. Elegir un geoide
    en el workspace ya dice que las fotos traen altura elipsoidal (si ya fuera sobre el nivel del mar, el usuario
    elige 'solo UTM'): AtlasGeo no la adivina."""
    if geoide:
        return {"geoide": geoide, "altura_fotos": altura_fotos or "auto"}
    if cfg.get("geoide"):
        return {"geoide": cfg["geoide"], "altura_fotos": "elipsoidal"}
    return {"geoide": None, "altura_fotos": None}


def run_stage_impl(project: str | None, stage: str, chunk: Any, params: dict[str, Any], target: str) -> dict[str, Any]:
    if stage not in STAGES:
        return {"error": f"stage debe ser una de {list(STAGES)}."}
    if params.get("quality", "medium") not in QUALITIES:
        return {"error": f"quality debe ser una de {QUALITIES}."}
    if stage == "add_photos":
        info = list_photos_impl(params.get("photos_dir") or "")
        if "error" in info:
            return info
        cfg = workspace_fotogrametria(project, params.get("photos_dir"))
        params = {**params, "crs_workspace": workspace_epsg(project, params.get("photos_dir")),
                  **_altura_efectiva(params.get("geoide"), params.get("altura_fotos"), cfg)}
        err = _check_altura(params.get("geoide"), params.get("altura_fotos"))
        if err:
            return err
    if stage == "export":
        out = params.get("path") or ""
        if not out:
            return {"error": "Para stage='export' indica product y path de salida."}
        if Path(out).exists() and not params.get("overwrite"):
            return {"error": f"Ya existe {out}. Usa overwrite=true u otra ruta (no se sobrescriben productos)."}
    dest, err = where(target, project)
    if err:
        return err
    root = job_root(project, dest)              # en tu ventana: la carpeta del .psx abierto (dice el workspace)
    if stage == "align" and not params.get("calibracion_fija"):
        params = {**params, "calibracion_fija": workspace_fotogrametria(project, str(root))["calibracion_fija"] or None}
    params = {k: v for k, v in params.items() if v is not None}
    return jobs.start("run_stage", {"stage": stage, **params}, root, project=project, chunk=chunk,
                      target=dest, label=stage)


def process_photos_impl(photos_dir: str, output_dir: str, name: str, quality: str, products: list[str] | None,
                        crs_epsg: int | None, overwrite: bool, multispectral: bool, use_sun_sensor: bool,
                        target: str, calibracion_fija: bool = False, geoide: str | None = None,
                        altura_fotos: str = "auto") -> dict[str, Any]:
    if quality not in QUALITIES:
        return {"error": f"quality debe ser una de {QUALITIES}"}
    cfg = workspace_fotogrametria(output_dir, photos_dir)
    alt = _altura_efectiva(geoide, altura_fotos, cfg)
    geoide, altura_fotos = alt["geoide"], alt["altura_fotos"]
    calibracion_fija = calibracion_fija or cfg["calibracion_fija"]
    err = _check_altura(geoide, altura_fotos)
    if err:
        return err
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
              "products": products or list(PIPELINE_PRODUCTS), "crs_epsg": crs_epsg,
              "crs_workspace": workspace_epsg(str(out), str(photos)), "geoide": geoide,
              "altura_fotos": altura_fotos, "overwrite": overwrite,
              "multispectral": multispectral, "use_sun_sensor": use_sun_sensor,
              "calibracion_fija": bool(calibracion_fija)}
    res = jobs.start("pipeline", params, out, target=dest, label=safe)
    if "job_id" in res:
        res.update(photos=info["count"], output_dir=str(out), quality=quality)
    return res
