# ==============================================================================
# SCRIPT_ID: views_webui_routes_pickers
# DESCRIPTION: Navegador de carpetas y selectores nativos de carpeta/archivo (extraido de views/webui/server.py; mismo comportamiento).
# INPUTS: {"request": "HTTP"}
# OUTPUTS: {"response": "JSON/archivo"}
# DEPENDENCIES: [fastapi]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

import asyncio
import logging
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from atlasgeo_ai.views.webui.routes.common import clean_path, remember_picked

log = logging.getLogger(__name__)


router = APIRouter()

# Un solo dialogo nativo a la vez (varios abiertos apilan ventanas y bloquean hilos 5 min).
_PICK_LOCK = asyncio.Lock()


def _busy() -> JSONResponse:
    return JSONResponse({"error": "ya hay un diálogo de selección abierto; ciérralo o espera"}, status_code=409)


def _pick_env(**values: str) -> dict[str, str]:
    """Entorno del subproceso con title/filter en variables: NUNCA se interpolan en el script."""
    env = dict(os.environ)
    for k, v in values.items():
        env["ATLASGEO_PICK_" + k.upper()] = v
    return env


@router.get("/api/dirs")
async def api_dirs(path: str = "") -> JSONResponse:
    """Devuelve subdirectorios para elegir una carpeta real del sistema.

    El navegador (input type=file) solo permite archivos y nunca entrega la
    ruta absoluta; por eso AtlasGeo sirve este navegador. `path` vacío muestra la
    vista "Acceso rápido / Este equipo": Documentos, Descargas, Escritorio,
    Imágenes y las unidades, para guardar en SU computador — nunca ~/.atlasgeo.
    Navegar a una carpeta devuelve sus subdirectorios y su padre.
    """
    import string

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


@router.post("/api/dirs/mkdir")
async def api_dirs_mkdir(payload: dict[str, Any]) -> JSONResponse:
    """Crea una subcarpeta dentro de `path` (para el navegador de carpetas)."""
    raw = clean_path(payload.get("path"))
    base = Path(raw) if Path(raw).is_absolute() else (Path.cwd() / raw)
    if not base.is_dir():
        return JSONResponse({"error": f"carpeta base no existe: {base}"}, status_code=400)
    name = str(payload.get("name") or "").strip() if isinstance(payload.get("name"), (str, int)) else ""
    if not name or any(c in name for c in '/\\:*?"<>|'):
        return JSONResponse({"error": "nombre de carpeta no válido"}, status_code=400)
    target = (base / name).resolve()
    try:
        target.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        return JSONResponse({"error": f"no se pudo crear la carpeta: {exc}"}, status_code=400)
    return JSONResponse({"path": str(target).replace("\\", "/"), "created": True})


_LOCATE_BUDGET_S = 6.0          # tope de la busqueda de una carpeta soltada
_LOCATE_SKIP = {"windows", "program files", "program files (x86)", "programdata", "appdata", "$recycle.bin",
                "system volume information", "node_modules", ".git", ".venv", "__pycache__", "recovery"}


def _locate_roots() -> list[tuple[Path, int]]:
    """(raiz, profundidad) donde buscar, de lo mas probable a lo menos: carpetas de los workspaces y de la Biblioteca
    (y sus padres), las carpetas personales y las unidades."""
    import string

    roots: list[tuple[Path, int]] = []
    known: list[str] = []
    try:
        from atlasgeo_ai.tools import biblioteca
        from atlasgeo_ai.tools.config_store import AtlasConfig

        known += [str(v.get("path") or "") for v in AtlasConfig().list_workspaces().values()]
        known += [str(c.get("path") or "") for c in biblioteca.listing()]
    except Exception:  # noqa: BLE001 - sin registros: se busca en las carpetas personales
        log.debug("sin registros: se busca en las carpetas personales", exc_info=True)
    for raw in filter(None, known):
        p = Path(raw)
        roots += [(p.parent, 3), (p, 4)]
    home = Path.home()
    roots += [(home / n, 6) for n in ("Desktop", "Escritorio", "Documents", "Documentos", "Downloads", "Descargas",
                                      "Pictures", "Imágenes", "Videos", "OneDrive")]
    roots.append((home, 4))
    if os.name == "nt":
        roots += [(Path(f"{ch}:\\"), 5 if ch != "C" else 4) for ch in string.ascii_uppercase
                  if ch != "A" and Path(f"{ch}:\\").exists()]
    return [(r, d) for r, d in roots if r.is_dir()]


