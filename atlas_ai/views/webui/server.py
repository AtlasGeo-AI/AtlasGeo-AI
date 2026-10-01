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
import re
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

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sse_starlette.sse import EventSourceResponse

from atlas_ai.paths import graphify_out_dir, logs_dir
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
runner = console.JobRunner()


def _abs(path: str) -> Path:
    p = Path(path)
    return p if p.is_absolute() else (Path.cwd() / p)


def _within(path: Path) -> bool:
    """El path debe vivir dentro de un workspace registrado o del repo."""
    base = _abs(os.getcwd())
    try:
        path.resolve().relative_to(base)
        return True
    except ValueError:
        pass
    config = console.AtlasConfig()
    for w in config.list_workspaces().values():
        wp = _abs(w["path"])
        try:
            path.resolve().relative_to(wp)
            return True
        except ValueError:
            continue
    return False


@app.get("/", response_class=FileResponse)
async def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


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

_PYLOG = re.compile(
    r"^(?P<ts>\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) - (?P<name>.+?) - "
    r"(?P<lvl>DEBUG|INFO|WARNING|ERROR|CRITICAL) - (?P<text>.*)$"
)
_SYSLOG = re.compile(r"^\[(\d{2}:\d{2}:\d{2})\] \[([^\]]*)\] (.*)$")
_STREAM_MAP = {
    "sys": "info", "ok": "ok", "warn": "warn", "err": "err",
    "cmd": "cmd", "out": "out", "info": "info", "debug": "debug",
    "mcp": "mcp",
}
# Detección de eventos relevantes de MCP/gateway para pintarlos destacados.
_MCP_RE = re.compile(r"call_tool|run_processing|'([a-z_0-9-]+)' (up|conectado)|herramientas registradas")


def _parse_log_line(source: str, line: str) -> dict[str, str] | None:
    """Parses one line of any log file into {ts, level, src, text}."""
    line = line.rstrip("\n")
    if not line.strip():
        return None
    m = _PYLOG.match(line)
    if m:
        ts = m.group("ts")[11:]  # solo HH:MM:SS
        lvl = m.group("lvl").lower()
        if lvl == "warning":
            lvl = "warn"
        elif lvl in ("error", "critical"):
            lvl = "err"
        text = m.group("text").strip()
        if _MCP_RE.search(text):
            lvl = "mcp"
        return {"ts": ts, "level": lvl, "src": source, "text": text}
    m = _SYSLOG.match(line)
    if m:
        stream = (m.group(2) or "out").strip().lower()
        return {
            "ts": m.group(1),
            "level": _STREAM_MAP.get(stream, "out"),
            "src": source,
            "text": m.group(3).strip(),
        }
    return {"ts": "", "level": "out", "src": source, "text": line.strip()}


def _all_log_rows(lines: int) -> list[dict[str, str]]:
    """Últimas `lines` líneas de TODOS los .log del perfil (system + gateway +
    cada MCP), ordenadas por timestamp."""
    rows: list[dict[str, str]] = []
    d = logs_dir()
    if not d.exists():
        return rows
    for path in sorted(d.glob("*.log")):
        try:
            data = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for line in data.splitlines()[-lines:]:
            row = _parse_log_line(path.stem, line)
            if row:
                rows.append(row)
    rows.sort(key=lambda r: (r.get("ts") or "", r.get("src") or "", r.get("text") or ""))
    return rows[-lines:]


@app.get("/api/logs")
async def api_logs(lines: int = 200) -> JSONResponse:
    return JSONResponse({"lines": _all_log_rows(lines), "path": str(logs_dir())})


@app.get("/api/logs/stream")
async def api_logs_stream(lines: int = 60):
    """SSE: cola de logs centralizada (system.log + gateway.log + logs de cada
    MCP). Manda las últimas `lines` de cada archivo y luego las nuevas que se
    vayan escribiendo (poll interno ~0.8 s)."""
    return EventSourceResponse(_log_stream(lines))


