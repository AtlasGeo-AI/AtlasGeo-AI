# ==============================================================================
# SCRIPT_ID: views_webui_routes_lidar
# DESCRIPTION: Endpoints REST del visor LiDAR (preview, stage, commit, descarga, modelos) (extraido de views/webui/server.py; mismo comportamiento).
# INPUTS: {"request": "HTTP"}
# OUTPUTS: {"response": "JSON/archivo"}
# DEPENDENCIES: [fastapi]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, JSONResponse

from atlasgeo_ai.tools import console, lidar_stage
from atlasgeo_ai.views.webui.routes.common import _abs, _within, clamp_int, clean_path

router = APIRouter()

MAX_PREVIEW_POINTS = 1_000_000   # tope de puntos/lado de una vista previa (evita agotar memoria con un valor enorme)
MAX_PREVIEW_SIDE = 4000


@router.get("/api/lidar/files")
async def api_lidar_files(workspace: str = "") -> JSONResponse:
    """Nubes .las/.laz leidas del disco (incluye las que acaba de crear un job), SOLO de workspaces
    activos. Con `workspace` devuelve unicamente las de ese workspace (debe estar activo)."""
    from atlasgeo_ai.tools.config_store import AtlasConfig
    from atlasgeo_ai.tools.lidar_files import scan_lidar_files

    active = AtlasConfig().get_active_workspaces()
    if workspace:
        if workspace not in active:
            return JSONResponse({"error": f"el workspace '{workspace}' no está activo (actívalo en Trabajo → Workspaces)",
                                 "active": active, "files": []}, status_code=400)
        files = await asyncio.to_thread(scan_lidar_files, workspace)
    else:
        files = []
        for name in active:
            files += await asyncio.to_thread(scan_lidar_files, name)
    return JSONResponse({"files": files, "active": active, "workspace": workspace})


@router.post("/api/lidar/preview")
async def api_lidar_preview(payload: dict[str, Any]) -> JSONResponse:
    """Lee un archivo LAS/LAZ y devuelve una muestra ligera (submuestreada si
    hace falta) apta para dibujar en un <canvas>: puntos [x_norm, y_norm,
    clasificación] con X/Y normalizados a [0,1] y el histograma de clases
    presentes. Ver `_las_preview_impl` en atlasgeo_ai/builtin_mcps/lidar/server.py."""
    raw = clean_path(payload.get("path"))
    if not raw:
        return JSONResponse({"error": "'path' requerido"}, status_code=400)
    path = _abs(raw)
    if not path.is_file():
        return JSONResponse({"error": f"archivo no encontrado: {path}"}, status_code=404)
    if not (_within(path) or lidar_stage.is_staged(path)):
        return JSONResponse({"error": "ruta fuera de workspaces/repo"}, status_code=403)
    max_points = clamp_int(payload.get("max_points") or 30000, 30000, 100, MAX_PREVIEW_POINTS)

    from atlasgeo_ai.builtin_mcps.lidar.server import _las_preview_impl

    rep = await asyncio.to_thread(_las_preview_impl, str(path), max_points)
    if "error" in rep:
        return JSONResponse(rep, status_code=400)
    rep["staged"] = lidar_stage.is_staged(path)
    rep["source"] = lidar_stage.source_of(path)
    return JSONResponse(rep)


@router.post("/api/lidar/dem-preview")
async def api_lidar_dem_preview(payload: dict[str, Any]) -> JSONResponse:
    """Superficie (DTM/DSM/CHM GeoTIFF) reducida a una rejilla ligera para verla en 3D en el visor, antes de guardarla."""
    path = _abs(clean_path(payload.get("path")))
    if not path.is_file():
        return JSONResponse({"error": f"archivo no encontrado: {path}"}, status_code=404)
    if not (_within(path) or lidar_stage.is_staged(path)):
        return JSONResponse({"error": "ruta fuera de workspaces/repo"}, status_code=403)
    from atlasgeo_ai.builtin_mcps.lidar.server import _dem_preview_impl

    rep = await asyncio.to_thread(_dem_preview_impl, str(path), clamp_int(payload.get("max_side") or 300, 300, 8, MAX_PREVIEW_SIDE))
    if "error" in rep:
        return JSONResponse(rep, status_code=400)
    rep["staged"] = lidar_stage.is_staged(path)
    rep["source"] = lidar_stage.source_of(path)
    return JSONResponse(rep)