def locate_dir(name: str, children: list[str], budget_s: float = _LOCATE_BUDGET_S) -> list[str]:
    """Carpetas llamadas `name` que contienen todos los `children` (muestra de su contenido). El navegador nunca da
    la ruta de una carpeta soltada: se encuentra por nombre y se confirma por contenido. Recorre las raices de la mas
    probable a la menos y para en la primera que tenga coincidencias (o al agotar el tiempo)."""
    import time
    from collections import deque

    target = name.strip().lower()
    sample = [c for c in children if c][:20]
    deadline = time.monotonic() + budget_s
    found: dict[str, str] = {}
    depth_seen: dict[str, int] = {}          # carpeta -> niveles que quedaban al recorrerla (no se repite mas corto)
    for root, depth in _locate_roots():
        frontier = deque([(root, depth)])
        while frontier and time.monotonic() < deadline:
            current, remaining = frontier.popleft()
            key = os.path.normcase(str(current))
            if depth_seen.get(key, -1) >= remaining:
                continue
            depth_seen[key] = remaining
            try:
                entries = [e for e in os.scandir(current) if e.is_dir(follow_symlinks=False)]
            except OSError:
                continue
            for entry in entries:
                low = entry.name.lower()
                if low == target and os.path.normcase(entry.path) not in found:
                    try:
                        names = set(os.listdir(entry.path))
                    except OSError:
                        names = set()
                    if all(c in names for c in sample):
                        found[os.path.normcase(entry.path)] = entry.path
                if remaining > 1 and low not in _LOCATE_SKIP and not low.startswith((".", "$")):
                    frontier.append((Path(entry.path), remaining - 1))
        if found or time.monotonic() >= deadline:
            break
    return [str(Path(f)).replace("\\", "/") for f in found.values()]


@router.post("/api/locate-dir")
async def api_locate_dir(payload: dict[str, Any]) -> JSONResponse:
    """Ruta real de una carpeta SOLTADA en la pagina: `name` y una muestra de los nombres que contiene."""
    name = str(payload.get("name") or "").strip()
    if not name or any(c in name for c in '/\\:*?"<>|'):
        return JSONResponse({"error": "nombre de carpeta no válido"}, status_code=400)
    children = [str(c) for c in (payload.get("children") or []) if isinstance(c, str)][:20]
    paths = await asyncio.to_thread(locate_dir, name, children)
    return JSONResponse({"paths": paths})


@router.post("/api/pick-dir")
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
    title = str(payload.get("title") or "Elegir carpeta").strip()
    if _PICK_LOCK.locked():
        return _busy()
    try:
        async with _PICK_LOCK:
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

            // Dueño invisible y TopMost en el centro de la pantalla: sin él el diálogo nace detrás del
            // navegador (el proceso no tiene el foco) y el usuario cree que no se abrió.
            var area = System.Windows.Forms.Screen.PrimaryScreen.WorkingArea;
            var owner = new System.Windows.Forms.Form();
            owner.TopMost = true;
            owner.ShowInTaskbar = false;
            owner.FormBorderStyle = System.Windows.Forms.FormBorderStyle.None;
            owner.StartPosition = System.Windows.Forms.FormStartPosition.Manual;
            owner.Bounds = new System.Drawing.Rectangle(area.Left + area.Width / 2, area.Top + area.Height / 3, 1, 1);
            owner.Opacity = 0;
            owner.Show();
            owner.Activate();
            uint hr = dlg.Show(owner.Handle);
            owner.Close();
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
        "Add-Type -ReferencedAssemblies System.Windows.Forms,System.Drawing -TypeDefinition @'\n"
        + csharp
        + "'@\n"
        + "$p = [AtlasPick.Pick]::ShowFolder($env:ATLASGEO_PICK_TITLE);"
        + "[Console]::Write($p);"
        + "Exit"
    )
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-STA", "-Command", script],
        capture_output=True,
        timeout=300,
        env=_pick_env(title=title),
    )
    out = proc.stdout.decode("utf-8", errors="replace").strip()
    return out or None


