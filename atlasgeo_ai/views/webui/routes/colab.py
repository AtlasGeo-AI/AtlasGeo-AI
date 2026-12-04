# ==============================================================================
# SCRIPT_ID: views_webui_routes_colab
# DESCRIPTION: Endpoints de la pestaña Colab: sesion de Google y ajustes, maquina (conectar, detener, interrumpir,
#   reiniciar), ejecutar codigo en segundo plano, historial de ejecuciones (del usuario, del LLM y de workflows, que la
#   pestaña consulta para mostrarlas en vivo), sus figuras y HTML (mapas, tablas) servidos aislados, y archivos de la
#   maquina (listar, subir, bajar al workspace). La logica es la del motor de Colab, compartida con el MCP.
# INPUTS: {"code": "str", "accelerator": "str", "remote": "str", "workspace": "str"}
# OUTPUTS: {"json": "estado, registros de ejecucion o archivos"}
# DEPENDENCIES: [fastapi, builtin_mcps.colab.engine]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import asyncio
import logging
import mimetypes
import re
import shutil
import tempfile
import threading
from pathlib import Path
from typing import Any, Callable

from fastapi import APIRouter, File, Form, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse

from atlasgeo_ai.builtin_mcps.colab.engine import auth, notebook, runtimes, session, settings
from atlasgeo_ai.builtin_mcps.colab.engine.errors import ColabError
from atlasgeo_ai.views.webui.routes.common import workspace_roots

log = logging.getLogger(__name__)
SHUTDOWN_REASON = "WebUI cerrada"


def _shutdown() -> None:
    """Al cerrar la WebUI se apaga la maquina de Colab (deja de gastar cuota y no queda una conexion abierta que
    impida terminar el proceso). Si Google no responde, la apaga despues el limite de inactividad."""
    try:
        session.shared().stop(reason=SHUTDOWN_REASON)
    except Exception as exc:  # noqa: BLE001 - sin red o sin sesion: no debe impedir cerrar la WebUI
        log.warning("no se pudo apagar la maquina de Colab al cerrar la WebUI: %s", exc)
    finally:
        session.release_shared()


router = APIRouter(on_shutdown=[_shutdown])

MAX_EXECUTIONS_PAGE = 200
SPOOL_PREFIX = "atlasgeo-colab-"
# HTML de una salida (folium, tablas, graficos interactivos): scripts y recursos de CDNs, pero sin origen propio
# (sandbox sin allow-same-origin): no ve la API ni el token de la WebUI.
CSP_OUTPUT = ("sandbox allow-scripts allow-popups; default-src 'none'; script-src 'unsafe-inline' 'unsafe-eval' https:; "
              "style-src 'unsafe-inline' https:; img-src data: blob: https:; font-src data: https:; connect-src https:")
# El HTML aislado (origen opaco) no envia Referer y OpenStreetMap responde "Access blocked" sin el. Al mostrarlo en la
# pestaña, sus teselas se piden al callejero de Esri (sin clave ni Referer); el archivo y el .ipynb guardan el original.
OSM_TILES = re.compile(r"https://(?:\{s\}\.|[abc]\.)?tile\.openstreetmap\.org/\{z\}/\{x\}/\{y\}\.png")
STREET_TILES = "https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}"
SERVED_SUFFIXES = {".png", ".jpg", ".svg", ".html"}


async def _call(fn: Callable[..., Any], *args: Any, **kwargs: Any) -> JSONResponse:
    try:
        return JSONResponse(await asyncio.to_thread(fn, *args, **kwargs))
    except ColabError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


# ------------------------------------------------------------------ cuenta y ajustes

def _status() -> dict[str, Any]:
    colab = session.shared()
    colab.enforce_idle()                     # la pestaña abierta tambien aplica el apagado por inactividad
    return {**auth.status(), "settings": settings.read_settings(), "session": colab.status(),
            "workspaces": sorted(workspace_roots())}


@router.get("/api/colab/status")
async def api_colab_status() -> JSONResponse:
    return await _call(_status)