@router.post("/api/lidar/live-preview")
async def api_lidar_live_preview(payload: dict[str, Any]) -> JSONResponse:
    """Muestra del resultado PARCIAL de un Job de zonas en curso (`<salida>.live.las`, se reescribe tras cada zona)."""
    out = _abs(clean_path(payload.get("path")))
    if not lidar_stage.is_staged(out):
        return JSONResponse({"error": "no es un resultado en vista previa"}, status_code=403)
    live = lidar_stage.live_path(out)
    if not live.is_file():
        return JSONResponse({"error": "Aún no hay zonas terminadas para mostrar"}, status_code=404)
    src = lidar_stage.source_of(out)
    from atlasgeo_ai.builtin_mcps.lidar.server import _las_preview_impl

    rep = await asyncio.to_thread(_las_preview_impl, str(live), clamp_int(payload.get("max_points") or 30000, 30000, 100, MAX_PREVIEW_POINTS), src)
    if "error" in rep:
        return JSONResponse(rep, status_code=400)
    rep.update(staged=False, live=True, source=src)
    return JSONResponse(rep)


@router.post("/api/lidar/stage-path")
async def api_lidar_stage_path(payload: dict[str, Any]) -> JSONResponse:
    """Dónde quedará el resultado de aplicar `suffix` a `path` (el visor lo abre al terminar el Job): en la vista previa,
    o con `save` directamente en el workspace (productos: MDT, DSM, CHM...) con un nombre que no pisa nada."""
    raw = clean_path(payload.get("path"))
    if not raw:
        return JSONResponse({"error": "'path' requerido"}, status_code=400)
    src = _abs(raw)
    if not (_within(src) or lidar_stage.is_staged(src)):
        return JSONResponse({"error": "ruta fuera de workspaces/repo"}, status_code=403)
    suffix, ext = str(payload.get("suffix") or "_ml"), str(payload.get("ext") or "") or None
    if payload.get("save"):
        try:
            out = await asyncio.to_thread(lidar_stage.workspace_path, str(src), suffix, ext)
        except FileNotFoundError as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)
        if not _within(Path(out)):
            return JSONResponse({"error": "La nube no está dentro de un workspace: guárdala primero o usa Descargar"},
                                status_code=403)
        return JSONResponse({"path": out, "saved": True})
    out = lidar_stage.stage_path(str(src), suffix, ext)
    return JSONResponse({"path": out})


@router.post("/api/lidar/commit")
async def api_lidar_commit(payload: dict[str, Any]) -> JSONResponse:
    """Guarda un resultado en vista previa dentro del workspace del original (copia con nombre único)."""
    path = _abs(clean_path(payload.get("path")))
    if not lidar_stage.is_staged(path):
        return JSONResponse({"error": "no es un resultado en vista previa"}, status_code=403)
    try:
        dest = await asyncio.to_thread(lidar_stage.commit, str(path), str(payload.get("name") or ""))
    except (FileNotFoundError, OSError) as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    name = console._workspace_containing(Path(dest))
    if name:
        from atlasgeo_ai.tools import resources

        await asyncio.to_thread(resources.rescan_workspace, name)
    return JSONResponse({"path": dest, "workspace": name})


@router.post("/api/lidar/discard")
async def api_lidar_discard(payload: dict[str, Any]) -> JSONResponse:
    path = _abs(clean_path(payload.get("path")))
    try:
        origin = await asyncio.to_thread(lidar_stage.discard, str(path))
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=403)
    return JSONResponse({"source": origin})


@router.get("/api/lidar/download")
async def api_lidar_download(path: str) -> FileResponse:
    """Descarga un LAS/LAZ (resultado en vista previa o nube del workspace) como archivo adjunto."""
    p = _abs(path.strip().strip('"'))
    if not (_within(p) or lidar_stage.is_staged(p)) or p.suffix.lower() not in (".las", ".laz", ".tif", ".tiff") or not p.is_file():
        raise HTTPException(status_code=404, detail="archivo no disponible")
    return FileResponse(p, media_type="application/octet-stream", filename=p.name)


@router.get("/api/lidar/models")
async def api_lidar_models() -> JSONResponse:
    from atlasgeo_ai.builtin_mcps.lidar import ml_classify

    err = ml_classify.deps_error()
    models = [] if err else await asyncio.to_thread(ml_classify.list_models)
    gpu = await asyncio.to_thread(ml_classify.gpu_status) if not err else None
    return JSONResponse({"models": models, "error": err, "gpu": gpu})