def _osascript_str(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _macos_folder_pick(title: str) -> str | None:
    """Abre el diálogo NATIVO de macOS ("choose folder" de AppleScript, el
    mismo panel del Finder), vía osascript. Devuelve la ruta absoluta
    (None si el usuario cancela)."""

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

@router.post("/api/pick-files")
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
    title = str(payload.get("title") or "Elegir archivos").strip()
    filter_spec = str(payload.get("filter") or "Todos los archivos|*.*").strip()
    multiselect = bool(payload.get("multiselect", True))
    # Carpeta donde abre el dialogo (p. ej. la carpeta de workflows); una que no existe se ignora.
    initial_dir = str(payload.get("initial_dir") or "").strip()
    if initial_dir and not Path(initial_dir).is_dir():
        initial_dir = ""
    if _PICK_LOCK.locked():
        return _busy()
    try:
        async with _PICK_LOCK:
            paths = await asyncio.get_running_loop().run_in_executor(
                None, picker, title, filter_spec, multiselect, initial_dir
            )
    except Exception as exc:  # noqa: BLE001
        return JSONResponse({"error": f"no se pudo abrir el diálogo: {exc}"},
                            status_code=500)
    if not paths:
        return JSONResponse({"paths": [], "cancelled": True})
    remember_picked([str(x) for x in paths])      # habilita /api/parse-conn sobre lo elegido (un solo uso)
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


def _windows_files_pick(title: str, filter_spec: str, multiselect: bool, initial_dir: str = "") -> list[str]:
    """Abre el diálogo NATIVO OpenFileDialog de Windows con multiselección.
    `filter_spec` en formato OpenFileDialog: 'Bases de datos|*.sqlite;*.gpkg|Todos|*.*'."""

    script = _windows_files_script(multiselect)
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-STA", "-Command", script],
        capture_output=True,
        timeout=300,
        env=_pick_env(title=title, filter=filter_spec, dir=initial_dir),
    )
    out = proc.stdout.decode("utf-8", errors="replace")
    return [p for p in out.splitlines() if p.strip()]


def _windows_files_script(multiselect: bool) -> str:
    """Script PowerShell constante: title/filter/carpeta inicial se leen de $env:ATLASGEO_PICK_TITLE/_FILTER/_DIR
    (sin interpolar texto del usuario, asi `$(calc)` o un backtick en el titulo no se ejecutan)."""
    ms = "$true" if multiselect else "$false"
    return (
        "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8;"
        "Add-Type -AssemblyName System.Windows.Forms,System.Drawing;"
        "$d = New-Object System.Windows.Forms.OpenFileDialog;"
        "$d.Title = $env:ATLASGEO_PICK_TITLE;"
        "$d.Filter = $env:ATLASGEO_PICK_FILTER;"
        f"$d.Multiselect = {ms};"
        "$d.CheckFileExists = $true;"
        "$d.RestoreDirectory = $true;"
        "if ($env:ATLASGEO_PICK_DIR) { $d.InitialDirectory = $env:ATLASGEO_PICK_DIR };"
        # Dueño TopMost invisible: sin él el diálogo nace detrás del navegador.
        "$o = New-Object System.Windows.Forms.Form;"
        "$o.TopMost = $true; $o.ShowInTaskbar = $false; $o.Opacity = 0;"
        "$o.FormBorderStyle = 'None'; $o.StartPosition = 'CenterScreen'; $o.Size = New-Object System.Drawing.Size(1,1);"
        "$o.Show(); $o.Activate();"
        "$r = $d.ShowDialog($o); $o.Close();"
        "if ($r -eq 'OK') { [Console]::Write(($d.FileNames -join [char]10)) } else { [Console]::Write('') };"
        "Exit"
    )


def _macos_files_pick(title: str, filter_spec: str, multiselect: bool, initial_dir: str = "") -> list[str]:
    """Abre el diálogo NATIVO de macOS ("choose file" de AppleScript) con
    multiselección, vía osascript. `filter_spec` se ignora (AppleScript filtra
    por UTType, no hay traducción directa del formato de filtro de Windows)."""

    prompt = _osascript_str(title)
    if initial_dir:
        prompt += f" default location (POSIX file {_osascript_str(initial_dir)})"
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


def _linux_files_pick(title: str, filter_spec: str, multiselect: bool, initial_dir: str = "") -> list[str]:
    """Abre el diálogo NATIVO de Linux con zenity o kdialog (el que esté
    instalado), con multiselección. `filter_spec` se ignora (los formatos de
    filtro de zenity/kdialog no son compatibles con el de Windows)."""

    if shutil.which("zenity"):
        cmd = ["zenity", "--file-selection", "--title", title, "--separator", "\n"]
        if multiselect:
            cmd.append("--multiple")
        if initial_dir:
            cmd += ["--filename", str(Path(initial_dir)) + os.sep]
    elif shutil.which("kdialog"):
        cmd = ["kdialog", "--title", title]
        if multiselect:
            cmd += ["--multiple", "--separate-output"]
        cmd += ["--getopenfilename", initial_dir or str(Path.home())]
    else:
        return []
    proc = subprocess.run(cmd, capture_output=True, timeout=300)
    if proc.returncode != 0:
        return []
    out = proc.stdout.decode("utf-8", errors="replace")
    return [p for p in out.splitlines() if p.strip()]
