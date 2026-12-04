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

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from atlasgeo_ai.views.webui.routes.common import VECTOR_EXTS, workspace_roots

router = APIRouter()

def _reply(res: dict[str, Any]) -> JSONResponse:
    return JSONResponse(res, status_code=400 if "error" in res else 200)


@router.get("/api/gee/status")
async def api_gee_status() -> JSONResponse:
    from atlasgeo_ai.tools import gee_auth

    return JSONResponse(await asyncio.to_thread(gee_auth.status))


@router.get("/api/gee/exports")
async def api_gee_exports(refresh: bool = False, sync: bool = False) -> JSONResponse:
    """Exportaciones a Drive (tareas que siguen en Google). Con ?refresh=1 consulta su estado a Earth Engine y
    con ?sync=1 quita las COMPLETED cuyo archivo ya no esta en tu Drive."""
    from atlasgeo_ai.tools import gee_exports

    def _go() -> dict[str, Any]:
        warn = None
        active = refresh and any(e["active"] for e in gee_exports.list_exports())
        if active or (sync and gee_exports.list_exports()):
            ee, warn = gee_exports.init_ee()
            if ee is not None:
                if active:
                    try:
                        gee_exports.refresh(ee)
                    except Exception as exc:  # noqa: BLE001
                        warn = f"No se pudo consultar Earth Engine: {exc}"
                if sync:
                    try:
                        gee_exports.sync_drive(ee)
                    except Exception as exc:  # noqa: BLE001
                        warn = f"No se pudo comprobar tu Drive (la lista puede incluir archivos ya borrados): {str(exc)[:160]}"
        return {"exports": gee_exports.list_exports(), "warning": warn}

    return JSONResponse(await asyncio.to_thread(_go))


@router.post("/api/gee/login")
async def api_gee_login(payload: dict[str, Any]) -> JSONResponse:
    """Abre la pagina de Google en el navegador del usuario (primera vez o cambio de cuenta)."""
    from atlasgeo_ai.tools import gee_auth

    return _reply(await asyncio.to_thread(gee_auth.login, force=bool(payload.get("force"))))


@router.get("/api/gee/js")
async def api_gee_js_status() -> JSONResponse:
    from atlasgeo_ai.tools import gee_runner

    return JSONResponse(await asyncio.to_thread(gee_runner.js_status))


@router.post("/api/gee/install-js")
async def api_gee_install_js() -> JSONResponse:
    """Instala el cliente JS (@google/earthengine) con npm; solo si el usuario lo pide."""
    from atlasgeo_ai.tools import gee_runner

    return _reply(await asyncio.to_thread(gee_runner.install_js_client))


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

@router.get("/api/gee/workspace-vectors")
async def api_gee_workspace_vectors() -> JSONResponse:
    """Archivos de poligonos de los workspaces ACTIVOS (del catalogo de cada workspace)."""
    from atlasgeo_ai.gateway import workspace as ws

    items: list[dict[str, Any]] = []
    for name, root in workspace_roots().items():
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
    return JSONResponse({"files": items[:500], "workspaces": list(workspace_roots()),
                         "registered": len(workspace_roots(only_active=False)), "active": ws.focus_workspace()})


SHP_SIDECARS = (".dbf", ".shx", ".prj", ".cpg", ".sbn", ".sbx", ".qix", ".qpj", ".shp.xml")


