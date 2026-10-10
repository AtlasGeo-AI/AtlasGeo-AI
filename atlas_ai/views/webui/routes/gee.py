# ==============================================================================
# SCRIPT_ID: views_webui_routes_gee
# DESCRIPTION: Endpoints de Google Earth Engine para la WebUI: estado, iniciar sesion con
#   Google (abre la pagina de Google la primera vez), proyecto, verificacion, subir la region
#   (poligonos del usuario), vista previa en mapa con codigo, "Procesar en GEE" (composite o
#   serie de tiempo calculados en la nube; solo baja el resultado) y recetas guardadas.
# INPUTS: {"project": "str", "bbox|region": "list[float]|ruta", "date_start/date_end": "str", "sensor": "str"}
# OUTPUTS: {"status": "dict"}
# DEPENDENCIES: [fastapi, tools.gee_auth, tools.gee_recipes, builtin_mcps.gee.server]
# EPSG_TARGET: EPSG:4326 (bbox/region)
# ==============================================================================

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from fastapi import APIRouter, File, Form, UploadFile
from fastapi.responses import JSONResponse

router = APIRouter()

REGION_EXTS = (".shp", ".geojson", ".json", ".gpkg", ".kml", ".zip")
MAX_REGION_BYTES = 100 * 1024 * 1024


def _reply(res: dict[str, Any]) -> JSONResponse:
    return JSONResponse(res, status_code=400 if "error" in res else 200)


@router.get("/api/gee/status")
async def api_gee_status() -> JSONResponse:
    from atlas_ai.tools import gee_auth

    return JSONResponse(await asyncio.to_thread(gee_auth.status))


@router.post("/api/gee/login")
async def api_gee_login(payload: dict[str, Any]) -> JSONResponse:
    """Abre la pagina de Google en el navegador del usuario (primera vez o cambio de cuenta)."""
    from atlas_ai.tools import gee_auth

    return _reply(await asyncio.to_thread(gee_auth.login, force=bool(payload.get("force"))))


@router.post("/api/gee/project")
async def api_gee_project(payload: dict[str, Any]) -> JSONResponse:
    from atlas_ai.tools import gee_auth

    return _reply(gee_auth.set_project(str(payload.get("project") or "")))


@router.post("/api/gee/verify")
async def api_gee_verify(payload: dict[str, Any]) -> JSONResponse:
    from atlas_ai.tools import gee_auth

    return _reply(await asyncio.to_thread(gee_auth.verify, str(payload.get("project") or "")))


@router.post("/api/gee/logout")
async def api_gee_logout() -> JSONResponse:
    from atlas_ai.tools import gee_auth

    return _reply(await asyncio.to_thread(gee_auth.logout))


# ------------------------------- region (poligonos del usuario) -------------------------------

@router.post("/api/gee/region/upload")
async def api_gee_region_upload(files: list[UploadFile] = File(...), region_filter: str = Form("")) -> JSONResponse:
    """Guarda el/los archivos de poligonos (un .shp con sus .dbf/.shx/.prj, o .geojson/.gpkg/.kml/.zip) en
    ~/.atlasai/gee/regions y devuelve un resumen (poligonos, area, columnas) para elegir el filtro."""
    from atlas_ai.tools import gee_recipes

    if not files:
        return JSONResponse({"error": "sube al menos un archivo"}, status_code=400)
    first = Path((files[0].filename or "region").replace("\\", "/")).name
    dest = gee_recipes.regions_dir() / gee_recipes.slug(Path(first).stem)
    dest.mkdir(parents=True, exist_ok=True)
    main: Path | None = None
    for f in files:
        name = Path((f.filename or "archivo").replace("\\", "/")).name
        target = dest / name
        size = 0
        with target.open("wb") as out:
            while chunk := await f.read(1024 * 1024):
                size += len(chunk)
                if size > MAX_REGION_BYTES:
                    break
                out.write(chunk)
        if size > MAX_REGION_BYTES:
            target.unlink(missing_ok=True)
            return JSONResponse({"error": f"{name}: supera 100 MB"}, status_code=400)
        if main is None and target.suffix.lower() in REGION_EXTS:
            main = target
    if main is None:
        return JSONResponse({"error": "formato no soportado: sube .shp (con .dbf/.shx/.prj), .geojson, .gpkg, .kml o .zip"},
                            status_code=400)
    try:
        info = await asyncio.to_thread(gee_recipes.load_region, str(main), region_filter)
    except Exception as exc:  # noqa: BLE001
        return JSONResponse({"error": str(exc), "path": str(main)}, status_code=400)
    info.pop("geometry", None)
    return JSONResponse({"status": "ok", "path": str(main), **info})


@router.get("/api/gee/regions")
async def api_gee_regions() -> JSONResponse:
    from atlas_ai.tools import gee_recipes

    base = gee_recipes.regions_dir()
    items = []
    if base.is_dir():
        for p in sorted(base.rglob("*"), key=lambda q: q.stat().st_mtime, reverse=True):
            if p.is_file() and p.suffix.lower() in REGION_EXTS:
                items.append({"name": p.name, "path": str(p)})
    return JSONResponse({"regions": items[:50], "folder": str(base)})