async def _log_stream(lines: int):
    d = logs_dir()
    d.mkdir(parents=True, exist_ok=True)
    for row in _all_log_rows(lines):
        yield {"event": "line", "data": json.dumps(row)}
    sizes: dict[str, int] = {}
    for path in d.glob("*.log"):
        sizes[path.name] = path.stat().st_size if path.exists() else 0
    while True:
        await asyncio.sleep(0.8)
        for path in sorted(d.glob("*.log")):
            try:
                cur = path.stat().st_size
            except OSError:
                continue
            prev = sizes.get(path.name, 0)
            if cur < prev:  # rotado/truncado
                prev = 0
                sizes[path.name] = cur
                continue
            if cur > prev:
                try:
                    with path.open("r", encoding="utf-8", errors="replace") as fh:
                        fh.seek(prev)
                        data = fh.read()
                except OSError:
                    continue
                sizes[path.name] = cur
                for line in data.splitlines():
                    row = _parse_log_line(path.stem, line)
                    if row:
                        yield {"event": "line", "data": json.dumps(row)}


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

@app.get("/api/dirs")
async def api_dirs(path: str = "") -> JSONResponse:
    """Devuelve subdirectorios para elegir una carpeta real del sistema.

    El navegador (input type=file) solo permite archivos y nunca entrega la
    ruta absoluta; por eso Atlas sirve este navegador. `path` vacío muestra la
    vista "Acceso rápido / Este equipo": Documentos, Descargas, Escritorio,
    Imágenes y las unidades, para guardar en SU computador — nunca ~/.atlasai.
    Navegar a una carpeta devuelve sus subdirectorios y su padre.
    """
    import string  # noqa: PLC0415

    raw = (path or "").strip().strip('"')

    if not raw:
        # Vista "Este equipo": carpetas personales + unidades.
        home = Path.home()
        quick: list[dict[str, str]] = []
        for name in ("Documents", "Documentos", "Downloads", "Descargas",
                     "Desktop", "Escritorio", "Pictures", "Imágenes", "Music", "Videos"):
            p = home / name
            if p.is_dir() and p.resolve() not in {Path(x["path"]) for x in quick}:
                quick.append({"name": name, "path": str(p.resolve()).replace("\\", "/")})
        if os.name == "nt":
            for ch in string.ascii_uppercase:
                drive = Path(f"{ch}:\\")
                if drive.exists() and str(drive).replace("\\", "/") not in {x["path"] for x in quick}:
                    quick.append({"name": f"{ch}:\\", "path": f"{ch}:/"})
        return JSONResponse({
            "path": str(home).replace("\\", "/"),
            "parent": "",
            "is_root": True,
            "quick": True,
            "dirs": quick,
        })

    start = Path(raw) if Path(raw).is_absolute() else (Path.cwd() / raw)
    root = start.resolve() if start.exists() else start
    if not root.exists() or not root.is_dir():
        return JSONResponse({"error": f"carpeta no existe: {root}"}, status_code=404)

    dirs: list[dict[str, str]] = []
    if os.name == "nt" and root.parent == root:
        dirs = [{"name": f"{ch}:\\", "path": f"{ch}:/"}
                for ch in string.ascii_uppercase if Path(f"{ch}:\\").exists()]
    else:
        try:
            for child in sorted(root.iterdir(), key=lambda c: c.name.lower()):
                try:
                    if child.is_dir() and not child.name.startswith("$"):
                        dirs.append({"name": child.name, "path": str(child).replace("\\", "/")})
                except OSError:
                    continue
        except OSError:
            pass

    parent = (str(root.parent).replace("\\", "/") if root.parent != root else "")
    return JSONResponse({
        "path": str(root).replace("\\", "/"),
        "parent": parent,
        "is_root": root.parent == root,
        "dirs": dirs,
    })


@app.post("/api/dirs/mkdir")
async def api_dirs_mkdir(payload: dict[str, Any]) -> JSONResponse:
    """Crea una subcarpeta dentro de `path` (para el navegador de carpetas)."""
    raw = (payload.get("path") or "").strip().strip('"')
    base = Path(raw) if Path(raw).is_absolute() else (Path.cwd() / raw)
    if not base.is_dir():
        return JSONResponse({"error": f"carpeta base no existe: {base}"}, status_code=400)
    name = (payload.get("name") or "").strip()
    if not name or any(c in name for c in '/\\:*?"<>|'):
        return JSONResponse({"error": "nombre de carpeta no válido"}, status_code=400)
    target = (base / name).resolve()
    try:
        target.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        return JSONResponse({"error": f"no se pudo crear la carpeta: {exc}"}, status_code=400)
    return JSONResponse({"path": str(target).replace("\\", "/"), "created": True})


