# ==============================================================================
# SCRIPT_ID: views_webui_routes_map_layers
# DESCRIPTION: Capas del visor del mapa de la WebUI tomadas de los archivos de un workspace activo: lista sus vectores
#   (cada capa de un GeoPackage por separado) y rasters, y los entrega listos para dibujar (GeoJSON WGS84 o PNG con
#   simbologia). Solo lectura y en memoria: no copia ni escribe nada.
# INPUTS: {"request": "HTTP"}
# OUTPUTS: {"response": "JSON"}
# DEPENDENCIES: [fastapi, tools.layer_extract, tools.raster_preview, gateway.workspace]
# EPSG_TARGET: 4326 (vectores) / 3857 (imagen de los rasters)
# ==============================================================================

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from atlasgeo_ai.views.webui.routes.common import VECTOR_EXTS, workspace_roots

router = APIRouter()

MAX_LISTED = 500                          # archivos por tipo en el selector (un workspace de fotos puede tener miles)
MULTI_LAYER_EXTS = (".gpkg", ".sqlite")   # se listan capa por capa


def _bad(message: str) -> JSONResponse:
    return JSONResponse({"error": message}, status_code=400)


def _inside(workspace: str, rel: str, exts: tuple[str, ...]) -> Path:
    """Ruta de un archivo DENTRO de un workspace activo y con una extension permitida (si no, ValueError)."""
    root = workspace_roots().get(workspace)
    if root is None:
        raise ValueError("elige un workspace activo.")
    target = (root / rel).resolve()
    if root not in target.parents or not target.is_file():
        raise ValueError("el archivo no existe dentro del workspace.")
    if target.suffix.lower() not in exts:
        raise ValueError(f"tipo de archivo no admitido: {target.suffix or 'sin extension'}.")
    return target


def _vector_entries(root: Path, rel: str) -> list[dict[str, str]]:
    """Una entrada por capa con geometria (un GeoPackage puede tener varias)."""
    if Path(rel).suffix.lower() not in MULTI_LAYER_EXTS:
        return [{"path": rel, "layer": "", "label": rel}]
    import pyogrio

    from atlasgeo_ai.tools.layer_extract import quiet_measured

    try:
        with quiet_measured():
            listed = pyogrio.list_layers(root / rel)
    except Exception:  # noqa: BLE001 - archivo danado o bloqueado: se omite del selector
        return []
    return [{"path": rel, "layer": str(name), "label": f"{rel} › {name}"} for name, geom in listed if geom]


def _workspace_layers(workspace: str) -> dict[str, Any]:
    from atlasgeo_ai.gateway import workspace as ws
    from atlasgeo_ai.tools.raster_preview import RASTER_EXTS

    root = workspace_roots().get(workspace)
    if root is None:
        return {"error": "elige un workspace activo."}
    catalog = ws.get_catalog(workspace).get("catalog", {})
    files = [str(f.get("path", "")) for f in [*catalog.get("vectores", []), *catalog.get("bases_datos_espaciales", [])]]
    vectors: list[dict[str, str]] = []
    for rel in sorted({f for f in files if Path(f).suffix.lower() in (*VECTOR_EXTS, *MULTI_LAYER_EXTS)}, key=str.lower):
        vectors += _vector_entries(root, rel)
        if len(vectors) >= MAX_LISTED:
            break
    rasters = sorted((str(f.get("path", "")) for f in catalog.get("rasters", [])
                      if str(f.get("path", "")).lower().endswith(RASTER_EXTS)), key=str.lower)
    return {"workspace": workspace, "vectors": vectors[:MAX_LISTED],
            "rasters": [{"path": r, "label": r} for r in rasters[:MAX_LISTED]],
            "truncated": len(vectors) > MAX_LISTED or len(rasters) > MAX_LISTED}


@router.get("/api/map/workspace-layers")
async def api_map_workspace_layers(workspace: str = "") -> JSONResponse:
    """Vectores (capa por capa) y rasters de un workspace activo, segun su catalogo."""
    try:
        out = await asyncio.to_thread(_workspace_layers, workspace)
    except (KeyError, FileNotFoundError, ValueError, OSError) as exc:
        return _bad(f"no pude leer el catalogo de '{workspace}': {exc}")
    return _bad(out["error"]) if "error" in out else JSONResponse(out)


@router.post("/api/map/vector")
async def api_map_vector(payload: dict[str, Any]) -> JSONResponse:
    """Vector de un workspace en GeoJSON WGS84 (hasta PREVIEW_LIMIT entidades)."""
    from atlasgeo_ai.tools import layer_extract

    try:
        target = _inside(str(payload.get("workspace") or ""), str(payload.get("path") or ""),
                         (*VECTOR_EXTS, *MULTI_LAYER_EXTS))
        out = await layer_extract.preview(layer_extract.FILE_SOURCE, str(target), str(payload.get("layer") or ""),
                                          where=str(payload.get("where") or ""))
    except (layer_extract.ExtractError, ValueError, OSError) as exc:
        return _bad(str(exc))
    return JSONResponse(out)


def _number(value: Any) -> float | None:
    if value in (None, ""):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


@router.post("/api/map/raster")
async def api_map_raster(payload: dict[str, Any]) -> JSONResponse:
    """Raster de un workspace como PNG con simbologia: `bands` [b] con `palette`, o [r, g, b]; `vmin`/`vmax`
    vacios = automaticos (percentiles 2-98)."""
    from atlasgeo_ai.tools import raster_preview

    try:
        target = _inside(str(payload.get("workspace") or ""), str(payload.get("path") or ""),
                         raster_preview.RASTER_EXTS)
        bands = [int(b) for b in payload.get("bands") or []] or None
        out = await asyncio.to_thread(raster_preview.render, target, bands, _number(payload.get("vmin")),
                                      _number(payload.get("vmax")),
                                      str(payload.get("palette") or raster_preview.DEFAULT_PALETTE))
    except (raster_preview.PreviewError, ValueError, TypeError, OSError) as exc:
        return _bad(str(exc))
    return JSONResponse(out)


@router.post("/api/map/inspect")
async def api_map_inspect(payload: dict[str, Any]) -> JSONResponse:
    """Inspector del visor: valor de cada banda de un raster del workspace en el punto clicado (`lat`, `lon` WGS84)."""
    from atlasgeo_ai.tools import raster_preview

    try:
        target = _inside(str(payload.get("workspace") or ""), str(payload.get("path") or ""),
                         raster_preview.RASTER_EXTS)
        out = await asyncio.to_thread(raster_preview.sample, target, float(payload["lon"]), float(payload["lat"]))
    except (raster_preview.PreviewError, ValueError, TypeError, KeyError, OSError) as exc:
        return _bad(str(exc))
    return JSONResponse(out)