def _machines() -> dict[str, Any]:
    rts = runtimes.Runtimes(auth.authorized_session(), auth.quota_project())
    return {"eligible": rts.eligible(), "tier": rts.subscription().get("subscriptionTier", "")}


@router.get("/api/colab/machines")
async def api_colab_machines() -> JSONResponse:
    """Maquinas que la cuenta puede usar (CPU, T4...) y su nivel de suscripcion."""
    return await _call(_machines)


@router.post("/api/colab/login")
async def api_colab_login(payload: dict[str, Any]) -> JSONResponse:
    """Abre la pagina de Google en el navegador (proceso aparte); la pestaña consulta el estado hasta que termine."""
    return await _call(auth.login, force=bool(payload.get("force")))


@router.post("/api/colab/logout")
async def api_colab_logout() -> JSONResponse:
    return await _call(auth.logout)


@router.get("/api/colab/services")
async def api_colab_services() -> JSONResponse:
    return await _call(lambda: {"services": auth.services_state()})


@router.post("/api/colab/enable-api")
async def api_colab_enable_api() -> JSONResponse:
    return await _call(auth.enable_apis)


@router.post("/api/colab/config")
async def api_colab_config(payload: dict[str, Any]) -> JSONResponse:
    changes = {k: payload[k] for k in settings.EDITABLE if k in payload}
    return await _call(settings.update_settings, **changes)


# ------------------------------------------------------------------ maquina y kernel

@router.post("/api/colab/connect")
async def api_colab_connect(payload: dict[str, Any]) -> JSONResponse:
    return await _call(session.shared().connect, str(payload.get("accelerator") or runtimes.CPU), source="user")


@router.post("/api/colab/stop")
async def api_colab_stop() -> JSONResponse:
    return await _call(session.shared().stop)


@router.post("/api/colab/interrupt")
async def api_colab_interrupt() -> JSONResponse:
    return await _call(session.shared().interrupt)


@router.post("/api/colab/restart")
async def api_colab_restart() -> JSONResponse:
    return await _call(session.shared().restart)


# ------------------------------------------------------------------ ejecuciones

def _run_in_background(code: str, exec_id: str) -> None:
    try:
        session.shared().run(code, source="user", execution_id=exec_id)
    except ColabError as exc:                # fallo antes de llegar al kernel: la pestaña lo ve en el historial
        session.record_failure(exec_id, code, str(exc))


@router.post("/api/colab/run")
async def api_colab_run(payload: dict[str, Any]) -> JSONResponse:
    """Lanza la ejecucion y responde enseguida con su id: la pestaña la sigue en /api/colab/executions."""
    try:
        code = session.validate_code(str(payload.get("code") or ""))
    except ColabError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    exec_id = session.new_execution_id()
    threading.Thread(target=_run_in_background, args=(code, exec_id), name="colab-run", daemon=True).start()
    return JSONResponse({"id": exec_id})


@router.get("/api/colab/executions")
async def api_colab_executions(limit: int = 30, since: float = 0.0) -> JSONResponse:
    limit = max(1, min(limit, MAX_EXECUTIONS_PAGE))
    return JSONResponse({"executions": await asyncio.to_thread(session.list_executions, limit, since)})


@router.get("/api/colab/executions/{exec_id}")
async def api_colab_execution(exec_id: str) -> JSONResponse:
    record = session.read_execution(exec_id)
    return JSONResponse(record) if record else JSONResponse({"error": "Ejecucion no encontrada."}, status_code=404)