@app.post("/api/pick-dir")
async def api_pick_dir(payload: dict[str, Any]) -> JSONResponse:
    """Abre el diálogo NATIVO de selección de carpeta del SO (Windows, macOS o
    Linux vía zenity/kdialog) desde el backend y devuelve la ruta absoluta
    elegida. El navegador (input file) nunca entrega rutas reales, por eso el
    diálogo corre en el servidor, que vive en la máquina del usuario.

    Devuelve {"path": null, "cancelled": true} si el usuario cancela, y 501
    "unsupported" si el SO no tiene ningún diálogo nativo disponible (el
    cliente cae al navegador web de /api/dirs).
    """
    picker = _folder_picker()
    if picker is None:
        return JSONResponse({"error": "unsupported"}, status_code=501)
    title = (payload.get("title") or "Elegir carpeta").strip()
    try:
        path = await asyncio.get_running_loop().run_in_executor(
            None, picker, title
        )
    except Exception as exc:  # noqa: BLE001
        return JSONResponse({"error": f"no se pudo abrir el diálogo: {exc}"},
                            status_code=500)
    if not path:
        return JSONResponse({"path": None, "cancelled": True})
    return JSONResponse({"path": str(Path(path)).replace("\\", "/")})


def _folder_picker():
    """Función de selección de carpeta nativa disponible en este SO, o None si
    no hay ninguna (Linux sin zenity ni kdialog instalados)."""
    if os.name == "nt":
        return _windows_folder_pick
    if sys.platform == "darwin":
        return _macos_folder_pick
    if shutil.which("zenity") or shutil.which("kdialog"):
        return _linux_folder_pick
    return None


def _windows_folder_pick(title: str) -> str | None:
    """Abre el diálogo NATIVO de explorador de Windows (IFileDialog con
    FOS_PICKFOLDERS) exactamente igual al que el navegador usa en el dropzone
    de Archivos: explorador completo con barra de dirección, Acceso rápido y
    botón "Nueva carpeta". Devuelve la ruta absoluta (None si cancela).

    Se compila en caliente con Add-Type (csc del .NET Framework). Requiere
    STA, por eso powershell se lanza con -STA.
    """
    import subprocess

    title_json = json.dumps(title)
    csharp = r"""
using System;
using System.Runtime.InteropServices;

namespace AtlasPick
{
    [ComImport, Guid("DC1C5A9C-E88A-4DDE-A5A1-60F82A20AEF7")]
    public class FileOpenDialogRCW { }

    [ComImport, Guid("42F85136-DB7E-439C-85F1-E4075D135FC8"),
     InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    public interface IFileDialog
    {
        [PreserveSig] uint Show(IntPtr hwndOwner);
        [PreserveSig] uint SetFileTypes(uint cFileTypes, IntPtr rgFilterSpec);
        [PreserveSig] uint SetFileTypeIndex(uint iFileType);
        [PreserveSig] uint GetFileTypeIndex(out uint piFileType);
        [PreserveSig] uint Advise(IntPtr pfde, out uint pdwCookie);
        [PreserveSig] uint Unadvise(uint dwCookie);
        [PreserveSig] uint SetOptions(uint fos);
        [PreserveSig] uint GetOptions(out uint pfos);
        [PreserveSig] uint SetDefaultFolder(IntPtr psi);
        [PreserveSig] uint SetFolder(IntPtr psi);
        [PreserveSig] uint GetFolder(out IntPtr ppsi);
        [PreserveSig] uint GetCurrentSelection(out IntPtr ppsi);
        [PreserveSig] uint SetFileName([MarshalAs(UnmanagedType.LPWStr)] string pszName);
        [PreserveSig] uint GetFileName(out IntPtr pszName);
        [PreserveSig] uint SetTitle([MarshalAs(UnmanagedType.LPWStr)] string pszTitle);
        [PreserveSig] uint SetOkButtonLabel([MarshalAs(UnmanagedType.LPWStr)] string pszText);
        [PreserveSig] uint SetFileNameLabel([MarshalAs(UnmanagedType.LPWStr)] string pszLabel);
        [PreserveSig] uint GetResult(out IntPtr ppsi);
        [PreserveSig] uint AddPlace(IntPtr psi, int fdap);
        [PreserveSig] uint SetDefaultExtension([MarshalAs(UnmanagedType.LPWStr)] string pszExt);
        [PreserveSig] uint Close(uint hr);
        [PreserveSig] uint SetClientGuid(ref Guid guid);
        [PreserveSig] uint ClearClientData();
        [PreserveSig] uint SetFilter(IntPtr pFilter);
    }

    [ComImport, Guid("43826D1E-E718-42EE-BC55-A1E261C37BFE"),
     InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    public interface IShellItem
    {
        [PreserveSig] uint BindToHandler(IntPtr pbc, ref Guid bhid, ref Guid riid, out IntPtr ppv);
        [PreserveSig] uint GetParent(out IntPtr ppsi);
        [PreserveSig] uint GetDisplayName(uint sigdnName, out IntPtr ppszName);
        [PreserveSig] uint GetAttributes(uint sfgaoMask, out uint psfgaoAttribs);
        [PreserveSig] uint Compare(IntPtr psi, uint hint, out int piOrder);
    }

    public static class Pick
    {
        public static string ShowFolder(string title)
        {
            const uint FOS_PICKFOLDERS = 0x00000020;
            const uint FOS_FORCEFILESYSTEM = 0x00000040;
            const uint FOS_PATHMUSTEXIST = 0x00000800;
            const uint FOS_CREATEPROMPT = 0x00002000;
            const uint SIGDN_FILESYSPATH = 0x80058000;

            var dlg = (IFileDialog)new FileOpenDialogRCW();
            dlg.SetOptions(FOS_PICKFOLDERS | FOS_FORCEFILESYSTEM | FOS_PATHMUSTEXIST | FOS_CREATEPROMPT);
            dlg.SetTitle(title);

            uint hr = dlg.Show(IntPtr.Zero);
            if (hr != 0) return null;

            IntPtr item;
            hr = dlg.GetResult(out item);
            if (hr != 0) return null;

            var si = (IShellItem)Marshal.GetObjectForIUnknown(item);
            IntPtr namePtr;
            si.GetDisplayName(SIGDN_FILESYSPATH, out namePtr);
            string path = namePtr == IntPtr.Zero ? null : Marshal.PtrToStringUni(namePtr);
            if (namePtr != IntPtr.Zero) Marshal.FreeCoTaskMem(namePtr);
            if (item != IntPtr.Zero) Marshal.Release(item);
            return path;
        }
    }
}
"""
    script = (
        "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8;"
        "Add-Type -TypeDefinition @'\n"
        + csharp
        + "'@\n"
        + "$p = [AtlasPick.Pick]::ShowFolder(" + title_json + ");"
        + "[Console]::Write($p);"
        + "Exit"
    )
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-STA", "-Command", script],
        capture_output=True,
        timeout=300,
    )
    out = proc.stdout.decode("utf-8", errors="replace").strip()
    return out or None