@router.delete("/api/gee/workspace-vectors")
async def api_gee_workspace_vector_delete(workspace: str, path: str) -> JSONResponse:
    """Borra del disco un asset local (vector) de un workspace ACTIVO, con los archivos que lo acompanan
    (.dbf/.shx/.prj... de un shapefile). Irreversible: la WebUI pide confirmacion antes."""
    from atlasgeo_ai.gateway import workspace as ws
    from atlasgeo_ai.tools import gee_recipes

    root = workspace_roots().get(workspace)
    if root is None:
        return JSONResponse({"error": "el workspace no esta activo"}, status_code=400)
    target = (root / path).resolve()
    if root not in target.parents or target.suffix.lower() not in VECTOR_EXTS or not target.is_file():
        return JSONResponse({"error": "solo se borran archivos vectoriales dentro del workspace"}, status_code=400)
    victims = [target]
    if target.suffix.lower() == ".shp":
        victims += [f for f in (target.with_suffix(x) for x in SHP_SIDECARS) if f.is_file()]
        victims += [f for f in (target.parent / (target.name + ".xml"),) if f.is_file()]

    def _go() -> dict[str, Any]:
        try:
            for f in victims:
                f.unlink()
            aoi = (gee_recipes.load_context(workspace).get("aoi") or {})
            if aoi.get("path") and Path(str(aoi["path"])).resolve() == target:
                gee_recipes.clear_aoi(workspace)             # el area activa apuntaba a este archivo
            ws.refresh_workspace(workspace)
        except OSError as exc:
            return {"error": f"no se pudo borrar: {exc}"}
        return {"status": "ok", "deleted": [f.name for f in victims]}

    return _reply(await asyncio.to_thread(_go))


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
        if not any(real.is_relative_to(root) for root in workspace_roots().values()):
            return JSONResponse({"error": "el archivo debe estar en un workspace activo"}, status_code=400)
        # el area es del workspace elegido en la vista; un archivo de OTRO workspace solo se usa si el usuario lo elige
        ws_name = str(payload.get("workspace") or "") or next(
            (n for n, root in workspace_roots().items() if real.is_relative_to(root)), "")
        if ws_name not in workspace_roots():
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
    root = workspace_roots().get(name)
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


def _ee_project() -> tuple[Any, str, str | None]:
    from atlasgeo_ai.tools import gee_auth, gee_exports

    ee, err = gee_exports.init_ee()
    return ee, (gee_auth.status().get("project") or ""), err


@router.post("/api/gee/assets/upload")
async def api_gee_asset_upload(request: Request) -> JSONResponse:
    """Sube un vector/GeoTIFF como asset. Multipart: `files` (varios si es un SHP con .dbf/.shx/.prj), `name`,
    `bucket` (solo GeoTIFF); o JSON-like `path` (archivo de un workspace) en lugar de `files`."""
    import tempfile

    from atlasgeo_ai.tools import gee_asset_upload

    form = await request.form()
    name, bucket, ws_path = (str(form.get(k) or "").strip() for k in ("name", "bucket", "path"))
    uploads = [f for f in form.getlist("files") if hasattr(f, "filename") and f.filename]
    main_exts = gee_asset_upload.VECTOR_EXT | gee_asset_upload.RASTER_EXT

    def _go(tmp: Path | None, main: Path | None) -> dict[str, Any]:
        ee, project, err = _ee_project()
        if ee is None:
            return {"error": err or "Earth Engine no esta listo"}
        return gee_asset_upload.upload_asset(ee, project, str(main), name, bucket)

    if uploads:
        with tempfile.TemporaryDirectory(prefix="atlasgeo_gee_") as td:
            tmp = Path(td)
            main: Path | None = None
            for f in uploads:
                dest = tmp / Path(f.filename).name              # solo el nombre: sin rutas del cliente
                dest.write_bytes(await f.read())
                if main is None and dest.suffix.lower() in main_exts:
                    main = dest
            if main is None:
                return JSONResponse({"error": "sube un .geojson, .shp (con .dbf/.shx/.prj), .gpkg, .kml, .csv o .tif"},
                                    status_code=400)
            return _reply(await asyncio.to_thread(_go, tmp, main))
    if ws_path:
        from atlasgeo_ai.gateway.pathguard import within_workspace

        main = Path(ws_path)
        if not main.is_file() or not within_workspace(main):
            return JSONResponse({"error": "el archivo debe existir dentro de un workspace registrado"}, status_code=400)
        return _reply(await asyncio.to_thread(_go, None, main))
    return JSONResponse({"error": "elige un archivo"}, status_code=400)


@router.delete("/api/gee/assets")
async def api_gee_asset_delete(id: str) -> JSONResponse:
    from atlasgeo_ai.tools import gee_asset_upload

    def _go() -> dict[str, Any]:
        ee, project, err = _ee_project()
        if ee is None:
            return {"error": err or "Earth Engine no esta listo"}
        return gee_asset_upload.delete_asset(ee, project, id)

    return _reply(await asyncio.to_thread(_go))