@router.get("/api/colab/executions/{exec_id}/files/{name}", response_model=None)
async def api_colab_execution_file(exec_id: str, name: str) -> FileResponse | JSONResponse:
    """Figura o HTML de una salida. El HTML va aislado (CSP con sandbox): es codigo que vino de la maquina."""
    folder = session.execution_folder(exec_id)
    path = folder / name if folder and Path(name).name == name else None
    if path is None or path.suffix.lower() not in SERVED_SUFFIXES or not path.is_file():
        return JSONResponse({"error": "Archivo no encontrado."}, status_code=404)
    if path.suffix.lower() == ".html":
        html = await asyncio.to_thread(path.read_text, encoding="utf-8", errors="replace")
        return HTMLResponse(OSM_TILES.sub(STREET_TILES, html), headers={"Content-Security-Policy": CSP_OUTPUT})
    media = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    headers = {"Content-Security-Policy": CSP_OUTPUT} if path.suffix.lower() == ".svg" else {}
    return FileResponse(path, media_type=media, headers=headers)


# ------------------------------------------------------------------ archivos de la maquina

@router.get("/api/colab/files")
async def api_colab_files(path: str = "") -> JSONResponse:
    return await _call(lambda: {"path": path, "items": session.shared().contents().list(path)})


async def _spool(file: UploadFile, default_name: str) -> Path:
    """Copia lo que sube el navegador a una carpeta temporal propia (la borra `_using_spooled`)."""
    tmp = Path(tempfile.mkdtemp(prefix=SPOOL_PREFIX)) / Path(file.filename or default_name).name
    with tmp.open("wb") as fh:
        await asyncio.to_thread(shutil.copyfileobj, file.file, fh)
    return tmp


def _using_spooled(tmp: Path, fn: Callable[[Path], dict[str, Any]]) -> dict[str, Any]:
    try:
        return fn(tmp)
    finally:
        shutil.rmtree(tmp.parent, ignore_errors=True)


@router.post("/api/colab/upload")
async def api_colab_upload(file: UploadFile = File(...), remote: str = Form("")) -> JSONResponse:
    """Sube un archivo del navegador a la carpeta de trabajo de la maquina (pasa por una carpeta temporal local)."""
    tmp = await _spool(file, "archivo")
    return await _call(_using_spooled, tmp, lambda p: session.shared().contents().upload(p, remote or p.name))


def _download(remote: str, workspace: str) -> dict[str, Any]:
    root = settings.workspace_root(workspace_roots(), workspace)
    return session.shared().contents().download(remote, settings.download_dest(root, remote))


@router.post("/api/colab/download")
async def api_colab_download(payload: dict[str, Any]) -> JSONResponse:
    """Baja un archivo de la maquina a <workspace>/outputs/colab/ (sin sobrescribir)."""
    return await _call(_download, str(payload.get("remote") or ""), str(payload.get("workspace") or ""))


# ------------------------------------------------------------------ cuadernos .ipynb

def _ids(payload: dict[str, Any]) -> list[str]:
    return [str(i) for i in payload.get("ids") or [] if str(i).strip()]


def _save_notebook(payload: dict[str, Any]) -> dict[str, Any]:
    root = settings.workspace_root(workspace_roots(), str(payload.get("workspace") or ""))
    return notebook.save(_ids(payload), settings.notebook_dest(root, str(payload.get("name") or "")))


@router.post("/api/colab/notebook/save")
async def api_colab_notebook_save(payload: dict[str, Any]) -> JSONResponse:
    """Guarda las ejecuciones elegidas como cuaderno en <workspace>/notebooks/ (sin sobrescribir)."""
    return await _call(_save_notebook, payload)


@router.post("/api/colab/notebook/drive")
async def api_colab_notebook_drive(payload: dict[str, Any]) -> JSONResponse:
    """Sube el cuaderno a tu Drive y devuelve el enlace para abrirlo en Colab."""
    return await _call(notebook.open_in_colab, _ids(payload), str(payload.get("name") or ""))


@router.post("/api/colab/notebook/open")
async def api_colab_notebook_open(file: UploadFile = File(...)) -> JSONResponse:
    """Celdas de codigo de un .ipynb del equipo, para llevarlas al editor."""
    tmp = await _spool(file, "cuaderno" + notebook.SUFFIX)
    return await _call(_using_spooled, tmp, lambda p: {"cells": notebook.code_cells(p)})