def _osascript_str(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _macos_folder_pick(title: str) -> str | None:
    """Abre el diálogo NATIVO de macOS ("choose folder" de AppleScript, el
    mismo panel del Finder), vía osascript. Devuelve la ruta absoluta
    (None si el usuario cancela)."""
    import subprocess

    script = f"POSIX path of (choose folder with prompt {_osascript_str(title)})"
    proc = subprocess.run(
        ["osascript", "-e", script],
        capture_output=True,
        timeout=300,
    )
    if proc.returncode != 0:
        return None
    out = proc.stdout.decode("utf-8", errors="replace").strip()
    return out or None


def _linux_folder_pick(title: str) -> str | None:
    """Abre el diálogo NATIVO de Linux con zenity o kdialog (el que esté
    instalado). Devuelve la ruta absoluta (None si el usuario cancela)."""
    import subprocess

    if shutil.which("zenity"):
        cmd = ["zenity", "--file-selection", "--directory", "--title", title]
    elif shutil.which("kdialog"):
        cmd = ["kdialog", "--title", title, "--getexistingdirectory", str(Path.home())]
    else:
        return None
    proc = subprocess.run(cmd, capture_output=True, timeout=300)
    if proc.returncode != 0:
        return None
    out = proc.stdout.decode("utf-8", errors="replace").strip()
    return out or None


# ---------------------------------------------------------------------------
# Selector NATIVO de archivos (multiselección) + parser de archivos de conexión
# ---------------------------------------------------------------------------

@app.post("/api/pick-files")
async def api_pick_files(payload: dict[str, Any]) -> JSONResponse:
    """Abre el diálogo NATIVO de selección de archivos del SO (Windows
    OpenFileDialog, macOS "choose file" o Linux zenity/kdialog) con
    multiselección, y devuelve las rutas absolutas. El navegador (input file)
    nunca entrega rutas reales; el diálogo corre en el backend que vive en la
    máquina del usuario. Devuelve {"paths": [], cancelled:true} si cancela y
    501 si el SO no tiene ningún diálogo nativo disponible."""
    picker = _files_picker()
    if picker is None:
        return JSONResponse({"error": "unsupported"}, status_code=501)
    title = (payload.get("title") or "Elegir archivos").strip()
    filter_spec = (payload.get("filter") or "Todos los archivos|*.*").strip()
    multiselect = bool(payload.get("multiselect", True))
    try:
        paths = await asyncio.get_running_loop().run_in_executor(
            None, picker, title, filter_spec, multiselect
        )
    except Exception as exc:  # noqa: BLE001
        return JSONResponse({"error": f"no se pudo abrir el diálogo: {exc}"},
                            status_code=500)
    if not paths:
        return JSONResponse({"paths": [], "cancelled": True})
    return JSONResponse({"paths": [str(Path(x)).replace("\\", "/") for x in paths],
                         "cancelled": False})


def _files_picker():
    """Función de selección de archivos nativa disponible en este SO, o None
    si no hay ninguna (Linux sin zenity ni kdialog instalados)."""
    if os.name == "nt":
        return _windows_files_pick
    if sys.platform == "darwin":
        return _macos_files_pick
    if shutil.which("zenity") or shutil.which("kdialog"):
        return _linux_files_pick
    return None


def _windows_files_pick(title: str, filter_spec: str, multiselect: bool) -> list[str]:
    """Abre el diálogo NATIVO OpenFileDialog de Windows con multiselección.
    `filter_spec` en formato OpenFileDialog: 'Bases de datos|*.sqlite;*.gpkg|Todos|*.*'."""
    import subprocess

    title_json = json.dumps(title)
    filter_json = json.dumps(filter_spec)
    ms = "$true" if multiselect else "$false"
    script = (
        "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8;"
        "Add-Type -AssemblyName System.Windows.Forms;"
        "$d = New-Object System.Windows.Forms.OpenFileDialog;"
        f"$d.Title = {title_json};"
        f"$d.Filter = {filter_json};"
        f"$d.Multiselect = {ms};"
        "$d.CheckFileExists = $true;"
        "$d.RestoreDirectory = $true;"
        "if ($d.ShowDialog() -eq 'OK') { [Console]::Write(($d.FileNames -join [char]10)) } else { [Console]::Write('') };"
        "Exit"
    )
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-STA", "-Command", script],
        capture_output=True,
        timeout=300,
    )
    out = proc.stdout.decode("utf-8", errors="replace")
    return [p for p in out.splitlines() if p.strip()]


