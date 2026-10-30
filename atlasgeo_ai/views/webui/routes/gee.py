# ==============================================================================
# SCRIPT_ID: views_webui_routes_gee
# DESCRIPTION: Endpoints de Google Earth Engine para la WebUI: estado y sesion con Google, proyecto,
#   area de interes (dibujada o archivo, siempre dentro de un workspace) y asset activos —que el LLM lee con gee_status— y
#   el codigo JS/Python guardado (subir, editar, borrar). El calculo lo pide el LLM; la WebUI no lo
#   ejecuta ni guarda resultados.
# INPUTS: {"project": "str", "geometry|path": "GeoJSON|ruta", "asset": "str", "code": "str"}
# OUTPUTS: {"status": "dict"}
# DEPENDENCIES: [fastapi, tools.gee_auth, tools.gee_recipes, builtin_mcps.gee.server]
# EPSG_TARGET: EPSG:4326 (bbox/region)
# ==============================================================================

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from fastapi import APIRouter
from fastapi.responses import JSONResponse

router = APIRouter()



def _reply(res: dict[str, Any]) -> JSONResponse:
    return JSONResponse(res, status_code=400 if "error" in res else 200)


@router.get("/api/gee/status")
async def api_gee_status() -> JSONResponse:
    from atlasgeo_ai.tools import gee_auth

    return JSONResponse(await asyncio.to_thread(gee_auth.status))


@router.get("/api/gee/exports")
async def api_gee_exports(refresh: bool = False) -> JSONResponse:
    """Exportaciones a Drive (tareas que siguen en Google). Con ?refresh=1 consulta su estado a Earth Engine."""
    from atlasgeo_ai.tools import gee_exports

    def _go() -> dict[str, Any]:
        warn = None
        if refresh and any(e["active"] for e in gee_exports.list_exports()):
            ee, warn = gee_exports.init_ee()
            if ee is not None:
                try:
                    gee_exports.refresh(ee)
                except Exception as exc:  # noqa: BLE001
                    warn = f"No se pudo consultar Earth Engine: {exc}"
        return {"exports": gee_exports.list_exports(), "warning": warn}

    return JSONResponse(await asyncio.to_thread(_go))


@router.post("/api/gee/login")
async def api_gee_login(payload: dict[str, Any]) -> JSONResponse:
    """Abre la pagina de Google en el navegador del usuario (primera vez o cambio de cuenta)."""
    from atlasgeo_ai.tools import gee_auth

    return _reply(await asyncio.to_thread(gee_auth.login, force=bool(payload.get("force"))))


@router.post("/api/gee/project")
async def api_gee_project(payload: dict[str, Any]) -> JSONResponse:
    from atlasgeo_ai.tools import gee_auth

    return _reply(gee_auth.set_project(str(payload.get("project") or "")))


@router.post("/api/gee/verify")
async def api_gee_verify(payload: dict[str, Any]) -> JSONResponse:
    from atlasgeo_ai.tools import gee_auth

    return _reply(await asyncio.to_thread(gee_auth.verify, str(payload.get("project") or "")))


@router.post("/api/gee/logout")
async def api_gee_logout() -> JSONResponse:
    from atlasgeo_ai.tools import gee_auth

    return _reply(await asyncio.to_thread(gee_auth.logout))


# ------------------------------- area desde el workspace -------------------------------

VECTOR_EXTS = (".shp", ".geojson", ".json", ".gpkg", ".kml", ".kmz", ".zip")


def _workspace_roots(*, only_active: bool = True) -> dict[str, Path]:
    """Workspaces con los que se puede trabajar desde esta vista: por defecto SOLO los activos."""
    from atlasgeo_ai.tools.config_store import AtlasConfig

    cfg = AtlasConfig()
    active = set(cfg.get_active_workspaces())
    out: dict[str, Path] = {}
    for name, w in cfg.list_workspaces().items():
        if only_active and name not in active:
            continue
        try:
            out[name] = Path(w["path"]).resolve()
        except (OSError, KeyError):
            continue
    return out