@router.get("/api/gee/assets/preview")
async def api_gee_asset_preview(id: str) -> JSONResponse:
    """Datos para dibujar un asset en el mapa: GeoJSON (tablas) o URL de teselas de Google (imagenes)."""
    from atlasgeo_ai.tools import gee_asset_upload, gee_asset_view

    def _go() -> dict[str, Any]:
        ee, project, err = _ee_project()
        if ee is None:
            return {"error": err or "Earth Engine no esta listo"}
        try:
            aid = gee_asset_upload.asset_id_for(project, id)
        except ValueError as exc:
            return {"error": str(exc)}
        return gee_asset_view.preview_asset(ee, aid)

    return _reply(await asyncio.to_thread(_go))


@router.get("/api/gee/assets/task/{task_id}")
async def api_gee_asset_task(task_id: str) -> JSONResponse:
    """Estado de una ingestion de asset (READY/RUNNING/COMPLETED/FAILED)."""
    def _go() -> dict[str, Any]:
        ee, _, err = _ee_project()
        if ee is None:
            return {"error": err or "Earth Engine no esta listo"}
        try:
            st = (ee.data.getTaskStatus([task_id]) or [{}])[0]
        except Exception as exc:  # noqa: BLE001
            return {"error": str(exc)[:300]}
        return {"task_id": task_id, "state": st.get("state", "UNKNOWN"), "error": st.get("error_message", "")}

    return _reply(await asyncio.to_thread(_go))


@router.get("/api/gee/scripts-repo")
async def api_gee_scripts_repo() -> JSONResponse:
    """Tu usuario del Code Editor y el repositorio de tools que le corresponde (`repo`)."""
    from atlasgeo_ai.tools import gee_scripts_repo

    return JSONResponse({"user": gee_scripts_repo.code_editor_user(), "repo": gee_scripts_repo.tools_repo()})


@router.post("/api/gee/scripts-repo")
async def api_gee_scripts_repo_set(payload: dict[str, Any]) -> JSONResponse:
    """Guarda tu usuario del Code Editor (`users/<usuario>`) y lista tus repositorios: avisa si falta el de tools."""
    from atlasgeo_ai.tools import gee_scripts_repo

    try:
        user = gee_scripts_repo.set_user(str(payload.get("user") or ""))
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)

    def _repos() -> dict[str, Any]:
        ee, _, err = _ee_project()
        if ee is None or not user:
            return {"note": err or ""}
        found = gee_scripts_repo.browse(ee, "")
        return {"repos": [r["repo"] for r in found.get("repos", [])],
                "note": found.get("note") or found.get("error") or ""}

    return JSONResponse({"status": "ok", "user": user, "repo": gee_scripts_repo.tools_repo(),
                         **await asyncio.to_thread(_repos)})


@router.get("/api/gee/previews")
async def api_gee_previews(workspace: str = "") -> JSONResponse:
    """Vistas previas vigentes (gee_preview del LLM) del workspace: el visor las agrega solas como capas."""
    from atlasgeo_ai.tools import gee_previews

    return JSONResponse({"previews": await asyncio.to_thread(gee_previews.list_previews, workspace)})


INSPECT_DEFAULT_SCALE_M = 10.0          # sin la resolucion del producto, el pixel se consulta a 10 m


