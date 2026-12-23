"""Servidor FastAPI de la WebUI de AtlasGeo AI. Sirve los estaticos (index.html + css + js) y expone endpoints
JSON: estado, vistas modulares (registry), acciones (jobs con SSE), catalogos, resolucion de proyectos,
busqueda de archivos, subida por drag&drop y apertura local. La logica de trabajo vive en
atlasgeo_ai/views/webui/jobs/. Sin LLM."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import sys
import threading
import time
import warnings
from pathlib import Path
from typing import Any

# Aviso inocuo de la libreria `mcp` (FastMCP Settings.lifespan con referencia
# adelantada); no afecta al comportamiento. Debe filtrarse antes de importarla.
warnings.filterwarnings(
    "ignore",
    message=r".*Field 'lifespan' has an incomplete definition.*",
)

from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from sse_starlette.sse import EventSourceResponse

from atlasgeo_ai import __version__
from atlasgeo_ai.core import tempfiles
from atlasgeo_ai.core.config_store import AtlasConfig
from atlasgeo_ai.core.logs import redact_text, write_system_line
from atlasgeo_ai.paths import free_path
from atlasgeo_ai.tools import projects
from atlasgeo_ai.views.webui import WEBUI_DEFAULT_PORT, jobs, registry
from atlasgeo_ai.views.webui import security as _security
from atlasgeo_ai.views.webui import views as _views  # noqa: F401  (registra las vistas)
from atlasgeo_ai.views.webui.brain_api import router as _brain_router
from atlasgeo_ai.views.webui import templates
from atlasgeo_ai.views.webui.helpers import icons_svg
from atlasgeo_ai.views.webui.routes import atlas_tools as _r_atlas_tools
from atlasgeo_ai.views.webui.routes import colab as _r_colab
from atlasgeo_ai.views.webui.routes import connections as _r_conn
from atlasgeo_ai.views.webui.routes import documents as _r_docs
from atlasgeo_ai.views.webui.routes import gee as _r_gee
from atlasgeo_ai.views.webui.routes import lidar as _r_lidar
from atlasgeo_ai.views.webui.routes import logs as _r_logs
from atlasgeo_ai.views.webui.routes import map_layers as _r_map
from atlasgeo_ai.views.webui.routes import pickers as _r_pickers
from atlasgeo_ai.views.webui.routes import processes as _r_proc
from atlasgeo_ai.views.webui.routes import supabase as _r_supabase
from atlasgeo_ai.views.webui.routes import tools as _r_tools
from atlasgeo_ai.views.webui.routes import workflow_editor as _r_wfe
from atlasgeo_ai.views.webui.routes.common import (
    UploadTooLarge,
    _abs,
    copy_upload,
    max_upload_bytes,
    runner,
    take_secret,
    within_workspace,
)

log = logging.getLogger(__name__)

HOST = "127.0.0.1"
# Bucle de la WebUI: no imprime el corte inocuo de Windows cuando el navegador cancela una peticion.
WEB_EVENT_LOOP = "atlasgeo_ai.core.event_loop:new_event_loop"
STATIC_DIR = Path(__file__).resolve().parent / "static"

app = FastAPI(title="AtlasGeo AI Console", version=__version__)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
for _router in (_brain_router, *(r.router for r in (_r_logs, _r_pickers, _r_conn, _r_lidar, _r_docs, _r_proc, _r_gee,
                                                   _r_supabase, _r_tools, _r_atlas_tools, _r_wfe, _r_map, _r_colab))):
    app.include_router(_router)


_QUIET_UI_POSTS = {
    # Consultas y validaciones frecuentes del editor / previsualizaciones que no cambian datos.
    "/api/parse-conn", "/api/wfe/editor-state", "/api/wfe/validate", "/api/wfe/describe",
    "/api/wfe/export_keys", "/api/lidar/preview", "/api/lidar/dem-preview", "/api/lidar/live-preview",
    "/api/colab/layers/preview", "/api/atlas-tools/test-layer",
}


def _console_event(stream: str, text: str) -> None:
    write_system_line(f"[{time.strftime('%H:%M:%S')}] [{stream}] {redact_text(text)}")


def _response_problem(response: Response) -> str:
    """Extrae solo el mensaje público de una respuesta JSON (nunca registra su payload completo)."""
    try:
        body = json.loads(getattr(response, "body", b"") or b"{}")
    except (TypeError, ValueError, UnicodeDecodeError):
        return ""
    if not isinstance(body, dict):
        return ""
    warning = False
    value = body.get("error") or body.get("detail") or body.get("message")
    if not value:
        value = body.get("warning")
        warning = bool(value)
    if isinstance(value, (dict, list)):
        value = json.dumps(value, ensure_ascii=False)
    text = str(value or "").replace("\r", " ").replace("\n", " ")[:500]
    return f"Aviso: {text}" if warning and text else text


@app.middleware("http")
async def _audit_ui_actions(request: Request, call_next):
    """Registra acciones y errores de la WebUI sin guardar argumentos ni secretos."""
    method = request.method.upper()
    path = request.url.path
    mutating = method in {"POST", "PUT", "PATCH", "DELETE"}
    track = mutating and path not in _QUIET_UI_POSTS
    started = time.perf_counter()
    if track:
        _console_event("sys", f"Iniciando {method} {path}")
    try:
        response = await call_next(request)
    except Exception as exc:  # noqa: BLE001 - se registra con formato y luego lo maneja FastAPI
        if track:
            _console_event("err", f"Falló {method} {path}: {type(exc).__name__}: {exc}")
        log.exception("fallo no controlado en %s %s", method, path)
        raise

    problem = _response_problem(response)
    elapsed_ms = round((time.perf_counter() - started) * 1000)
    report_failure = response.status_code >= 500 or (response.status_code >= 400 and mutating)
    if track or report_failure:
        label = f"{method} {path}"
        if report_failure or (problem and not problem.startswith("Aviso: ")):
            _console_event("err", f"Falló {label} (HTTP {response.status_code}): {problem or 'revisa los datos e inténtalo de nuevo'}")
        elif problem.startswith("Aviso: "):
            _console_event("warn", f"{label}: {problem}")
        else:
            state = "Aceptado" if response.status_code == 202 else "Completado"
            _console_event("ok", f"{state}: {label} ({elapsed_ms} ms)")
    return response


@app.middleware("http")
async def _revalidate_static(request, call_next):
    response = await call_next(request)
    if request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-cache"   # revalida con ETag: cambios visibles al recargar
    return response


_security.install(app)   # Host/Origin: anti DNS-rebinding y CSRF (debe ir ultimo = capa externa)


# _NO_SESSION_HTML se movió a templates/no_session.html


@app.get("/", response_class=HTMLResponse)
async def index(request: Request) -> Response:
    """index.html con el token de sesion inyectado (meta atlasgeo-token): app.js lo envia en cada peticion no segura.

    Solo a quien tiene sesion: el enlace de `atlasgeo ui` (`/?t=<token>`) deja una cookie y redirige a `/`; sin
    sesion se muestra como abrirla (otro usuario del equipo no ve el token)."""
    if _security.valid_token(request.query_params.get(_security.LOGIN_PARAM)):
        response = RedirectResponse("/", status_code=303)       # el token no queda en la barra ni en el historial
        response.set_cookie(_security.SESSION_COOKIE, _security.TOKEN, max_age=_security.SESSION_MAX_AGE_S,
                            httponly=True, samesite="strict")
        return response
    if not (_security.valid_token(request.cookies.get(_security.SESSION_COOKIE))
            or _security.valid_token(request.headers.get(_security.TOKEN_HEADER))):
        return HTMLResponse(templates.render_template("no_session.html"), status_code=401, headers={"Cache-Control": "no-store"})
    html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
    html = html.replace(_security.TOKEN_PLACEHOLDER, _security.TOKEN).replace("__ATLASGEO_VERSION__", __version__)
    return HTMLResponse(html, headers={"Cache-Control": "no-store"})


@app.get("/api/state")
async def api_state() -> JSONResponse:
    return JSONResponse(jobs.state())


@app.get("/api/views")
async def api_views() -> JSONResponse:
    return JSONResponse([
        {"key": v["key"], "label": v["label"], "icon": icons_svg(v["icon"]),
         "title": v["title"], "crumb": v["crumb"]}
        for v in registry.all_views()
    ])


@app.get("/api/telemetry")
async def api_telemetry() -> JSONResponse:
    """Telemetría ligera del sistema (CPU, memoria, nodos) para el topbar.
    Sin dependencias externas: usa stdlib (os/ctypes) si psutil no está."""
    return JSONResponse(_telemetry())


_ICON_EXT = (".svg", ".png", ".webp", ".jpg", ".jpeg")


@app.get("/api/flow/icons")
async def api_flow_icons() -> JSONResponse:
    """Iconos de los MCP que el usuario puso en static/img/mcp/ (nombre del archivo = nombre del backend)."""
    out: dict[str, str] = {}
    folder = STATIC_DIR / "img" / "mcp"
    if folder.is_dir():
        for f in sorted(folder.iterdir()):
            if f.is_file() and f.suffix.lower() in _ICON_EXT and re.fullmatch(r"[A-Za-z0-9_.-]+", f.name):
                out[f.stem.lower()] = f"/static/img/mcp/{f.name}"
    return JSONResponse(out)


@app.get("/api/gateway/activity")
async def api_gateway_activity() -> JSONResponse:
    """Estado de los backends + actividad reciente del gateway, leido de su registro de eventos (el gateway
    corre en otro proceso). La vista Workflow lo consulta por polling."""
    from atlasgeo_ai.tools.gateway_activity import gateway_activity

    return JSONResponse(gateway_activity())


@app.get("/api/view/{key}")
async def api_view(key: str) -> JSONResponse:
    if key not in registry.VIEWS:
        return JSONResponse({"error": f"vista no registrada: {key}"}, status_code=404)
    return JSONResponse({"key": key, "html": registry.render(key, jobs.state())})


@app.post("/api/action")
async def api_action(payload: dict[str, Any]) -> JSONResponse:
    kind = payload.get("kind")
    params = dict(payload)
    params.pop("kind", None)
    ref = params.pop("conn_ref", None)       # contraseña leída de un .pgpass/.ini: vive solo del lado servidor
    if ref and not params.get("password"):
        secret = take_secret(str(ref))
        if secret:
            params["password"] = secret
    if not isinstance(kind, str) or kind not in jobs.HANDLERS:
        return JSONResponse({"error": f"accion desconocida: {kind}"}, status_code=400)
    job_id = runner.start(kind, params)
    return JSONResponse({"job_id": job_id, "title": jobs.TITLES.get(kind, kind)})


@app.get("/api/jobs")
async def api_jobs() -> JSONResponse:
    return JSONResponse(runner.list())


@app.get("/api/jobs/{job_id}")
async def api_job_meta(job_id: str) -> JSONResponse:
    job = runner.get(job_id)
    if job is None:
        return JSONResponse({"error": "job no encontrado"}, status_code=404)
    return JSONResponse(job.snapshot())


@app.post("/api/jobs/{job_id}/cancel")
async def api_job_cancel(job_id: str) -> JSONResponse:
    if not runner.cancel(job_id):
        return JSONResponse({"error": "el job no existe o ya terminó"}, status_code=404)
    return JSONResponse({"ok": True})


@app.get("/api/jobs/{job_id}/stream")
async def api_job_stream(job_id: str):
    return EventSourceResponse(runner.stream(job_id))


# ---------------------------------------------------------------------------
# Log centralizado en vivo para el panel Consola. La consola muestra TODO lo
# que ocurre en AtlasGeo: los jobs de la WebUI (system.log), el gateway y las
# conexiones MCP (gateway.log) y los logs propios de cada MCP (qgis.log,
# postgis.log, spatialite.log, ...). Cada línea se etiqueta con su nivel y su
# origen (qué servidor la produjo).
# ---------------------------------------------------------------------------

@app.get("/api/workspace/{name}/catalog")
async def api_workspace_catalog(name: str) -> JSONResponse:
    return JSONResponse(jobs.workspace_catalog(name))


@app.get("/api/biblioteca/{name}/catalog")
async def api_biblioteca_catalog(name: str) -> JSONResponse:
    return JSONResponse(jobs.biblioteca_catalog(name))


@app.get("/api/project/{name}/resume")
async def api_project_resume(name: str) -> JSONResponse:
    rep = projects.resume(name)
    if rep.get("estado") == "no_registrado":
        return JSONResponse({"name": name, "error": "proyecto no registrado"}, status_code=404)
    return JSONResponse({"name": name, "path": rep.get("path"), "markdown": rep.get("markdown")})


# ---------------------------------------------------------------------------
# Navegador de carpetas del lado servidor (el navegador no expone rutas reales)
# ---------------------------------------------------------------------------

_SEARCH_LIMIT = 500


def _search_files(roots: list[tuple[str, Path]], ql: str) -> list[dict[str, Any]]:
    """Recorre los workspaces (sin descender a carpetas ocultas: .git, .atlasgeo...) en orden determinista
    y corta a _SEARCH_LIMIT. Sincrona: se invoca con asyncio.to_thread."""
    results: list[dict[str, Any]] = []
    for name, root in roots:
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
            for fname in sorted(filenames):
                if fname.startswith("."):
                    continue
                p = Path(dirpath) / fname
                rel = str(p.relative_to(root)).replace("\\", "/")
                if ql and ql not in rel.lower():
                    continue
                try:
                    size = p.stat().st_size
                except OSError:
                    size = 0
                # abs_path lo usan las acciones Abrir/Renombrar/Eliminar de la vista Archivos.
                results.append({"path": rel, "abs_path": str(p), "size": size, "workspace": name})
                if len(results) >= _SEARCH_LIMIT:
                    return results
    return results


@app.get("/api/search")
async def api_search(q: str = "", workspace: str = "") -> JSONResponse:
    from atlasgeo_ai.tools import resources

    workspaces = resources.list_workspaces(AtlasConfig())
    roots: list[tuple[str, Path]] = []
    for name in sorted(workspaces):
        if workspace and name != workspace:
            continue
        root = _abs(workspaces[name]["path"])
        if root.is_dir():
            roots.append((name, root))
    results = await asyncio.to_thread(_search_files, roots, q.strip().lower())
    results.sort(key=lambda f: f["path"].lower())
    return JSONResponse({"q": q, "count": len(results), "files": results})


# Solo formatos de datos/documentos/imagen: abrir con el programa por defecto NUNCA debe ejecutar codigo
# (.exe/.bat/.ps1/.lnk/.py/.js/.hta...). Cualquier otra extension solo se puede mostrar en el Explorador.
OPEN_ALLOWED_EXT = frozenset({
    ".las", ".laz", ".tif", ".tiff", ".gpkg", ".shp", ".shx", ".dbf", ".prj", ".cpg", ".geojson", ".json",
    ".kml", ".kmz", ".gml", ".gpx", ".sqlite", ".sqlite3", ".db", ".csv", ".tsv", ".txt", ".md", ".log",
    ".pdf", ".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".html", ".htm", ".xml", ".xlsx", ".xls",
    ".docx", ".doc", ".pptx", ".ppt", ".odt", ".ods", ".zip", ".img", ".jp2", ".nc", ".hdf", ".h5", ".asc",
    ".dxf", ".dwg", ".ply", ".e57", ".obj",
})


@app.post("/api/open")
async def api_open(payload: dict[str, Any]) -> JSONResponse:
    path = _abs(payload.get("path", ""))
    if not path.exists():
        return JSONResponse({"error": "archivo no encontrado"}, status_code=404)
    if not within_workspace(path):
        return JSONResponse({"error": "ruta fuera de los workspaces registrados"}, status_code=403)
    path = path.resolve()
    mode = payload.get("mode", "open")
    if mode != "explorer" and path.is_file() and path.suffix.lower() not in OPEN_ALLOWED_EXT:
        return JSONResponse(
            {"error": f"no se abre {path.suffix or 'este tipo de archivo'} desde la WebUI "
                      "(solo datos/documentos); usa 'En Explorador'"}, status_code=403)
    try:
        if os.name == "nt":
            if mode == "explorer":
                os.startfile(str(path if path.is_dir() else path.parent))
            else:
                os.startfile(str(path))
        elif sys.platform == "darwin":
            _shell(["open"] + (["-R"] if mode == "explorer" else []) + [str(path)])
        else:
            _shell(["xdg-open", str(path.parent if mode == "explorer" else path)])
        return JSONResponse({"ok": True, "message": f"abierto: {path}"})
    except Exception as exc:  # noqa: BLE001
        return JSONResponse({"error": f"{type(exc).__name__}: {exc}"}, status_code=500)


def _shell(cmd: list[str]) -> None:
    import subprocess

    subprocess.Popen(cmd, shell=False)


# ---------------------------------------------------------------------------
# LiDAR: previsualización de clasificación para la vista LiDAR. Los Jobs de
# consola solo emiten LÍNEAS DE TEXTO (job.emit), no sirven para mandar datos
# estructurados a un <canvas>; por eso esto es un endpoint REST simple (mismo
# patrón que /api/parse-conn), no un Job. Solo lectura, nunca escribe nada.
# ---------------------------------------------------------------------------

@app.post("/api/upload")
async def api_upload(
    files: list[UploadFile] = File(...),
    workspace: str = Form(""),
    rels: str = Form(""),
    ingest: str = Form("1"),
    ingest_destino: str = Form("auto"),
) -> JSONResponse:
    """Sube archivos/carpetas DENTRO de un workspace ya registrado (sin duplicar) y re-escanea su catalogo.

    El alta de un workspace nuevo pasa por el job `add-workspace` (exige zona UTM). Nunca sobrescribe:
    si el nombre existe, se guarda como `nombre (1).ext`. Tope total: ATLASGEO_WEBUI_MAX_UPLOAD_MB (2048).
    `rels` es un JSON array con la ruta relativa de cada archivo.
    """
    from atlasgeo_ai.tools import resources

    workspaces = resources.list_workspaces(AtlasConfig())
    if workspace not in workspaces:
        return JSONResponse({"error": "indica un workspace registrado donde subir los archivos"}, status_code=400)
    target = _abs(workspaces[workspace]["path"]).resolve()

    try:
        rel_list = json.loads(rels) if rels else []
    except json.JSONDecodeError:
        rel_list = []
    if not isinstance(rel_list, list):
        rel_list = []

    budget = max_upload_bytes()
    saved = 0
    names: list[str] = []
    saved_paths: list[Path] = []
    for i, f in enumerate(files):
        rel = rel_list[i] if i < len(rel_list) and rel_list[i] else (f.filename or "")
        safe = Path(str(rel).replace("\\", "/"))
        dest = (target / safe).resolve()
        try:                                   # evita traversal fuera de la carpeta del workspace
            dest.relative_to(target)
        except ValueError:
            continue
        if dest == target:
            continue
        try:
            dest = free_path(dest)
            budget -= await asyncio.to_thread(copy_upload, f.file, dest, budget, exclusive=True)
        except UploadTooLarge:
            return JSONResponse({"error": f"la subida supera el tope de {max_upload_bytes() // 2**20} MB "
                                          "(ATLASGEO_WEBUI_MAX_UPLOAD_MB)", "saved": saved}, status_code=413)
        except OSError as exc:
            return JSONResponse({"error": f"no se pudo guardar {rel}: {exc}", "saved": saved}, status_code=500)
        names.append(str(dest.relative_to(target)).replace("\\", "/"))
        saved_paths.append(dest)
        saved += 1

    if saved == 0:
        return JSONResponse({"error": "no se guardo ningun archivo (rutas no validas)", "saved": 0},
                            status_code=400)

    # Los documentos (Word/PDF/Excel/...) se convierten solos a Markdown con MarkItDown (local, sin LLM).
    ingested: list[dict[str, Any]] = []
    if ingest != "0":
        from atlasgeo_ai.tools.ingest import ingest_many, is_ingestible

        docs = [p for p in saved_paths if is_ingestible(p)]
        if docs:
            ingested = await asyncio.to_thread(ingest_many, docs, destino=ingest_destino)

    try:
        await asyncio.to_thread(resources.rescan_workspace, workspace)
    except Exception:
        log.debug("api_upload: fallo no critico ignorado", exc_info=True)
    return JSONResponse({"ok": True, "saved": saved, "workspace": workspace,
                         "created": False, "files": names, "ingested": ingested})


_TEL_LAST: dict[str, float] = {"t": 0.0, "c": 0.0, "lat": 0.0}


def _cpu_percent() -> float:
    """% de CPU del proceso (user+system) desde la última llamada. Sin psutil."""
    import time

    now = time.monotonic()
    u, s = os.times()[:2]
    cur = u + s
    dt = now - _TEL_LAST["t"]
    dc = cur - _TEL_LAST["c"]
    _TEL_LAST["t"], _TEL_LAST["c"] = now, cur
    if dt <= 0 or dc < 0:
        return 0.0
    return round(min(100.0, dc / dt * 100.0), 1)


def _mem_info() -> dict[str, Any]:
    """Memoria del sistema {used_gb, total_gb} con stdlib (ctypes en Windows)."""
    if os.name == "nt":
        import ctypes

        try:
            class _MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            stat = _MEMORYSTATUSEX()
            stat.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
                total = stat.ullTotalPhys / 1024 ** 3
                used = (stat.ullTotalPhys - stat.ullAvailPhys) / 1024 ** 3
                return {"used_gb": round(used, 1), "total_gb": round(total, 1)}
        except Exception:
            log.debug("_mem_info: fallo no critico ignorado", exc_info=True)
    return {"used_gb": None, "total_gb": None}


def _telemetry() -> dict[str, Any]:
    """CPU %, memoria usada/total y conteo de nodos vivos del sistema."""
    try:
        import psutil

        mem = psutil.virtual_memory()
        return {
            "cpu": round(psutil.cpu_percent(interval=None), 1),
            "mem_used": round(mem.used / 1024 ** 3, 1),
            "mem_total": round(mem.total / 1024 ** 3, 1),
        }
    except ImportError:
        mem = _mem_info()
        return {"cpu": _cpu_percent(), "mem_used": mem["used_gb"], "mem_total": mem["total_gb"]}


def _port_in_use(host: str, port: int) -> bool:
    import socket

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.4)
        return s.connect_ex((host, port)) == 0


def pick_port(host: str, preferred: int, tries: int = 20) -> int:
    """Puerto pedido si está libre; si no, el siguiente libre (un servidor viejo puede seguir ocupándolo)."""
    for candidate in range(preferred, preferred + tries):
        if not _port_in_use(host, candidate):
            return candidate
    raise OSError(f"no hay puertos libres entre {preferred} y {preferred + tries - 1}")


def run_server(port: int = WEBUI_DEFAULT_PORT, host: str = HOST) -> None:
    """Arranca la WebUI y muestra en la consola el enlace de sesion; el usuario lo abre en su navegador."""
    import uvicorn

    from atlasgeo_ai.core.logs import ServerLogRouter, setup_process_logging

    # La WebUI tiene su propia consola de logs en el navegador. Los avisos y errores
    # se guardan allí, sin duplicarse como traceback crudo en el CMD que la lanzó.
    setup_process_logging("webui", stderr_level=None)
    for library_logger in ("jupyter_kernel_client", "websocket"):
        target = logging.getLogger(library_logger)
        if not any(isinstance(handler, ServerLogRouter) for handler in target.handlers):
            target.addHandler(ServerLogRouter("colab", stderr_level=None))

    threading.Thread(target=tempfiles.sweep_quietly, name="atlasgeo-limpieza", daemon=True).start()
    chosen = pick_port(host, port)
    code_dir = Path(__file__).resolve().parents[3]
    url = f"http://{host}:{chosen}/"
    login_url = f"{url}?{_security.LOGIN_PARAM}={_security.TOKEN}"   # abrirlo deja la sesion en el navegador
    if chosen != port:
        print(f"[aviso] el puerto {port} ya está en uso (¿otra AtlasGeo AI UI o un servidor viejo?): uso {chosen}.")
    print(f"AtlasGeo AI UI en {login_url}  (abrelo en tu navegador; Ctrl+C para salir)")
    print(f"Código servido desde: {code_dir}")
    if "site-packages" in str(code_dir).lower():
        print("[aviso] es una copia INSTALADA (snapshot): no verás cambios del repo hasta reinstalar con "
              "`uv tool install --editable . --force` desde la carpeta del proyecto.")
    uvicorn.run(app, host=host, port=chosen, log_level="warning", loop=WEB_EVENT_LOOP, log_config=None)