@router.get("/api/gee/workspace-vectors")
async def api_gee_workspace_vectors() -> JSONResponse:
    """Archivos de poligonos de los workspaces ACTIVOS (del catalogo de cada workspace)."""
    from atlasgeo_ai.gateway import workspace as ws

    items: list[dict[str, Any]] = []
    for name, root in _workspace_roots().items():
        try:
            cat = (await asyncio.to_thread(ws.get_catalog, name)).get("catalog", {})
        except (KeyError, FileNotFoundError, ValueError, OSError):
            continue
        rows = list(cat.get("vectores", [])) + [f for f in cat.get("bases_datos_espaciales", [])
                                                 if str(f.get("path", "")).lower().endswith(".gpkg")]
        for f in rows:
            rel = str(f.get("path", ""))
            if Path(rel).suffix.lower() not in VECTOR_EXTS:
                continue                                  # .dbf y demas sidecars de un shapefile
            items.append({"workspace": name, "path": rel, "abs_path": str(root / rel), "size": f.get("size", 0)})
    items.sort(key=lambda r: (r["workspace"], r["path"].lower()))
    return JSONResponse({"files": items[:500], "workspaces": list(_workspace_roots()),
                         "registered": len(_workspace_roots(only_active=False)), "active": ws.focus_workspace()})


@router.post("/api/gee/aoi/file")
async def api_gee_aoi_file(payload: dict[str, Any]) -> JSONResponse:
    """Marca un archivo de poligonos del workspace como area activa y devuelve su geometria."""
    from atlasgeo_ai.tools import gee_recipes

    path = Path(str(payload.get("path") or ""))
    if path.suffix.lower() not in VECTOR_EXTS:
        return JSONResponse({"error": "formato no soportado (usa .shp, .geojson, .gpkg, .kml, .kmz o .zip)"},
                            status_code=400)
    try:
        real = path.resolve()
        if not any(real.is_relative_to(root) for root in _workspace_roots().values()):
            return JSONResponse({"error": "el archivo debe estar en un workspace activo"}, status_code=400)
        # el area es del workspace elegido en la vista; un archivo de OTRO workspace solo se usa si el usuario lo elige
        ws_name = str(payload.get("workspace") or "") or next(
            (n for n, root in _workspace_roots().items() if real.is_relative_to(root)), "")
        if ws_name not in _workspace_roots():
            return JSONResponse({"error": "elige un workspace ACTIVO para guardar el area", "needs_workspace": True},
                                status_code=400)
        info = await asyncio.to_thread(gee_recipes.set_aoi_from_file, str(real), "", ws_name)
    except Exception as exc:  # noqa: BLE001
        return JSONResponse({"error": str(exc)}, status_code=400)
    return JSONResponse({"status": "ok", "path": str(real), **info})


# ------------------------------- contexto para el LLM (area activa + asset) -------------------------------

@router.get("/api/gee/context")
async def api_gee_context(workspace: str = "") -> JSONResponse:
    """Area y asset activos DEL workspace pedido (cada workspace tiene los suyos)."""
    from atlasgeo_ai.tools import gee_recipes

    return JSONResponse(gee_recipes.load_context(workspace))


@router.post("/api/gee/aoi")
async def api_gee_aoi(payload: dict[str, Any]) -> JSONResponse:
    """Area dibujada en el mapa (GeoJSON geometry). Se guarda DENTRO del workspace elegido
    (`<workspace>/aoi/<nombre>.geojson`; solo workspaces activos) y queda como area activa para el LLM."""
    from atlasgeo_ai.gateway import workspace as ws
    from atlasgeo_ai.tools import gee_recipes

    geom = payload.get("geometry")
    if not isinstance(geom, dict):
        return JSONResponse({"error": "falta la geometria dibujada"}, status_code=400)
    name = str(payload.get("workspace") or "")
    root = _workspace_roots().get(name)
    if root is None:
        return JSONResponse({"error": "elige un workspace ACTIVO (actívalo o créalo en Trabajo → Workspaces) "
                                      "para guardar el área", "needs_workspace": True}, status_code=400)
    try:
        info = await asyncio.to_thread(gee_recipes.set_aoi_from_geometry, geom, root / "aoi",
                                       str(payload.get("name") or "aoi_dibujada"), name)
        await asyncio.to_thread(ws.refresh_workspace, name)        # que aparezca en el catalogo
    except Exception as exc:  # noqa: BLE001
        return JSONResponse({"error": str(exc)}, status_code=400)
    return JSONResponse({"status": "ok", "workspace": name, **info})