@router.post("/api/gee/inspect")
async def api_gee_inspect(payload: dict[str, Any]) -> JSONResponse:
    """Inspector del visor: valor de cada banda de las vistas previas `ids` del workspace en el punto (`lat`, `lon`),
    consultado a Google a la resolucion del producto (una sola llamada). Nada se descarga."""
    from atlasgeo_ai.tools import gee_previews

    ws = str(payload.get("workspace") or "")
    try:
        lon, lat = float(payload["lon"]), float(payload["lat"])
    except (KeyError, TypeError, ValueError):
        return JSONResponse({"error": "faltan lat y lon del punto"}, status_code=400)
    ids = [str(i) for i in payload.get("ids") or []]

    def _go() -> dict[str, Any]:
        found = {i: gee_previews.find(ws, i) for i in ids}
        missing = {i: "caduco o ya no esta en el workspace" for i, (entry, _) in found.items() if entry is None}
        missing |= {i: "vuelve a generar la vista previa para poder inspeccionarla"
                    for i, (entry, graph) in found.items() if entry is not None and not graph}
        ready = {i: (entry, graph) for i, (entry, graph) in found.items() if entry is not None and graph}
        if not ready:
            return {"values": {}, "missing": missing}
        ee, _project, err = _ee_project()
        if ee is None:
            return {"error": err or "Earth Engine no esta listo"}
        point = ee.Geometry.Point([lon, lat])
        queries = {i: ee.Image(ee.deserializer.fromJSON(graph)).reduceRegion(
            ee.Reducer.first(), point, float(entry.get("native_scale_m") or INSPECT_DEFAULT_SCALE_M))
            for i, (entry, graph) in ready.items()}
        try:
            values = ee.Dictionary(queries).getInfo() or {}
        except Exception as exc:  # noqa: BLE001
            from atlasgeo_ai.tools import gee_auth

            return {"error": gee_auth._explain(str(exc))}
        return {"values": values, "missing": missing}

    return _reply(await asyncio.to_thread(_go))


# preview: vista previa en el mapa; export: descarga al workspace (a Drive si no cabe); drive: exporta a Drive
# (Mi unidad/AtlasGeo-AI/GEE/<nombre>/).
RUN_MODES = ("preview", "export", "drive")
_RUN_DESTINATIONS = {"export": "auto", "drive": "drive"}
RUN_TIMEOUT_S = 600.0                   # tope de una corrida del editor en Google


@router.post("/api/gee/run")
async def api_gee_run(payload: dict[str, Any]) -> JSONResponse:
    """Run del editor: corre el codigo sobre el area activa del workspace con los PARAMS de su cabecera.
    `mode='preview'`: una vista previa por imagen de EXPORT en el visor (temporal, nada se descarga);
    `mode='export'`: descarga EXPORT a `<workspace>/outputs/gee/` (o a Drive si no cabe en la descarga directa);
    `mode='drive'`: exporta EXPORT a Google Drive (Mi unidad/AtlasGeo-AI/GEE/<nombre>/), como tarea de Google."""
    from atlasgeo_ai.builtin_mcps.gee.engine import op_preview, op_run_code
    from atlasgeo_ai.tools import gee_recipes, gee_running

    ws = str(payload.get("workspace") or "")
    code = str(payload.get("code") or "")
    lang = "py" if payload.get("lang") == "py" else "js"
    mode = str(payload.get("mode") or "preview")
    name = str(payload.get("name") or "").strip()
    if mode not in RUN_MODES:
        return JSONResponse({"error": f"mode debe ser uno de {', '.join(RUN_MODES)}"}, status_code=400)
    if ws not in workspace_roots():
        return JSONResponse({"error": "elige un workspace ACTIVO en el visor del mapa"}, status_code=400)
    if not code.strip():
        return JSONResponse({"error": "el editor esta vacio"}, status_code=400)
    aoi = gee_recipes.load_context(ws).get("aoi") or {}
    if not aoi.get("path"):
        return JSONResponse({"error": f"el workspace {ws} no tiene area activa: elige o dibuja una en el visor "
                                      "(Área) o usa 'Usar como área' en una capa"}, status_code=400)
    try:
        params = gee_running.portable_params(code) if lang == "js" else None
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    region, region_filter = aoi["path"], aoi.get("region_filter") or ""
    if mode == "preview":
        res = await asyncio.to_thread(op_preview._preview_code_impl, code, lang, params, region, region_filter, ws,
                                      name, RUN_TIMEOUT_S)
    else:
        export = {"destination": _RUN_DESTINATIONS[mode], "name": name.rsplit("/", 1)[-1] if name else ""}
        res = await asyncio.to_thread(op_run_code._run_code_impl, code, lang, None, region, region_filter, RUN_TIMEOUT_S, ws,
                                      "", params, export=export)
        res = {k: res[k] for k in ("error", "stdout", "export", "task_ids") if k in res}
    return _reply(res)


@router.delete("/api/gee/previews")
async def api_gee_preview_remove(workspace: str = "", id: str = "") -> JSONResponse:  # noqa: A002 - nombre del parametro HTTP
    from atlasgeo_ai.tools import gee_previews

    return JSONResponse({"removed": await asyncio.to_thread(gee_previews.remove, workspace, id)})


