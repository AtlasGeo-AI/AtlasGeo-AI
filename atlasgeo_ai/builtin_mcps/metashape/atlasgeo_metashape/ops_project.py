"""Operaciones de instalacion y proyecto: check, info, abrir, crear e importar rasters."""

from __future__ import annotations

import os
from typing import Any, Dict

from .context import Context, OpError
from .dispatch import op, open_document
from .ops_multispectral import band_names
from .serialize import resolve_value, to_json

RASTER_TYPES = {"orthomosaic": "OrthomosaicData", "dem": "ElevationData"}


@op("check")
def check(ctx: Context, p: Dict[str, Any]) -> Dict[str, Any]:
    M = ctx.M
    lic: Dict[str, Any] = {}
    try:
        license_ = M.License()
        for key in ("valid", "floating", "borrowed", "expiration"):
            if hasattr(license_, key):
                lic[key] = to_json(getattr(license_, key))
    except Exception as exc:  # noqa: BLE001
        lic["error"] = str(exc)
    gpus = []
    try:
        gpus = [{"name": d.get("name"), "vendor": d.get("vendor"), "mem_mb": int(d.get("mem_size", 0)) // 2**20}
                for d in M.app.enumGPUDevices()]
    except Exception:  # noqa: BLE001 - sin GPU o API antigua
        pass
    return {"available": True, "version": getattr(M.app, "version", None), "licensed": lic.get("valid"),
            "license": lic, "gpus": gpus, "gpu_mask": getattr(M.app, "gpu_mask", None),
            "cpu_enable": getattr(M.app, "cpu_enable", None)}


def _product(obj: Any) -> Any:
    if obj is None:
        return None
    info: Dict[str, Any] = {"label": getattr(obj, "label", None)}
    for key in ("width", "height", "resolution", "point_count", "bands"):
        if hasattr(obj, key):
            try:
                info[key] = to_json(getattr(obj, key))
            except Exception:  # noqa: BLE001
                pass
    crs = getattr(obj, "crs", None)
    if crs is not None:
        info["crs"] = getattr(crs, "name", None)
    return info


def projection_count(marker: Any) -> Any:
    """En cuantas fotos esta marcado el marcador (None si la API no lo expone)."""
    try:
        return len(list(marker.projections.keys()))
    except Exception:  # noqa: BLE001
        return None


def chunk_summary(ch: Any, detail: bool = False) -> Dict[str, Any]:
    cams = list(ch.cameras)
    aligned = sum(1 for c in cams if c.transform is not None)
    out: Dict[str, Any] = {
        "label": ch.label, "key": getattr(ch, "key", None), "enabled": getattr(ch, "enabled", True),
        "crs": getattr(ch.crs, "name", None) if ch.crs is not None else None,
        "cameras": len(cams), "aligned": aligned, "sensors": len(list(getattr(ch, "sensors", []))),
        "markers": len(list(getattr(ch, "markers", []))),
        "tie_points": len(ch.tie_points.points) if getattr(ch, "tie_points", None) is not None else 0,
        "products": {k: _product(getattr(ch, k, None)) for k in
                     ("point_cloud", "model", "tiled_model", "elevation", "orthomosaic")},
    }
    if detail:
        out["sensors_detail"] = [{"label": s.label, "bands": to_json(getattr(s, "bands", None)),
                                  "width": getattr(s, "width", None), "height": getattr(s, "height", None)}
                                 for s in ch.sensors]
        out["markers_detail"] = [{"label": m.label, "enabled": m.reference.enabled,
                                  "location": to_json(m.reference.location), "projections": projection_count(m)}
                                 for m in ch.markers]
        out["bands"] = [{"formula_name": f"B{i + 1}", "band": b} for i, b in enumerate(band_names(ch))]
        rt = getattr(ch, "raster_transform", None)
        if rt is not None:
            out["raster_transform"] = {"enabled": getattr(rt, "enabled", None), "formula": to_json(rt.formula)}
        out["primary_channel"] = getattr(ch, "primary_channel", None)
    return out


@op("project_info")
def project_info(ctx: Context, p: Dict[str, Any]) -> Dict[str, Any]:
    doc = ctx.doc
    chunks = list(doc.chunks)
    detail = bool(p.get("detail"))
    active = ctx.chunk(required=False)
    return {"project": getattr(doc, "path", "") or None, "modified": getattr(doc, "modified", None),
            "read_only": getattr(doc, "read_only", None), "active_chunk": active.label if active else None,
            "chunks": [chunk_summary(c, detail and (active is None or c is active or len(chunks) == 1))
                       for c in chunks]}


@op("open_project", opens=True)
def open_project(ctx: Context, p: Dict[str, Any]) -> Dict[str, Any]:
    path = p.get("path") or ""
    if not os.path.isfile(path):
        raise OpError(f"No existe el proyecto {path}.")
    if ctx.live and getattr(ctx.doc, "modified", False):
        raise OpError("Tu proyecto abierto tiene cambios sin guardar: guardalo (o descartalo) en Metashape y repite.")
    open_document(ctx.doc, path, read_only=bool(p.get("read_only")))
    return project_info(ctx, {})


@op("create_project", writes=True, opens=True)
def create_project(ctx: Context, p: Dict[str, Any]) -> Dict[str, Any]:
    path = p.get("path") or ""
    if not path.lower().endswith((".psx", ".psz")):
        raise OpError("path debe terminar en .psx (o .psz).")
    if os.path.exists(path) and not p.get("overwrite"):
        raise OpError(f"Ya existe {path}. Usa overwrite=true o otro nombre.")
    if ctx.live:
        if getattr(ctx.doc, "modified", False):
            raise OpError("Tu proyecto abierto tiene cambios sin guardar: guardalo en Metashape y repite.")
        ctx.doc.clear()
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    ch = ctx.doc.addChunk()
    if p.get("chunk_label"):
        ch.label = p["chunk_label"]
    if p.get("crs_epsg"):
        ch.crs = ctx.M.CoordinateSystem(f"EPSG::{int(p['crs_epsg'])}")
    ctx.doc.save(path)
    return project_info(ctx, {})


@op("import_raster", writes=True)
def import_raster(ctx: Context, p: Dict[str, Any]) -> Dict[str, Any]:
    """Importa un GeoTIFF como ortomosaico o DEM en un chunk (nuevo si `new_chunk`)."""
    M = ctx.M
    path = p.get("path") or ""
    kind = p.get("raster_type", "orthomosaic")
    if kind not in RASTER_TYPES:
        raise OpError(f"raster_type debe ser uno de {list(RASTER_TYPES)}.")
    if not os.path.isfile(path):
        raise OpError(f"No existe el raster {path}.")
    if not getattr(ctx.doc, "path", ""):
        # Metashape guarda los datos importados junto al .psx: sin proyecto guardado falla con 'Empty frame path'.
        raise OpError("El proyecto no esta guardado: crea o guarda uno (.psx) antes de importar rasters.")
    if p.get("new_chunk") or not list(ctx.doc.chunks):
        ch = ctx.doc.addChunk()
        ch.label = p.get("chunk_label") or os.path.splitext(os.path.basename(path))[0]
    else:
        ch = ctx.chunk()
    kwargs: Dict[str, Any] = {"path": path, "raster_type": getattr(M, RASTER_TYPES[kind])}
    if p.get("crs_epsg"):
        kwargs["crs"] = M.CoordinateSystem(f"EPSG::{int(p['crs_epsg'])}")
        if ch.crs is None:
            ch.crs = kwargs["crs"]
    kwargs.update(resolve_value(M, p.get("options") or {}))
    ch.importRaster(**kwargs)
    return {"chunk": ch.label, "imported": path, "raster_type": kind,
            "product": _product(ch.orthomosaic if kind == "orthomosaic" else ch.elevation)}