@router.delete("/api/gee/aoi")
async def api_gee_aoi_clear(workspace: str = "") -> JSONResponse:
    from atlasgeo_ai.tools import gee_recipes

    try:
        gee_recipes.clear_aoi(workspace)
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    return JSONResponse({"status": "ok"})


@router.get("/api/gee/assets")
async def api_gee_assets(parent: str = "") -> JSONResponse:
    """Assets del usuario en su proyecto/cuenta de Earth Engine (solo metadatos), para elegir uno como entrada."""
    from atlasgeo_ai.tools import gee_assets, gee_auth, gee_exports

    def _go() -> dict[str, Any]:
        ee, err = gee_exports.init_ee()
        if ee is None:
            return {"error": err or "Earth Engine no esta listo"}
        try:
            return gee_assets.list_assets(ee, gee_auth.status().get("project") or "", parent)
        except Exception as exc:  # noqa: BLE001
            return {"error": gee_auth._explain(str(exc))}

    return _reply(await asyncio.to_thread(_go))


@router.post("/api/gee/asset")
async def api_gee_asset(payload: dict[str, Any]) -> JSONResponse:
    from atlasgeo_ai.tools import gee_recipes

    try:
        return JSONResponse({"status": "ok", **gee_recipes.set_asset(str(payload.get("asset") or ""),
                                                                      str(payload.get("workspace") or ""))})
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


# ------------------------------- codigo guardado (JS/Python; se guarda, no se ejecuta) -------------------------------

def _lang(v: Any) -> str:
    """'py' | 'js'. ValueError si no es ninguno (antes `both`/basura caian en js sin avisar)."""
    s = str(v or "").strip().lower()
    if s in ("py", "python"):
        return "py"
    if s in ("js", "javascript"):
        return "js"
    raise ValueError("lang debe ser 'py' o 'js'")


@router.get("/api/gee/prefs")
async def api_gee_prefs() -> JSONResponse:
    from atlasgeo_ai.tools import gee_recipes

    return JSONResponse({"script_lang": gee_recipes.script_lang()})


@router.post("/api/gee/prefs")
async def api_gee_prefs_set(payload: dict[str, Any]) -> JSONResponse:
    """Lenguaje en el que AtlasGeo guarda el codigo GEE que genera el LLM: py | js | both."""
    from atlasgeo_ai.tools import gee_recipes

    try:
        return JSONResponse({"status": "ok", "script_lang": gee_recipes.set_script_lang(str(payload.get("script_lang") or ""))})
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


@router.get("/api/gee/scripts")
async def api_gee_scripts() -> JSONResponse:
    from atlasgeo_ai.tools import gee_recipes

    return JSONResponse({"scripts": gee_recipes.list_scripts(), "folder": str(gee_recipes.scripts_dir())})


@router.get("/api/gee/scripts/{lang}/{name}")
async def api_gee_script_get(lang: str, name: str) -> JSONResponse:
    from atlasgeo_ai.tools import gee_recipes

    try:
        lg = _lang(lang)
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    try:
        return JSONResponse(gee_recipes.load_script(name, lg))
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=404)


@router.post("/api/gee/scripts")
async def api_gee_script_save(payload: dict[str, Any]) -> JSONResponse:
    """Guarda (o actualiza) un script propio: JS del Code Editor o Python con earthengine-api."""
    from atlasgeo_ai.tools import gee_recipes

    try:
        res = gee_recipes.save_script(str(payload.get("name") or ""), _lang(payload.get("lang")),
                                      str(payload.get("code") or ""))   # _lang invalido -> 400
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    return JSONResponse({"status": "ok", **res})


@router.delete("/api/gee/scripts/{lang}/{name}")
async def api_gee_script_delete(lang: str, name: str) -> JSONResponse:
    from atlasgeo_ai.tools import gee_recipes

    try:
        ok = gee_recipes.delete_script(name, _lang(lang))
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    return JSONResponse({"status": "ok"} if ok else {"error": "no existe"}, status_code=200 if ok else 404)