def _macos_files_pick(title: str, filter_spec: str, multiselect: bool) -> list[str]:
    """Abre el diálogo NATIVO de macOS ("choose file" de AppleScript) con
    multiselección, vía osascript. `filter_spec` se ignora (AppleScript filtra
    por UTType, no hay traducción directa del formato de filtro de Windows)."""
    import subprocess

    prompt = _osascript_str(title)
    if multiselect:
        lines = [
            f"set theFiles to (choose file with prompt {prompt} "
            "with multiple selections allowed)",
            'set outputText to ""',
            "repeat with f in theFiles",
            "set outputText to outputText & POSIX path of f & linefeed",
            "end repeat",
            "return outputText",
        ]
    else:
        lines = [f"POSIX path of (choose file with prompt {prompt})"]
    cmd = ["osascript"]
    for line in lines:
        cmd += ["-e", line]
    proc = subprocess.run(cmd, capture_output=True, timeout=300)
    if proc.returncode != 0:
        return []
    out = proc.stdout.decode("utf-8", errors="replace")
    return [p for p in out.splitlines() if p.strip()]


def _linux_files_pick(title: str, filter_spec: str, multiselect: bool) -> list[str]:
    """Abre el diálogo NATIVO de Linux con zenity o kdialog (el que esté
    instalado), con multiselección. `filter_spec` se ignora (los formatos de
    filtro de zenity/kdialog no son compatibles con el de Windows)."""
    import subprocess

    if shutil.which("zenity"):
        cmd = ["zenity", "--file-selection", "--title", title, "--separator", "\n"]
        if multiselect:
            cmd.append("--multiple")
    elif shutil.which("kdialog"):
        cmd = ["kdialog", "--title", title]
        if multiselect:
            cmd += ["--multiple", "--separate-output"]
        cmd += ["--getopenfilename", str(Path.home())]
    else:
        return []
    proc = subprocess.run(cmd, capture_output=True, timeout=300)
    if proc.returncode != 0:
        return []
    out = proc.stdout.decode("utf-8", errors="replace")
    return [p for p in out.splitlines() if p.strip()]