# ------------------------------- analisis -------------------------------

def _parse(payload: dict[str, Any]) -> tuple[dict[str, Any] | None, str | None]:
    try:
        bbox = [float(v) for v in payload.get("bbox") or []]
        cloud = payload.get("max_cloud_cover")
        cloud = None if cloud in (None, "") else float(cloud)
        scale = float(payload.get("scale") or 0)
    except (TypeError, ValueError):
        return None, "bbox (4 numeros lon/lat), nubes y escala deben ser numericos."
    sensor = str(payload.get("sensor") or "sentinel2")
    if payload.get("asset"):
        sensor = "asset:" + str(payload["asset"]).strip()
    return {
        "bbox": bbox, "date_start": str(payload.get("date_start") or ""), "date_end": str(payload.get("date_end") or ""),
        "sensor": sensor, "index": str(payload.get("index") or ""), "bands": payload.get("bands") or None,
        "reducer": str(payload.get("reducer") or "median"), "cloud": cloud, "scale": scale,
        "region": str(payload.get("region") or ""), "region_filter": str(payload.get("region_filter") or ""),
    }, None


async def _ready_or_401() -> JSONResponse | None:
    from atlas_ai.tools import gee_auth

    st = await asyncio.to_thread(gee_auth.status)
    if st["ready"]:
        return None
    return JSONResponse({"error": st["next_step"], "needs_login": not st["logged_in"], "status": st},
                        status_code=401)


@router.post("/api/gee/preview")
async def api_gee_preview(payload: dict[str, Any]) -> JSONResponse:
    """Vista previa sin descargar: teselas de Google + estadisticas + codigo (JS y Python). Guarda la receta."""
    guard = await _ready_or_401()
    if guard:
        return guard
    from atlas_ai.builtin_mcps.gee import server as gs

    a, err = _parse(payload)
    if err:
        return JSONResponse({"error": err}, status_code=400)
    res = await asyncio.to_thread(
        gs._preview_impl, a["bbox"], a["date_start"], a["date_end"], a["sensor"], a["index"], a["bands"],
        a["reducer"], a["cloud"], True, a["scale"], a["region"], a["region_filter"])
    return _reply(res)


@router.post("/api/gee/script")
async def api_gee_script(payload: dict[str, Any]) -> JSONResponse:
    """Codigo equivalente (no requiere sesion de Google)."""
    from atlas_ai.builtin_mcps.gee import server as gs

    a, err = _parse(payload)
    if err:
        return JSONResponse({"error": err}, status_code=400)
    res = await asyncio.to_thread(
        gs._script_impl, a["bbox"], a["date_start"], a["date_end"], a["sensor"], a["index"], a["bands"],
        a["reducer"], a["cloud"], True, a["scale"], a["region"], a["region_filter"])
    return _reply(res)


@router.post("/api/gee/process")
async def api_gee_process(payload: dict[str, Any]) -> JSONResponse:
    """Procesar en GEE: `mode` = composite | timeseries. Si no hay sesion, responde 401 con el paso a seguir
    para que la interfaz abra el inicio de sesion de Google."""
    guard = await _ready_or_401()
    if guard:
        return guard
    from atlas_ai.builtin_mcps.gee import server as gs

    a, err = _parse(payload)
    if err:
        return JSONResponse({"error": err}, status_code=400)
    common = (a["bbox"], a["date_start"], a["date_end"], a["sensor"])
    if payload.get("mode") == "timeseries":
        res = await asyncio.to_thread(gs._timeseries_impl, *common, a["index"] or "ndvi",
                                      str(payload.get("band") or ""), a["cloud"], True, a["scale"], 500,
                                      a["region"], a["region_filter"])
    else:
        res = await asyncio.to_thread(
            gs._composite_impl, *common, a["index"], a["bands"], a["reducer"], a["cloud"], True, a["scale"],
            str(payload.get("output_path") or ""), bool(payload.get("to_drive")),
            str(payload.get("drive_folder") or ""), a["region"], a["region_filter"])
    return _reply(res)


# ------------------------------- recetas -------------------------------

@router.get("/api/gee/recipes")
async def api_gee_recipes() -> JSONResponse:
    from atlas_ai.tools import gee_recipes

    return JSONResponse({"recipes": gee_recipes.list_recipes(), "folder": str(gee_recipes.recipes_dir())})


@router.get("/api/gee/recipes/{name}")
async def api_gee_recipe(name: str) -> JSONResponse:
    from atlas_ai.tools import gee_recipes

    try:
        return JSONResponse(gee_recipes.load_recipe(name))
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=404)


@router.delete("/api/gee/recipes/{name}")
async def api_gee_recipe_delete(name: str) -> JSONResponse:
    from atlas_ai.tools import gee_recipes

    ok = gee_recipes.delete_recipe(name)
    return JSONResponse({"status": "ok"} if ok else {"error": "no existe"}, status_code=200 if ok else 404)
