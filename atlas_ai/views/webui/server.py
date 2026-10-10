# ==============================================================================
# SCRIPT_ID: views_webui_server
# DESCRIPTION: Servidor FastAPI de la WebUI de AtlasAI. Sirve los estaticos
#   (index.html + css + js) y expone endpoints JSON: estado, vistas modulares
#   (registry), acciones (jobs con SSE), catalogos, resolucion de proyectos,
#   busqueda de archivos, subida por drag&drop y apertura local. La logica de
#   trabajo vive en atlas_ai/tools/console.py. Sin LLM.
# INPUTS: {"port": "int", "host": "str"}
# OUTPUTS: {"HTTP": "index.html + /static/* + /api/*"}
# DEPENDENCIES: [fastapi, sse-starlette, tools.console, views.webui.registry]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

import asyncio
import json
import os
import shutil
import sys
import warnings
import webbrowser
from pathlib import Path
from typing import Any

# Aviso inocuo de la libreria `mcp` (FastMCP Settings.lifespan con referencia
# adelantada); no afecta al comportamiento. Debe filtrarse antes de importarla.
warnings.filterwarnings(
    "ignore",
    message=r".*Field 'lifespan' has an incomplete definition.*",
)

from fastapi import FastAPI, File, Form, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sse_starlette.sse import EventSourceResponse

from atlas_ai.paths import graphify_out_dir
from atlas_ai.tools import console, lidar_stage, projects
from atlas_ai.views.webui import registry
from atlas_ai.views.webui import views as _views  # noqa: F401  (registra las vistas)
from atlas_ai.views.webui.helpers import icons_svg

HOST = "127.0.0.1"
STATIC_DIR = Path(__file__).resolve().parent / "static"

app = FastAPI(title="AtlasAI Console", version="0.1.0")
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
from atlas_ai.views.webui.brain_api import router as _brain_router  # noqa: E402

app.include_router(_brain_router)


@app.middleware("http")
async def _revalidate_static(request, call_next):
    response = await call_next(request)
    if request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-cache"   # revalida con ETag: cambios visibles al recargar
    return response


from atlas_ai.views.webui import security as _security  # noqa: E402

_security.install(app)   # Host/Origin: anti DNS-rebinding y CSRF (debe ir ultimo = capa externa)

from atlas_ai.views.webui.routes import connections as _r_conn  # noqa: E402
from atlas_ai.views.webui.routes import documents as _r_docs  # noqa: E402
from atlas_ai.views.webui.routes import gee as _r_gee  # noqa: E402
from atlas_ai.views.webui.routes import lidar as _r_lidar  # noqa: E402
from atlas_ai.views.webui.routes import logs as _r_logs  # noqa: E402
from atlas_ai.views.webui.routes import pickers as _r_pickers  # noqa: E402
from atlas_ai.views.webui.routes import processes as _r_proc  # noqa: E402
from atlas_ai.views.webui.routes import reports as _r_reports  # noqa: E402
from atlas_ai.views.webui.routes.common import _abs, _within, runner  # noqa: E402,F401

for _r in (_r_logs, _r_pickers, _r_conn, _r_lidar, _r_reports, _r_docs, _r_proc, _r_gee):
    app.include_router(_r.router)
# Nombres que los tests y otros modulos siguen importando desde `server`.
from atlas_ai.views.webui.routes.connections import _parse_ini_conn, _parse_kv_conn, _parse_pgpass  # noqa: E402,F401
from atlas_ai.views.webui.routes.logs import _all_log_rows, _parse_log_line  # noqa: E402,F401
@app.get("/", response_class=FileResponse)
async def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html", headers={"Cache-Control": "no-cache"})


@app.get("/api/state")
async def api_state() -> JSONResponse:
    return JSONResponse(console.state())


@app.get("/api/views")
async def api_views() -> JSONResponse:
    return JSONResponse([
        {"key": v["key"], "label": v["label"], "icon": icons_svg(v["icon"]),
         "title": v["title"], "crumb": v["crumb"]}
        for v in registry.all_views()
    ])


@app.get("/api/graph")
async def api_graph() -> FileResponse:
    """Sirve el HTML del grafo de conocimiento (graphify-out/graph.html)."""
    p = graphify_out_dir() / "graph.html"
    if not p.exists():
        return JSONResponse({"error": "grafo no generado"}, status_code=404)
    return FileResponse(str(p), media_type="text/html")


@app.get("/api/telemetry")
async def api_telemetry() -> JSONResponse:
    """Telemetría ligera del sistema (CPU, memoria, nodos) para el topbar.
    Sin dependencias externas: usa stdlib (os/ctypes) si psutil no está."""
    return JSONResponse(_telemetry())


@app.get("/api/gateway/activity")
async def api_gateway_activity() -> JSONResponse:
    """Estado de los backends + actividad reciente del gateway (Fase 2.3),
    reconstruido de gateway.log — el gateway corre en otro proceso, ver
    obsidian/AtlasAI/Memoria/errores_frecuentes.md. Polling desde el frontend
    (vista Workflow) para simular tiempo real sin un canal push nuevo."""
    from atlas_ai.tools.gateway_activity import gateway_activity

    return JSONResponse(gateway_activity())