@app.post("/api/parse-conn")
async def api_parse_conn(payload: dict[str, Any]) -> JSONResponse:
    """Lee un archivo de conexión (.pgpass o .ini/.conf/cfg) del computador del
    usuario y devuelve host/port/dbname/user/password para rellenar el formulario
    PostGIS. Solo lectura local, nunca escribe credenciales."""
    raw = (payload.get("path") or "").strip().strip('"')
    path = _abs(raw)
    if not path.is_file():
        return JSONResponse({"error": f"archivo no encontrado: {path}"}, status_code=404)
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        return JSONResponse({"error": f"{exc}"}, status_code=500)
    lower = path.name.lower()
    if lower.endswith(".pgpass") or "pgpass" in path.stem.lower():
        fields, kind = _parse_pgpass(text), "pgpass"
    elif lower.endswith((".ini", ".conf", ".cfg", ".txt", ".cnf")):
        fields, kind = _parse_ini_conn(text), "ini"
    else:
        return JSONResponse({"error": "tipo de archivo no soportado para una conexión"},
                            status_code=400)
    if not fields:
        return JSONResponse({"error": "no se encontraron datos de conexión en el archivo"},
                            status_code=400)
    return JSONResponse({"kind": kind, "fields": fields, "path": str(path)})


def _or_def(value: str, default: str) -> str:
    return default if value in ("", "*") else value


def _parse_pgpass(text: str) -> dict[str, str]:
    """Formato pgpass/pgpass.conf: host:puerto:bd:usuario:contraseña por línea."""
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split(":")
        if len(parts) < 5:
            continue
        host, port, dbname, user, password = parts[0], parts[1], parts[2], parts[3], ":".join(parts[4:])
        return {
            "host": _or_def(host.replace("\\:", ":").strip(), "localhost"),
            "port": _or_def(port.strip(), "5432"),
            "dbname": _or_def(dbname.strip(), "postgres"),
            "user": _or_def(user.strip(), "postgres"),
            "password": password.strip(),
        }
    return {}


def _parse_ini_conn(text: str) -> dict[str, str]:
    """INI con secciones o clave=valor sueltos (host/server, port, dbname/db, user)."""
    import configparser

    cp = configparser.ConfigParser()
    try:
        cp.read_string(text)
    except configparser.Error:
        return _parse_kv_conn(text)
    for section in cp.sections():
        d = {k.lower(): v.strip().strip('"').strip("'") for k, v in cp.items(section)}
        if not any(k in d for k in ("host", "server", "dbname", "database", "db", "user", "username")):
            continue
        return {
            "host": _or_def(d.get("host", d.get("server", "")), "localhost"),
            "port": _or_def(d.get("port", ""), "5432"),
            "dbname": _or_def(d.get("dbname", d.get("database", d.get("db", ""))), "postgres"),
            "user": _or_def(d.get("user", d.get("username", "")), "postgres"),
            "password": d.get("password", d.get("pass", "")),
        }
    return _parse_kv_conn(text)


def _parse_kv_conn(text: str) -> dict[str, str]:
    d: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith(("#", "[")) or "=" not in line:
            continue
        k, v = line.split("=", 1)
        d[k.strip().lower()] = v.strip().strip('"').strip("'")
    if not any(k in d for k in ("host", "server", "dbname", "database", "db", "user", "username")):
        return {}
    return {
        "host": _or_def(d.get("host", d.get("server", "")), "localhost"),
        "port": _or_def(d.get("port", ""), "5432"),
        "dbname": _or_def(d.get("dbname", d.get("database", d.get("db", ""))), "postgres"),
        "user": _or_def(d.get("user", d.get("username", "")), "postgres"),
        "password": d.get("password", d.get("pass", "")),
    }