@router.get("/api/gee/shared-repos")
async def api_gee_shared_repos() -> JSONResponse:
    """Repositorios que otros usuarios te compartieron y registraste, con su modo (lectura o escritura)."""
    from atlasgeo_ai.tools import gee_scripts_repo

    return JSONResponse({"repos": [{"repo": r, "write": w} for r, w in gee_scripts_repo.followed().items()]})


@router.post("/api/gee/shared-repos")
async def api_gee_shared_repos_add(payload: dict[str, Any]) -> JSONResponse:
    """Registra un repositorio compartido: `repo` (users/<u>/<repo> o enlace accept_repo) y `write` (su modo). Comprueba
    que se pueda leer y lo rastrea en el acto."""
    from atlasgeo_ai.tools import gee_scripts_repo, gee_tracker

    def _go() -> dict[str, Any]:
        ee, _, err = _ee_project()
        if ee is None:
            return {"error": err or "Earth Engine no esta listo"}
        out = gee_scripts_repo.follow_repo(ee, str(payload.get("repo") or ""), bool(payload.get("write")))
        if not out.get("error"):
            out["tracked"] = gee_tracker.track(ee, force=True)
        return out

    return _reply(await asyncio.to_thread(_go))


@router.post("/api/gee/shared-repos/remove")
async def api_gee_shared_repos_remove(payload: dict[str, Any]) -> JSONResponse:
    from atlasgeo_ai.tools import gee_scripts_repo

    return _reply(await asyncio.to_thread(gee_scripts_repo.unfollow_repo, str(payload.get("repo") or "")))


@router.get("/api/gee/scripts-repo/list")
async def api_gee_scripts_repo_list(path: str = "") -> JSONResponse:
    from atlasgeo_ai.tools import gee_scripts_repo

    def _go() -> dict[str, Any]:
        ee, _, err = _ee_project()
        if ee is None:
            return {"error": err or "Earth Engine no esta listo"}
        return gee_scripts_repo.browse(ee, path) if path else gee_scripts_repo.all_scripts(ee)

    return _reply(await asyncio.to_thread(_go))


@router.post("/api/gee/scripts-repo/push")
async def api_gee_scripts_repo_push(payload: dict[str, Any]) -> JSONResponse:
    from atlasgeo_ai.tools import gee_scripts_repo

    def _go() -> dict[str, Any]:
        ee, _, err = _ee_project()
        if ee is None:
            return {"error": err or "Earth Engine no esta listo"}
        return gee_scripts_repo.push_script(ee, str(payload.get("name") or ""), str(payload.get("code") or ""),
                                            overwrite=bool(payload.get("overwrite")))

    return _reply(await asyncio.to_thread(_go))


@router.post("/api/gee/asset")
async def api_gee_asset(payload: dict[str, Any]) -> JSONResponse:
    from atlasgeo_ai.tools import gee_recipes

    try:
        return JSONResponse({"status": "ok", **gee_recipes.set_asset(str(payload.get("asset") or ""),
                                                                      str(payload.get("workspace") or ""))})
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


# -------------------------------------- codigo GEE (lenguaje del LLM) --------------------------------------

@router.get("/api/gee/prefs")
async def api_gee_prefs() -> JSONResponse:
    from atlasgeo_ai.tools import gee_recipes

    return JSONResponse({"script_lang": gee_recipes.script_lang()})


@router.post("/api/gee/prefs")
async def api_gee_prefs_set(payload: dict[str, Any]) -> JSONResponse:
    """Lenguaje en el que el LLM escribe el codigo GEE: py | js | both."""
    from atlasgeo_ai.tools import gee_recipes

    try:
        return JSONResponse({"status": "ok", "script_lang": gee_recipes.set_script_lang(str(payload.get("script_lang") or ""))})
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)



@router.get("/api/gee/running")
async def api_gee_running() -> JSONResponse:
    """Codigo que gee_run_code esta ejecutando o ejecuto por ultima vez (temporal: lo reemplaza la siguiente)."""
    from atlasgeo_ai.tools import gee_running

    return JSONResponse({"running": gee_running.current()})