@app.get("/api/view/{key}")
async def api_view(key: str) -> JSONResponse:
    if key not in registry.VIEWS:
        return JSONResponse({"error": f"vista no registrada: {key}"}, status_code=404)
    return JSONResponse({"key": key, "html": registry.render(key, console.state())})


@app.post("/api/action")
async def api_action(payload: dict[str, Any]) -> JSONResponse:
    kind = payload.get("kind")
    params = dict(payload)
    params.pop("kind", None)
    if kind not in console.HANDLERS:
        return JSONResponse({"error": f"accion desconocida: {kind}"}, status_code=400)
    job_id = runner.start(kind, params)
    return JSONResponse({"job_id": job_id, "title": console.TITLES.get(kind, kind)})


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
# que ocurre en Atlas: los jobs del console (system.log), el gateway y las
# conexiones MCP (gateway.log) y los logs propios de cada MCP (qgis.log,
# postgis.log, spatialite.log, ...). Cada línea se etiqueta con su nivel y su
# origen (qué servidor la produjo).
# ---------------------------------------------------------------------------

@app.get("/api/workspace/{name}/catalog")
async def api_workspace_catalog(name: str) -> JSONResponse:
    return JSONResponse(console.workspace_catalog(name))


@app.get("/api/project/{name}/resume")
async def api_project_resume(name: str) -> JSONResponse:
    rep = projects.resume(name)
    if rep.get("estado") == "no_registrado":
        return JSONResponse({"name": name, "error": "proyecto no registrado"}, status_code=404)
    return JSONResponse({"name": name, "path": rep.get("path"), "markdown": rep.get("markdown")})


# ---------------------------------------------------------------------------
# Navegador de carpetas del lado servidor (el navegador no expone rutas reales)
# ---------------------------------------------------------------------------

@app.get("/api/search")
async def api_search(q: str = "", workspace: str = "") -> JSONResponse:
    from atlas_ai.tools import resources

    config = console.AtlasConfig()
    workspaces = resources.list_workspaces(config)
    ql = q.strip().lower()
    results: list[dict[str, Any]] = []
    for name, w in workspaces.items():
        if workspace and name != workspace:
            continue
        root = _abs(w["path"])
        if not root.is_dir():
            continue
        for p in root.rglob("*"):
            if p.is_dir() or p.name.startswith("."):
                continue
            rel = str(p.relative_to(root)).replace("\\", "/")
            if ql and ql not in rel.lower():
                continue
            try:
                size = p.stat().st_size
            except OSError:
                size = 0
            results.append({
                "path": rel, "abs_path": str(p), "size": size, "workspace": name,
            })
            if len(results) >= 500:
                break
        if len(results) >= 500:
            break
    results.sort(key=lambda f: f["path"].lower())
    return JSONResponse({"q": q, "count": len(results), "files": results})