# ---------------------------------------------------------------------------
# Búsqueda y apertura de archivos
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

@app.get("/api/lidar/files")
async def api_lidar_files() -> JSONResponse:
    """Nubes .las/.laz de los workspaces leidas del disco (incluye las que acaba de crear un job)."""
    from atlas_ai.tools.lidar_files import scan_lidar_files

    files = await asyncio.to_thread(scan_lidar_files)
    return JSONResponse({"files": files})


@app.post("/api/lidar/preview")
async def api_lidar_preview(payload: dict[str, Any]) -> JSONResponse:
    """Lee un archivo LAS/LAZ y devuelve una muestra ligera (submuestreada si
    hace falta) apta para dibujar en un <canvas>: puntos [x_norm, y_norm,
    clasificación] con X/Y normalizados a [0,1] y el histograma de clases
    presentes. Ver `_las_preview_impl` en atlas_ai/builtin_mcps/lidar/server.py."""
    raw = (payload.get("path") or "").strip().strip('"')
    if not raw:
        return JSONResponse({"error": "'path' requerido"}, status_code=400)
    path = _abs(raw)
    if not path.is_file():
        return JSONResponse({"error": f"archivo no encontrado: {path}"}, status_code=404)
    if not (_within(path) or lidar_stage.is_staged(path)):
        return JSONResponse({"error": "ruta fuera de workspaces/repo"}, status_code=403)
    try:
        max_points = int(payload.get("max_points") or 30000)
    except (TypeError, ValueError):
        max_points = 30000

    from atlas_ai.builtin_mcps.lidar.server import _las_preview_impl

    rep = await asyncio.to_thread(_las_preview_impl, str(path), max_points)
    if "error" in rep:
        return JSONResponse(rep, status_code=400)
    rep["staged"] = lidar_stage.is_staged(path)
    rep["source"] = lidar_stage.source_of(path)
    return JSONResponse(rep)


@app.post("/api/lidar/dem-preview")
async def api_lidar_dem_preview(payload: dict[str, Any]) -> JSONResponse:
    """Superficie (DTM/DSM/CHM GeoTIFF) reducida a una rejilla ligera para verla en 3D en el visor, antes de guardarla."""
    path = _abs((payload.get("path") or "").strip().strip('"'))
    if not path.is_file():
        return JSONResponse({"error": f"archivo no encontrado: {path}"}, status_code=404)
    if not (_within(path) or lidar_stage.is_staged(path)):
        return JSONResponse({"error": "ruta fuera de workspaces/repo"}, status_code=403)
    from atlas_ai.builtin_mcps.lidar.server import _dem_preview_impl

    rep = await asyncio.to_thread(_dem_preview_impl, str(path), int(payload.get("max_side") or 300))
    if "error" in rep:
        return JSONResponse(rep, status_code=400)
    rep["staged"] = lidar_stage.is_staged(path)
    rep["source"] = lidar_stage.source_of(path)
    return JSONResponse(rep)


@app.post("/api/lidar/live-preview")
async def api_lidar_live_preview(payload: dict[str, Any]) -> JSONResponse:
    """Muestra del resultado PARCIAL de un Job de zonas en curso (`<salida>.live.las`, se reescribe tras cada zona)."""
    out = _abs((payload.get("path") or "").strip().strip('"'))
    if not lidar_stage.is_staged(out):
        return JSONResponse({"error": "no es un resultado en vista previa"}, status_code=403)
    live = lidar_stage.live_path(out)
    if not live.is_file():
        return JSONResponse({"error": "Aún no hay zonas terminadas para mostrar"}, status_code=404)
    src = lidar_stage.source_of(out)
    from atlas_ai.builtin_mcps.lidar.server import _las_preview_impl

    rep = await asyncio.to_thread(_las_preview_impl, str(live), int(payload.get("max_points") or 30000), src)
    if "error" in rep:
        return JSONResponse(rep, status_code=400)
    rep.update(staged=False, live=True, source=src)
    return JSONResponse(rep)