@app.post("/api/open")
async def api_open(payload: dict[str, Any]) -> JSONResponse:
    path = _abs(payload.get("path", ""))
    if not path.exists():
        return JSONResponse({"error": "archivo no encontrado"}, status_code=404)
    if not _within(path):
        return JSONResponse({"error": "ruta fuera de workspaces/repo"}, status_code=403)
    mode = payload.get("mode", "open")
    try:
        if os.name == "nt":
            if mode == "explorer":
                os.startfile(str(path.parent))
            else:
                os.startfile(str(path))
        elif sys.platform == "darwin":
            _shell(["open"] + (["-R"] if mode == "explorer" else []) + [str(path)])
        else:
            _shell(["xdg-open", str(path)])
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
    project: str = Form(""),
    workspace: str = Form(""),
    target_path: str = Form(""),
    rels: str = Form(""),
    ingest: str = Form("1"),
    ingest_destino: str = Form("auto"),
) -> JSONResponse:
    """Sube archivos/carpetas a un proyecto de Atlas (sin duplicar).

    - `workspace` existente: se copian DENTRO de la carpeta ya registrada y se
      re-escanea el catálogo. No se crea nada nuevo.
    - `project` + `target_path`: crea el proyecto en la ruta que el USUARIO
      elige (plantilla), copia los archivos allí y registra workspace +
      .atlas/ + la ficha en el registro de workspaces. NUNCA copia a ~/.atlasai.
    - `rels` es un JSON array con la ruta relativa de cada archivo.
    """
    from atlas_ai.tools import resources

    config = console.AtlasConfig()
    workspaces = resources.list_workspaces(config)

    # Lee rutas relativas (para respetar subcarpetas).
    try:
        rel_list = json.loads(rels) if rels else []
    except json.JSONDecodeError:
        rel_list = []
    if not isinstance(rel_list, list):
        rel_list = []

    # Destino: workspace existente (copiar dentro de su carpeta).
    if workspace in workspaces:
        target = _abs(workspaces[workspace]["path"])
        target_name = workspace
        create_new = False
    # Destino: proyecto nuevo en la ruta que elige el usuario.
    elif project:
        if not target_path:
            return JSONResponse({"error": "para crear un proyecto indica la carpeta destino"}, status_code=400)
        target = _abs(target_path)
        try:
            target.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            return JSONResponse({"error": f"no se pudo crear la carpeta: {exc}"}, status_code=400)
        target_name = project
        create_new = True
    else:
        return JSONResponse({"error": "indica un workspace existente o un proyecto nuevo con su carpeta"},
                            status_code=400)

    saved = 0
    names: list[str] = []
    saved_paths: list[Path] = []
    for i, f in enumerate(files):
        rel = rel_list[i] if i < len(rel_list) and rel_list[i] else (f.filename or "")
        safe = Path(rel.replace("\\", "/"))
        dest = (target / safe).resolve()
        # Evita traversal fuera de la carpeta del proyecto.
        try:
            dest.relative_to(target)
        except ValueError:
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        with dest.open("wb") as out:
            shutil.copyfileobj(f.file, out)
        names.append(rel)
        saved_paths.append(dest)
        saved += 1

    # F2: los documentos (Word/PDF/Excel/...) se convierten solos a Markdown con
    # MarkItDown, en local y sin LLM (cero tokens).
    ingested: list[dict[str, Any]] = []
    if ingest != "0":
        from atlas_ai.tools.ingest import ingest_many, is_ingestible

        docs = [p for p in saved_paths if is_ingestible(p)]
        if docs:
            ingested = await asyncio.to_thread(ingest_many, docs, destino=ingest_destino)

    # Proyecto nuevo: registra el workspace + genera .atlas/ (catálogo + ATLAS.md).
    if create_new:
        try:
            resources.add_workspace(target_name, str(target))
        except Exception as exc:  # noqa: BLE001
            return JSONResponse({
                "ok": True, "saved": saved, "workspace": target_name,
                "error": f"{type(exc).__name__}: {exc}", "files": names, "ingested": ingested,
            })
        return JSONResponse({"ok": True, "saved": saved, "workspace": target_name,
                            "created": True, "files": names, "ingested": ingested})
    try:
        resources.rescan_workspace(workspace)
    except Exception:  # noqa: BLE001
        pass
    return JSONResponse({"ok": True, "saved": saved, "workspace": workspace,
                        "created": False, "files": names, "ingested": ingested})


@app.post("/api/ingest")
async def api_ingest(payload: dict[str, Any]) -> JSONResponse:
    """Convierte documentos ya en disco (rutas) a Markdown con MarkItDown.

    Body: {"paths": [...], "destino": "auto|docs|skill", "name": "opcional"}.
    Sin LLM: reutiliza atlas_ai.tools.ingest (mismo motor que la CLI).
    """
    from atlas_ai.tools.ingest import ingest_many

    paths = payload.get("paths") or []
    if not isinstance(paths, list) or not paths:
        return JSONResponse({"error": "indica 'paths' (lista de rutas)"}, status_code=400)
    kw: dict[str, Any] = {"destino": payload.get("destino", "auto")}
    if payload.get("name") and len(paths) == 1:
        kw["name"] = str(payload["name"])
    results = await asyncio.to_thread(ingest_many, [str(p) for p in paths], **kw)
    return JSONResponse({"results": results, "ok": all(r.get("ok") for r in results)})


# ---------------------------------------------------------------------------
# Reportes generados por la tool MCP `generate_report` (Fase 3) en
# ~/.atlasai/reports/ — la WebUI solo lista y sirve la descarga.
# ---------------------------------------------------------------------------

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
        except Exception:  # noqa: BLE001
            pass
    return {"used_gb": None, "total_gb": None}


def _telemetry() -> dict[str, Any]:
    """CPU %, memoria usada/total y conteo de nodos vivos del sistema."""
    try:
        import psutil  # noqa: PLC0415

        mem = psutil.virtual_memory()
        return {
            "cpu": round(psutil.cpu_percent(interval=0.2), 1),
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


def run_server(port: int = 8787, host: str = HOST, open_browser: bool = True) -> None:
    import uvicorn

    try:
        lidar_stage.purge_stale()        # vista previa LiDAR sin guardar: no se acumula entre sesiones
    except OSError:
        pass
    chosen = pick_port(host, port)
    code_dir = Path(__file__).resolve().parents[3]
    url = f"http://{host}:{chosen}/"
    if chosen != port:
        print(f"[aviso] el puerto {port} ya está en uso (¿otra AtlasAI UI o un servidor viejo?): uso {chosen}.")
    print(f"AtlasAI UI en {url}  (Ctrl+C para salir)")
    print(f"Código servido desde: {code_dir}")
    if "site-packages" in str(code_dir).lower():
        print("[aviso] es una copia INSTALADA (snapshot): no verás cambios del repo hasta reinstalar con "
              "`uv tool install --editable . --force` desde la carpeta del proyecto.")
    port = chosen
    if open_browser:
        try:
            webbrowser.open(url)
        except Exception:  # noqa: BLE001
            pass
    uvicorn.run(app, host=host, port=port, log_level="warning")