@app.post("/api/lidar/stage-path")
async def api_lidar_stage_path(payload: dict[str, Any]) -> JSONResponse:
    """Dónde quedará en la vista previa el resultado de aplicar `suffix` a `path` (el visor lo abre al terminar el Job)."""
    raw = (payload.get("path") or "").strip().strip('"')
    if not raw:
        return JSONResponse({"error": "'path' requerido"}, status_code=400)
    src = _abs(raw)
    if not (_within(src) or lidar_stage.is_staged(src)):
        return JSONResponse({"error": "ruta fuera de workspaces/repo"}, status_code=403)
    out = lidar_stage.stage_path(str(src), str(payload.get("suffix") or "_ml"), str(payload.get("ext") or "") or None)
    return JSONResponse({"path": out})


@app.post("/api/lidar/commit")
async def api_lidar_commit(payload: dict[str, Any]) -> JSONResponse:
    """Guarda un resultado en vista previa dentro del workspace del original (copia con nombre único)."""
    path = _abs((payload.get("path") or "").strip().strip('"'))
    if not lidar_stage.is_staged(path):
        return JSONResponse({"error": "no es un resultado en vista previa"}, status_code=403)
    try:
        dest = await asyncio.to_thread(lidar_stage.commit, str(path), str(payload.get("name") or ""))
    except (FileNotFoundError, OSError) as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    name = console._workspace_containing(Path(dest))
    if name:
        from atlas_ai.tools import resources

        await asyncio.to_thread(resources.rescan_workspace, name)
    return JSONResponse({"path": dest, "workspace": name})


@app.post("/api/lidar/discard")
async def api_lidar_discard(payload: dict[str, Any]) -> JSONResponse:
    path = _abs((payload.get("path") or "").strip().strip('"'))
    try:
        origin = await asyncio.to_thread(lidar_stage.discard, str(path))
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=403)
    return JSONResponse({"source": origin})


@app.get("/api/lidar/download")
async def api_lidar_download(path: str) -> FileResponse:
    """Descarga un LAS/LAZ (resultado en vista previa o nube del workspace) como archivo adjunto."""
    p = _abs(path.strip().strip('"'))
    if not (_within(p) or lidar_stage.is_staged(p)) or p.suffix.lower() not in (".las", ".laz", ".tif", ".tiff") or not p.is_file():
        raise HTTPException(status_code=404, detail="archivo no disponible")
    return FileResponse(p, media_type="application/octet-stream", filename=p.name)


@app.get("/api/lidar/models")
async def api_lidar_models() -> JSONResponse:
    from atlas_ai.builtin_mcps.lidar import ml_classify

    err = ml_classify.deps_error()
    models = [] if err else await asyncio.to_thread(ml_classify.list_models)
    gpu = await asyncio.to_thread(ml_classify.gpu_status) if not err else None
    return JSONResponse({"models": models, "error": err, "gpu": gpu})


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

@app.get("/api/reports")
async def api_reports() -> JSONResponse:
    from atlas_ai.paths import reports_dir

    d = reports_dir()
    if not d.exists():
        return JSONResponse({"reports": []})
    items = sorted(
        (p for p in d.iterdir() if p.is_file() and p.suffix.lower() in (".pdf", ".html")),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    return JSONResponse({
        "reports": [
            {"filename": p.name, "size": p.stat().st_size, "modified": p.stat().st_mtime}
            for p in items
        ]
    })


@app.get("/api/reports/{filename}", response_model=None)
async def api_report_download(filename: str, inline: int = 0) -> FileResponse | JSONResponse:
    from atlas_ai.paths import reports_dir

    safe_name = Path(filename).name  # descarta cualquier componente de ruta (path traversal)
    path = reports_dir() / safe_name
    if not path.is_file():
        return JSONResponse({"error": "reporte no encontrado"}, status_code=404)
    media_type = "application/pdf" if path.suffix.lower() == ".pdf" else "text/html"
    return FileResponse(
        str(path), media_type=media_type, filename=safe_name,
        content_disposition_type="inline" if inline else "attachment",
    )


@app.post("/api/reports/job")
async def api_report_from_job(payload: dict[str, Any]) -> JSONResponse:
    """Genera el reporte profesional automático de un job (sin LLM)."""
    from atlas_ai.reporting.job_report import generate_job_report

    formato = payload.get("formato", "pdf")
    if formato not in ("pdf", "html"):
        return JSONResponse({"error": "formato inválido (pdf|html)"}, status_code=400)
    res = await asyncio.to_thread(
        generate_job_report, payload.get("job_id"),
        formato=formato, template=payload.get("template", "default"),
    )
    return JSONResponse(res, status_code=200 if res.get("ok") else 404)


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