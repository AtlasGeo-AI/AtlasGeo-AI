# ==============================================================================
# SCRIPT_ID: envi_mcp_server
# DESCRIPTION: Servidor MCP de ENVI (teledeteccion, Harris/NV5). NO reimplementa
#   algoritmos: expone el catalogo nativo de ENVITask (~240 tareas: clasificacion,
#   indices espectrales, pansharpening, atmosferica, deteccion de cambios...) con
#   el mismo enfoque de QGIS/ArcGIS: buscar -> ver parametros -> ejecutar. El
#   catalogo se lee de los .task de la instalacion (sin arrancar ENVI); la
#   ejecucion lanza `envi_idl.exe` headless (ENVI(/HEADLESS)) en un subproceso.
# INPUTS: {"task_name": "str nombre ENVITask", "params": "dict parametros de la tarea"}
# OUTPUTS: {"dict": "parametros de salida de la tarea (rutas de raster/vector, valores)"}
# DEPENDENCIES: [ENVI 5.x con licencia (envi_idl.exe)]
# EPSG_TARGET: dynamic (lo define cada tarea/raster de entrada)
# ==============================================================================
"""Servidor MCP de ENVI.

Autodetecta la instalacion (`C:/Program Files/{Harris,NV5,Exelis}/ENVI*`) o usa
`ENVI_HOME` (carpeta ENVI56) / `ENVI_IDL_EXE` (ruta a envi_idl.exe) del `.env`.
ENVI se abre UNA sola vez (sesion persistente con ventana, ~30 s) y se reutiliza:
un bucle IDL dentro del proceso atiende los pedidos que Python deja en una carpeta
buzon y devuelve la salida por archivo. Los rasters resultantes se muestran en la
vista de ENVI. Solo se cierra con `envi_close_session` o al terminar el servidor.
`ENVI_PERSISTENT=0` vuelve al modo antiguo (headless, un proceso por llamada).
"""

from __future__ import annotations

import asyncio
import atexit
import glob
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
from functools import lru_cache
from pathlib import Path
from typing import Any

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

from atlasgeo_ai.builtin_mcps import get_logger

log = get_logger("envi-mcp", server_name="envi")

mcp = FastMCP("ENVI-Server")

_RUN_LOCK = threading.Lock()  # una sesion ENVI a la vez (licencia y RAM)
_NOISE = ("NLS unused message", "log4j:WARN")
_SETUP_HELP = (
    "No se encontro ENVI. Define en .env ENVI_HOME (carpeta de instalacion, p. ej. "
    "C:\\Program Files\\Harris\\ENVI56) o ENVI_IDL_EXE (ruta a envi_idl.exe) y ejecuta atlasgeo_reload."
)

_NUMERIC = {"byte", "int", "uint", "long", "ulong", "long64", "ulong64", "float", "double", "integer"}
_BOOL = {"bool", "boolean"}
_STRING = {"string"}
_URI_TYPES = {"enviuri", "envivirtualizableuri"}


# ---------------------------------------------------------------------------
# Instalacion y catalogo de tareas
# ---------------------------------------------------------------------------


def _find_exe() -> Path | None:
    explicit = os.getenv("ENVI_IDL_EXE", "").strip()
    if explicit and Path(explicit).is_file():
        return Path(explicit)
    home = os.getenv("ENVI_HOME", "").strip()
    patterns = []
    if home:
        patterns.append(str(Path(home) / "IDL*" / "bin" / "bin.x86_64" / "envi_idl.exe"))
    for pf in {os.getenv("ProgramFiles", r"C:\Program Files"), os.getenv("ProgramFiles(x86)", "")}:
        if pf:
            patterns.append(str(Path(pf) / "*" / "ENVI*" / "IDL*" / "bin" / "bin.x86_64" / "envi_idl.exe"))
    found = sorted({p for pat in patterns for p in glob.glob(pat)}, reverse=True)
    return Path(found[0]) if found else None


def _envi_home(exe: Path) -> Path:
    home = os.getenv("ENVI_HOME", "").strip()
    return Path(home) if home else exe.parents[3]


def _task_dirs(exe: Path) -> list[Path]:
    home = _envi_home(exe)
    dirs = [home / "resource" / "templates" / "tasks", home / "extensions", home / "custom_code"]
    for extra in os.getenv("ENVI_TASK_DIRS", "").split(os.pathsep):
        if extra.strip():
            dirs.append(Path(extra.strip()))
    return [d for d in dirs if d.is_dir()]


@lru_cache(maxsize=2)
def _catalog(exe_str: str) -> dict[str, dict[str, Any]]:
    """{nombre_en_minusculas: definicion .task} de todos los directorios de tareas."""
    cat: dict[str, dict[str, Any]] = {}
    for d in _task_dirs(Path(exe_str)):
        for f in d.rglob("*.task"):
            try:
                data = json.loads(f.read_text(encoding="utf-8-sig"))
            except (OSError, json.JSONDecodeError):
                continue
            # Un .task corrupto/hostil (parametros que no son lista de dicts con name y type) se descarta:
            # si no, rompe el catalogo entero con KeyError/AttributeError en cada busqueda.
            params = data.get("parameters") if isinstance(data, dict) else None
            if (
                isinstance(data, dict)
                and isinstance(data.get("name"), str)
                and data["name"].strip()
                and isinstance(params, list)
                and all(isinstance(p, dict) and isinstance(p.get("name"), str) and "type" in p for p in params)
            ):
                data["_file"] = str(f)
                cat[str(data["name"]).lower()] = data
    return cat


def _need_exe() -> tuple[Path | None, dict[str, Any] | None]:
    exe = _find_exe()
    if exe is None:
        return None, {"error": _SETUP_HELP}
    return exe, None


def _short(text: Any, n: int) -> str:
    s = " ".join(str(text or "").split())
    return s if len(s) <= n else s[: n - 1] + "…"


# ---------------------------------------------------------------------------
# Generacion de codigo IDL
# ---------------------------------------------------------------------------


def _q(value: Any) -> str:
    text = str(value)
    # Un salto de linea o NUL cortaria el literal IDL y dejaria texto suelto como codigo.
    if any(c in text for c in "\r\n\x00"):
        raise ValueError(f"valor con saltos de linea o caracteres de control no permitido: {text[:60]!r}")
    return "'" + text.replace("'", "''") + "'"


def _sq(path: Any) -> str:
    """Ruta (con '/') lista para ir DENTRO de un literal IDL entre comillas simples (O'Brien -> O''Brien)."""
    return str(path).replace("\\", "/").replace("'", "''")


def _path(value: Any) -> str:
    return _q(str(value).replace("\\", "/"))


def _scalar(value: Any) -> str:
    if isinstance(value, bool):
        return "1b" if value else "0b"
    if isinstance(value, int):
        return f"{value}L"
    if isinstance(value, float):
        if value != value:
            return "!values.d_nan"
        if value in (float("inf"), float("-inf")):
            return "!values.d_infinity" if value > 0 else "-!values.d_infinity"
        return f"{value!r}d"
    return _q(value)


def _literal(value: Any) -> str:
    if isinstance(value, (list, tuple)):
        return "[" + ",".join(_scalar(v) for v in value) + "]"
    return _scalar(value)


def _norm_type(t: str) -> str:
    return str(t or "").strip().lower()


def _is_array(t: str) -> bool:
    return t.endswith("array")


def _idl_input(ptype: str, value: Any) -> str | None:
    """Expresion IDL para un parametro de entrada, o None si el tipo no esta soportado."""
    t = _norm_type(ptype)
    items = list(value) if isinstance(value, (list, tuple)) else [value]
    if t == "envirasterarray":
        return "[" + ",".join(f"e.OpenRaster({_path(v)})" for v in items) + "]"
    if t == "enviraster":
        return f"e.OpenRaster({_path(value)})"
    if t == "envivector":
        return f"e.OpenVector({_path(value)})"
    if t == "enviuriarray":
        return "[" + ",".join(_path(v) for v in items) + "]"
    if t in _URI_TYPES:
        return _path(value)
    base = t[:-5] if _is_array(t) else t
    if base in _NUMERIC | _BOOL | _STRING:
        if base in _STRING:
            strs = [_path(v) if ("/" in str(v) or "\\" in str(v)) else _q(v) for v in items]
            return "[" + ",".join(strs) + "]" if _is_array(t) else strs[0]
        return _literal(value)
    return None


def _idl_output_lines(name: str, ptype: str) -> list[str]:
    """Lineas IDL que escriben `OUT<TAB>nombre<TAB>valor` para un parametro de salida."""
    t = _norm_type(ptype)
    v = f"t.{name}"
    if t == "enviraster":
        return [
            f"  if obj_valid({v}) then printf, u, 'OUT'+tab+'{name}'+tab+{v}.URI+tab+"
            f"strtrim(string({v}.NCOLUMNS),2)+'x'+strtrim(string({v}.NROWS),2)+'x'+strtrim(string({v}.NBANDS),2)"
        ]
    if t == "envirasterarray":
        return [
            f"  if n_elements({v}) gt 0 then for i=0,n_elements({v})-1 do if obj_valid({v}[i]) then "
            f"printf, u, 'OUT'+tab+'{name}'+tab+{v}[i].URI+tab+"
            f"strtrim(string({v}[i].NCOLUMNS),2)+'x'+strtrim(string({v}[i].NROWS),2)+'x'+strtrim(string({v}[i].NBANDS),2)"
        ]
    if t in ("envivector",):
        return [f"  if obj_valid({v}) then printf, u, 'OUT'+tab+'{name}'+tab+{v}.URI"]
    base = t[:-5] if _is_array(t) else t
    if base in _STRING:
        return [f"  if n_elements({v}) gt 0 then printf, u, 'OUT'+tab+'{name}'+tab+strjoin(string({v}),',')"]
    if base in _NUMERIC | _BOOL:
        return [
            f"  if n_elements({v}) gt 0 then printf, u, 'OUT'+tab+'{name}'+tab+"
            f"strjoin(strtrim(string({v},format='(G0)'),2),',')"
        ]
    return []


def _wrap_pro(pro_name: str, out_file: Path, body: list[str], start_envi: bool = True) -> str:
    lines = [
        f"pro {pro_name}",
        "  compile_opt idl2",
        f"  openw, u, {_path(out_file)}, /get_lun",
        "  tab = string(9b)",
        "  catch, err",
        "  if err ne 0 then begin",
        "    catch, /cancel",
        "    printf, u, 'ERR'+tab+!error_state.msg+' '+!error_state.sys_msg",
        "    free_lun, u",
        "    return",
        "  endif",
    ]
    if start_envi:
        lines.append("  e = ENVI(/HEADLESS)")
    lines += body
    if start_envi:
        lines.append("  e.Close")
    lines += ["  printf, u, 'DONE'", "  free_lun, u", "end"]
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# Ejecucion
# ---------------------------------------------------------------------------


def _kill_tree(proc: subprocess.Popen) -> None:
    if os.name == "nt":
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True)
    else:
        proc.kill()


def _execute_pro(exe: Path, pro_name: str, pro_src: str, workdir: Path, out_file: Path, timeout: float) -> dict[str, Any]:
    """Ejecuta un .pro con envi_idl.exe y devuelve {"lines": [...], "elapsed_s", "stderr"} o {"error"}."""
    (workdir / f"{pro_name}.pro").write_text(pro_src, encoding="utf-8")
    wd = _sq(workdir)
    cmd = [str(exe), "-e", f"!path=!path+';{wd}' & {pro_name} & exit"]
    t0 = time.time()
    with _RUN_LOCK:
        proc = subprocess.Popen(
            cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            errors="replace", creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        try:
            _, stderr = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            _kill_tree(proc)
            proc.communicate()
            return {"error": f"ENVI excedio el timeout de {timeout:.0f}s y se cancelo (sube `timeout` si la tarea es pesada)."}
    elapsed = round(time.time() - t0, 1)
    stderr = "\n".join(l for l in (stderr or "").splitlines() if l.strip() and not any(n in l for n in _NOISE))
    if not out_file.is_file():
        return {"error": "ENVI no produjo resultado (¿licencia o instalacion?).", "stderr": stderr[-500:], "elapsed_s": elapsed}
    lines = out_file.read_text(encoding="utf-8", errors="replace").splitlines()
    return {"lines": lines, "elapsed_s": elapsed, "stderr": stderr[-500:]}


_LOOP_PRO = """pro atlasgeo_envi_gui, nm
  compile_opt idl2
  common atlasgeo_envi_c, e, box
  out = box + '/' + nm + '.out'
  openw, u, out + '.tmp', /get_lun
  catch, err
  if err ne 0 then begin
    catch, /cancel
    printf, u, 'ERR' + string(9b) + !error_state.msg + ' ' + !error_state.sys_msg
  endif else begin
    if not obj_valid(e) then e = ENVI()
    path_cache, /clear
    resolve_routine, nm
    call_procedure, nm, e, u
    printf, u, 'DONE'
  endelse
  free_lun, u
  file_move, out + '.tmp', out, /overwrite
  file_delete, box + '/' + nm + '.pro'
end

pro atlasgeo_envi_poll_event, ev
  compile_opt idl2
  common atlasgeo_envi_c, e, box
  f = file_search(box + '/dsp_*.pro', count=n)
  if n eq 0 then f = file_search(box + '/req_*.pro', count=n)
  if n gt 0 then atlasgeo_envi_gui, file_basename(f[0], '.pro')
  widget_control, ev.id, timer=0.25
end

pro atlasgeo_envi_loop
  compile_opt idl2
  common atlasgeo_envi_c, e, box
  box = '{box}'
  !path = !path + ';' + box
  e = ENVI()
  base = widget_base(event_pro='atlasgeo_envi_poll_event', map=0)
  widget_control, base, /realize
  openw, r, box + '/ready', /get_lun
  printf, r, 'READY'
  free_lun, r
  widget_control, base, timer=0.25
  xmanager, 'atlasgeo_envi_poll', base, /no_block
end
"""

_START_PRO = """pro atlasgeo_envi_start
  catch, err
  if err ne 0 then begin
    catch, /cancel
    openw, u, '{box}/err_{who}.txt', /get_lun
    printf, u, !error_state.msg
    free_lun, u
    return
  endif
  {entry}
end
"""


class _Session:
    """Un unico proceso de ENVI con ventana (ENVI solo admite una sesion a la vez por licencia),
    atendiendo por una carpeta buzon: pedidos `dsp_*` (mostrar) y `req_*` (calculo)."""

    def __init__(self) -> None:
        self.gui: subprocess.Popen | None = None
        self.box: Path | None = None

    def alive(self) -> bool:
        return self.gui is not None and self.gui.poll() is None

    def _spawn(self, exe: Path, box: Path, who: str, entry: str) -> subprocess.Popen:
        bx = _sq(box)
        (box / f"atlasgeo_envi_start_{who}.pro").write_text(
            "pro atlasgeo_envi_start_%s\n" % who + _START_PRO.split("\n", 1)[1].replace("{box}", bx).replace("{who}", who).replace("{entry}", entry),
            encoding="utf-8",
        )
        cmd = [str(exe), "-e", f"!path=!path+';{bx}' & atlasgeo_envi_start_{who}"]
        kw: dict[str, Any] = {}
        if os.name == "nt":  # consola propia y oculta; la ventana de ENVI es aparte
            si = subprocess.STARTUPINFO()
            si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            si.wShowWindow = 0  # SW_HIDE
            kw = {"startupinfo": si, "creationflags": subprocess.CREATE_NEW_CONSOLE}
        return subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **kw)

    def ensure(self, exe: Path, startup_timeout: float = 240.0) -> str | None:
        """Abre ENVI (ventana + calculador) si no esta abierto. Devuelve un mensaje de error o None."""
        if self.alive():
            return None
        self.stop()
        others = _other_envi_instances()
        if others:
            pids = ", ".join(f"{o['name']} (PID {o['pid']})" for o in others)
            return (f"Ya hay otra instancia de ENVI abierta: {pids}. ENVI solo admite una sesion por licencia: "
                    "cierrala (o usa esa sesion) y vuelve a intentar.")
        box = Path(tempfile.mkdtemp(prefix="atlasgeo_envi_session_"))
        bx = _sq(box)
        (box / "atlasgeo_envi_loop.pro").write_text(_LOOP_PRO.replace("{box}", bx), encoding="utf-8")
        log.info("[envi] abriendo sesion persistente de ENVI")
        self.box = box
        self.gui = self._spawn(exe, box, "gui", "atlasgeo_envi_loop")
        t0 = time.time()
        while time.time() - t0 < startup_timeout:
            if (box / "ready").is_file():
                return None
            errf = box / "err_gui.txt"
            if self.gui.poll() is not None or errf.is_file():
                detail = errf.read_text(errors="replace").strip() if errf.is_file() else ""
                self.stop()
                return f"ENVI se cerro al arrancar (¿licencia o instalacion?). {detail}".strip()
            time.sleep(0.5)
        self.stop()
        return f"ENVI no estuvo listo en {startup_timeout:.0f}s."

    def request(self, pro_name: str, pro_src: str, timeout: float) -> list[str] | str:
        """Envia un procedimiento `pro_name, e, u` y devuelve sus lineas (o un mensaje de error)."""
        assert self.box is not None
        (self.box / f"{pro_name}.tmp").write_text(pro_src, encoding="utf-8")
        os.replace(self.box / f"{pro_name}.tmp", self.box / f"{pro_name}.pro")
        out = self.box / f"{pro_name}.out"
        t0 = time.time()
        while time.time() - t0 < timeout:
            if out.is_file():
                lines = out.read_text(encoding="utf-8", errors="replace").splitlines()
                try:
                    out.unlink()
                except OSError:
                    pass
                return lines
            if not self.alive():
                self.stop()
                return "La sesion de ENVI se cerro durante la tarea."
            time.sleep(0.2)
        self.stop()  # tarea colgada: la sesion se reabre en la proxima llamada
        return f"ENVI excedio el timeout de {timeout:.0f}s; la sesion se reinicio (sube `timeout` si la tarea es pesada)."

    def stop(self) -> None:
        if self.gui is not None and self.gui.poll() is None:
            _kill_tree(self.gui)
        self.gui = None
        if self.box is not None:
            shutil.rmtree(self.box, ignore_errors=True)
            self.box = None


_ENVI_PROCS = ("envi.exe", "envi_idl.exe", "envi_classic.exe")


def _other_envi_instances() -> list[dict[str, Any]]:
    """Procesos de ENVI que NO son los de esta sesion (ENVI solo admite una sesion por licencia)."""
    if os.name != "nt":
        return []
    try:
        out = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, text=True,
                             errors="replace", timeout=15,
                             creationflags=subprocess.CREATE_NO_WINDOW).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    mine = {_SESSION.gui.pid} if _SESSION.gui is not None and _SESSION.gui.poll() is None else set()
    found = []
    for line in out.splitlines():
        parts = [p.strip('"') for p in line.split('","')]
        if len(parts) >= 2 and parts[0].lower() in _ENVI_PROCS and parts[1].isdigit() and int(parts[1]) not in mine:
            found.append({"name": parts[0], "pid": int(parts[1])})
    return found


_SESSION = _Session()
atexit.register(_SESSION.stop)


def _persistent() -> bool:
    return os.getenv("ENVI_PERSISTENT", "1").strip().lower() not in ("0", "false", "no")


def _session_pro(pro_name: str, body: list[str]) -> str:
    lines = [f"pro {pro_name}, e, u", "  compile_opt idl2", "  tab = string(9b)"] + body + ["end"]
    return "\n".join(lines) + "\n"


def _run_body(exe: Path, pro_name: str, body: list[str], timeout: float, gui: bool = False) -> dict[str, Any]:
    """Ejecuta `body` en la sesion persistente (o en un proceso headless si ENVI_PERSISTENT=0)."""
    if not _persistent():
        workdir = Path(tempfile.mkdtemp(prefix="atlasgeo_envi_"))
        out_file = workdir / "result.txt"
        try:
            return _execute_pro(exe, pro_name, _wrap_pro(pro_name, out_file, body), workdir, out_file, timeout)
        finally:
            _cleanup(workdir)
    if gui:  # corre en el hilo de la ventana (rapido: mostrar capas); el calculo va al proceso de trabajo
        pro_name = "dsp_" + pro_name.split("_", 1)[1]
    t0 = time.time()
    with _RUN_LOCK:
        for attempt in (1, 2):
            err = _SESSION.ensure(exe)
            if err:
                return {"error": err}
            res = _SESSION.request(pro_name, _session_pro(pro_name, body), timeout)
            if isinstance(res, str) and "se cerro durante la tarea" in res and attempt == 1:
                log.warning("[envi] la sesion se cerro durante el pedido; se reabre y se reintenta una vez")
                continue
            break
    if isinstance(res, str):
        return {"error": res}
    return {"lines": res, "elapsed_s": round(time.time() - t0, 1), "stderr": ""}


def _parse_lines(lines: list[str]) -> tuple[dict[str, Any], str | None, bool]:
    outputs: dict[str, Any] = {}
    error = None
    done = False
    for line in lines:
        parts = line.split("\t")
        if parts[0] == "ERR":
            error = " ".join(parts[1:]).strip() or "error desconocido de ENVI"
        elif parts[0] == "DONE":
            done = True
        elif parts[0] == "OUT" and len(parts) >= 3:
            name, val = parts[1].lower(), parts[2]
            if len(parts) >= 4:  # raster: ruta + dimensiones
                item: Any = {"path": val, "size_cols_rows_bands": parts[3]}
            else:
                item = _coerce(val)
            if name in outputs:
                outputs[name] = (outputs[name] if isinstance(outputs[name], list) else [outputs[name]]) + [item]
            else:
                outputs[name] = item
    return outputs, error, done


def _coerce(val: str) -> Any:
    if re.fullmatch(r"-?\d+", val):
        return int(val)
    if re.fullmatch(r"-?\d*\.?\d+([eE][-+]?\d+)?", val):
        return float(val)
    if "," in val and all(re.fullmatch(r"-?\d*\.?\d+([eE][-+]?\d+)?", p) for p in val.split(",")):
        return [float(p) for p in val.split(",")]
    return val


# Tareas clave por flujo; si falta una (p. ej. FLAASH) el LLM debe saberlo ANTES de empezar a programar.
_KEY_TASKS = {
    "atmosferica": ["flaash", "quac", "darksubtractioncorrection", "iarreflectancecorrection"],
    "calibracion": ["radiometriccalibration", "calculatequacgainoffset"],
    "relieve": ["topographicmodeling", "topographicfeatures"],
}
_FLOW_HELP = (
    "Correccion atmosferica sin FLAASH: RadiometricCalibration (reflectancia TOA) + DarkSubtractionCorrection (DOS) "
    "o QUAC o IARReflectanceCorrection. FLAASH, si no hay tarea, solo se usa desde la interfaz (envi_open_session) "
    "o con la API clasica; NO escribas cientos de lineas de IDL para emularlo."
)


def _version_from_home(home: Path) -> str | None:
    m = re.search(r"ENVI(\d)(\d+)", home.name, re.IGNORECASE)
    return f"{m.group(1)}.{m.group(2)}" if m else None


def _capabilities(cat: dict[str, dict[str, Any]]) -> dict[str, Any]:
    flows = {flow: {t: (t in cat) for t in tasks} for flow, tasks in _KEY_TASKS.items()}
    notes = []
    if "flaash" not in cat:
        notes.append("FLAASH no tiene ENVITask en esta instalacion. " + _FLOW_HELP)
    return {"tareas_clave": flows, "notas": notes}


def _check_impl() -> dict[str, Any]:
    exe, err = _need_exe()
    if err:
        return {"available": False, **err}
    cat = _catalog(str(exe))
    home = _envi_home(exe)
    return {
        "available": True,
        "envi_version": _version_from_home(home),
        "capabilities": _capabilities(cat),
        "landsat9": "Si ENVI no abre Landsat 9 (versiones anteriores a su lanzamiento), usa prepare_landsat_for_envi(mtl_path): "
                    "crea una copia del _MTL.txt declarada como Landsat 8 sin tocar el original.",
        "envi_home": str(home),
        "runner": str(exe),
        "tasks_in_catalog": len(cat),
        "task_dirs": [str(d) for d in _task_dirs(exe)],
        "session_open": _SESSION.alive(),
        "other_instances": _other_envi_instances(),
        "note": "ENVI se abre una vez (~30 s) y se reutiliza; solo admite una sesion por licencia. "
                "Si falla, revisa la licencia en Harris License Administrator.",
    }


def _search_impl(query: str, limit: int) -> dict[str, Any]:
    exe, err = _need_exe()
    if err:
        return err
    words = [w for w in re.split(r"\W+", query.lower()) if w]
    scored = []
    for task in _catalog(str(exe)).values():
        name, disp = str(task["name"]).lower(), str(task.get("display_name", "")).lower()
        tags = " ".join(map(str, task.get("tags", []))).lower()
        desc = str(task.get("description", "")).lower()
        score = 0
        for w in words:
            score += 5 * (w in name) + 4 * (w in disp) + 3 * (w in tags) + 1 * (w in desc)
        if not words or score:
            scored.append((score, task))
    scored.sort(key=lambda s: (-s[0], str(s[1]["name"])))
    return {
        "total_matches": len(scored),
        "tasks": [
            {
                "task_name": t["name"],
                "display_name": t.get("display_name", ""),
                "tags": t.get("tags", []),
                "description": _short(t.get("description"), 160),
            }
            for _, t in scored[:limit]
        ],
        "next": "get_envi_task_details(task_name) para ver parametros; run_envi_task para ejecutar.",
    }


def _details_impl(task_name: str) -> dict[str, Any]:
    exe, err = _need_exe()
    if err:
        return err
    task = _catalog(str(exe)).get(task_name.strip().lower())
    if task is None:
        return {"error": f"Tarea '{task_name}' no encontrada. Usa search_envi_tasks para buscarla."}
    params = []
    for p in task.get("parameters", []):
        if p.get("hidden"):
            continue
        item: dict[str, Any] = {
            "name": p["name"],
            "type": p["type"],
            "direction": str(p.get("direction", "INPUT")).upper(),
            "required": bool(p.get("required", False)),
            "description": _short(p.get("description"), 200),
        }
        for k in ("default", "min", "max", "choice_list", "uri_param"):
            if k in p:
                item["choices" if k == "choice_list" else k] = p[k]
        params.append(item)
    return {
        "task_name": task["name"],
        "display_name": task.get("display_name", ""),
        "description": _short(task.get("description"), 400),
        "parameters": params,
        "usage": "run_envi_task(task_name, params={NOMBRE: valor}). Rasters/vectores de entrada = ruta de archivo; "
        "salidas raster: fija el parametro *_URI (o deja que output_dir lo asigne).",
    }


def _run_task_impl(task_name: str, params: dict[str, Any] | None, output_dir: str | None, overwrite: bool, timeout: float, show: bool = True) -> dict[str, Any]:
    exe, err = _need_exe()
    if err:
        return err
    task = _catalog(str(exe)).get(task_name.strip().lower())
    if task is None:
        return {"error": f"Tarea '{task_name}' no encontrada. Usa search_envi_tasks."}
    given = {str(k).lower(): v for k, v in (params or {}).items()}
    defs = {str(p["name"]).lower(): p for p in task["parameters"]}

    unknown = sorted(set(given) - set(defs))
    if unknown:
        return {"error": f"Parametros desconocidos: {unknown}. Valida con get_envi_task_details('{task['name']}')."}
    missing = [p["name"] for p in task["parameters"] if p.get("required") and str(p.get("direction", "INPUT")).upper() == "INPUT" and str(p["name"]).lower() not in given and "default" not in p]
    if missing:
        return {"error": f"Faltan parametros requeridos: {missing}."}

    # Entradas: existen los archivos; salidas: no sobrescribir originales (Regla 3.2).
    first_input_dir: Path | None = None
    for key, val in given.items():
        t = _norm_type(defs[key]["type"])
        if t in ("enviraster", "envivector", "envirasterarray"):
            for v in val if isinstance(val, (list, tuple)) else [val]:
                if not Path(str(v)).exists():
                    return {"error": f"No existe la entrada '{key}': {v}"}
                first_input_dir = first_input_dir or Path(str(v)).resolve().parent

    out_root = Path(output_dir) if output_dir else (first_input_dir / "envi_outputs" if first_input_dir else Path(tempfile.gettempdir()) / "atlasgeo_envi")
    uri_params = [p for p in task["parameters"] if _norm_type(p["type"]) in _URI_TYPES and str(p.get("direction", "INPUT")).upper() == "INPUT" and re.search(r"(OUTPUT|OUT_)", str(p["name"]).upper()) and not p.get("hidden")]
    for p in uri_params:
        key = str(p["name"]).lower()
        if key not in given:
            base = f"{task['name']}_{p['name'].lower().replace('output_', '').replace('_uri', '')}"
            cand, n = out_root / f"{base}.dat", 1
            while cand.exists() and _persistent():  # la sesion mantiene abiertas las salidas previas
                n += 1
                cand = out_root / f"{base}_{n}.dat"
            given[key] = str(cand)
        target = Path(str(given[key]))
        if target.exists() and not overwrite:
            return {"error": f"La salida ya existe: {target}. Usa overwrite=true o cambia la ruta."}
        target.parent.mkdir(parents=True, exist_ok=True)

    # Regla 3.2: una salida nunca puede apuntar a un archivo de entrada (ni siquiera con overwrite=true).
    inputs = set()
    for key, val in given.items():
        if _norm_type(defs[key]["type"]) in ("enviraster", "envivector", "envirasterarray", "enviuri", "envivirtualizableuri", "enviuriarray") and key not in {str(p["name"]).lower() for p in uri_params}:
            for v in val if isinstance(val, (list, tuple)) else [val]:
                try:
                    inputs.add(os.path.normcase(str(Path(str(v)).resolve())))
                except (OSError, ValueError):
                    pass
    for p in uri_params:
        try:
            tgt = os.path.normcase(str(Path(str(given[str(p["name"]).lower()])).resolve()))
        except (OSError, ValueError):
            continue
        if tgt in inputs:
            return {"error": f"La salida '{p['name']}' apunta a un archivo de entrada ({given[str(p['name']).lower()]}): "
                             "elige otra ruta (no se sobrescriben los originales)."}

    pro_name = f"req_{uuid.uuid4().hex[:10]}"
    try:
        body = [f"  t = ENVITask({_q(task['name'])})"]
        for key, val in given.items():
            expr = _idl_input(defs[key]["type"], val)
            if expr is None:
                return {"error": f"El tipo '{defs[key]['type']}' del parametro '{defs[key]['name']}' no se puede pasar desde aqui; usa run_idl_code."}
            body.append(f"  t.{defs[key]['name']} = {expr}")
    except ValueError as exc:
        return {"error": f"Parametro no valido: {exc}"}
    body.append("  t.Execute")
    for p in task["parameters"]:
        if str(p.get("direction", "INPUT")).upper() == "OUTPUT":
            body += _idl_output_lines(p["name"], p["type"])
    _CODE_CALLS["n"] = 0   # se uso una tarea nativa: el contador de "programando" vuelve a cero
    log.info(f"[envi] run_envi_task {task['name']} params={list(given)}")
    res = _run_body(exe, pro_name, body, timeout)
    if "error" in res:
        return {"status": "error", **res}
    outputs, error, done = _parse_lines(res["lines"])
    if error or not done:
        log.error(f"[envi] {task['name']} fallo: {error}")
        return {"status": "error", "task_name": task["name"], "error": error or "ENVI termino sin completar la tarea.", "elapsed_s": res["elapsed_s"]}
    result = {"status": "ok", "task_name": task["name"], "outputs": outputs, "elapsed_s": res["elapsed_s"]}
    if show and _persistent():
        rasters = [o["path"] for v in outputs.values() for o in (v if isinstance(v, list) else [v])
                   if isinstance(o, dict) and "size_cols_rows_bands" in o and Path(str(o["path"])).exists()]
        if rasters:
            shown = _display_impl(rasters)
            result["displayed"] = shown.get("status") == "ok"
            if shown.get("error"):
                result["display_error"] = shown["error"]
    return result


_SPACECRAFT_RE = re.compile(r'^(\s*SPACECRAFT_ID\s*=\s*")LANDSAT_9(")', re.MULTILINE | re.IGNORECASE)


def _prepare_landsat_impl(mtl_path: str) -> dict[str, Any]:
    """Copia el _MTL.txt de Landsat 9 declarandolo como Landsat 8 (misma OLI/TIRS) para versiones de ENVI que no
    lo reconocen. La copia queda JUNTO al original (las bandas se resuelven por nombre); el original no se toca."""
    src = Path(mtl_path)
    if not src.is_file():
        return {"error": f"No existe el archivo: {src}"}
    if "MTL" not in src.name.upper():
        return {"error": "Se espera el archivo de metadatos *_MTL.txt de la escena Landsat."}
    text = src.read_text(encoding="utf-8", errors="replace")
    if not re.search(r'SPACECRAFT_ID\s*=\s*"LANDSAT_9"', text, re.IGNORECASE):
        m = re.search(r'SPACECRAFT_ID\s*=\s*"([^"]+)"', text)
        return {"status": "ok", "changed": False, "mtl_path": str(src),
                "note": f"No es Landsat 9 (SPACECRAFT_ID={m.group(1) if m else 'desconocido'}): usa el MTL original."}
    patched = _SPACECRAFT_RE.sub(r"\1LANDSAT_8\2", text)
    dest = src.with_name(src.stem.replace("_MTL", "") + "_L8compat_MTL" + src.suffix)
    dest.write_text(patched, encoding="utf-8", newline="")
    bands = sorted({m.group(1) for m in re.finditer(r'FILE_NAME_BAND_\w+\s*=\s*"([^"]+)"', text)})
    missing = [b for b in bands if not (src.parent / b).exists()]
    out: dict[str, Any] = {
        "status": "ok", "changed": True, "mtl_path": str(dest), "original": str(src),
        "change": 'SPACECRAFT_ID "LANDSAT_9" -> "LANDSAT_8"',
        "next": "Abre con envi: run_envi_task(...) usando mtl_path como entrada raster (o e.OpenRaster).",
    }
    if missing:
        out["warning"] = f"Faltan {len(missing)} banda(s) referenciadas junto al MTL: {missing[:4]}"
    return out


_CODE_CALLS = {"n": 0}
_RASTER_EXT = {".dat", ".tif", ".tiff", ".img", ".jp2"}
_PATH_RE = re.compile(r"[A-Za-z]:[\\/][^\s'\"<>|]+?\.(?:dat|tif|tiff|img|hdr|jp2)", re.IGNORECASE)


def _rasters_from_result(outputs: dict[str, Any], text_lines: list[str]) -> list[str]:
    """Rasters que el codigo produjo (salidas OUT o rutas impresas) y que existen en disco, para mostrarlos al final."""
    cands: list[str] = []
    for v in outputs.values():
        for o in (v if isinstance(v, list) else [v]):
            if isinstance(o, dict) and o.get("path"):
                cands.append(str(o["path"]))
            elif isinstance(o, str):
                cands.append(o)
    for line in text_lines:
        cands += _PATH_RE.findall(line)
    found: list[str] = []
    for c in cands:
        path = Path(c.strip())
        if path.suffix.lower() == ".hdr":      # el header acompana al binario .dat/.img
            for ext in (".dat", ".img", ""):
                alt = path.with_suffix(ext)
                if alt != path and alt.is_file():
                    path = alt
                    break
        if path.suffix.lower() in _RASTER_EXT and path.is_file() and str(path) not in found:
            found.append(str(path))
    return found


def _code_hint(code: str, cat: dict[str, dict[str, Any]]) -> list[str]:
    """Avisos cuando se programa lo que ya existe como tarea (para no reinventarlo en IDL)."""
    hints = []
    used = {m.group(1).lower() for m in re.finditer(r"ENVITask\(\s*['\"](\w+)['\"]", code)}
    known = sorted(t for t in used if t in cat)
    if known:
        hints.append(f"Las tareas {known} existen: run_envi_task(task_name, params) las ejecuta sin escribir IDL.")
    if "flaash" in code.lower() and "flaash" not in cat:
        hints.append("FLAASH no tiene ENVITask en esta instalacion: prueba RadiometricCalibration + DarkSubtractionCorrection/"
                     "QUAC, o la interfaz (envi_open_session). Emularlo en IDL es lento y propenso a errores.")
    _CODE_CALLS["n"] += 1
    if _CODE_CALLS["n"] >= 4:
        hints.append(f"Llevas {_CODE_CALLS['n']} llamadas de codigo IDL: revisa search_envi_tasks / get_envi_task_details; "
                     "probablemente ya hay tarea para lo que sigues programando.")
    return hints


def _run_code_impl(code: str, timeout: float, gui: bool = False, show: bool = True) -> dict[str, Any]:
    exe, err = _need_exe()
    if err:
        return err
    pro_name = f"req_{uuid.uuid4().hex[:10]}"
    body = ["  ; --- codigo del usuario (variables: e = ENVI headless, u = unidad de salida, tab) ---"]
    body += ["  " + l for l in code.splitlines()]
    log.info("[envi] run_idl_code")
    res = _run_body(exe, pro_name, body, timeout, gui=gui)
    if "error" in res:
        return {"status": "error", **res}
    outputs, error, done = _parse_lines(res["lines"])
    text = [l for l in res["lines"] if l.split("\t")[0] not in ("OUT", "DONE", "ERR")]
    try:
        hints = _code_hint(code, _catalog(str(exe)))
    except Exception:  # noqa: BLE001 - un aviso nunca debe romper la ejecucion
        hints = []
    extra = {"hints": hints} if hints else {}
    if error or not done:
        return {"status": "error", "error": error or "El codigo IDL no termino.", "output": text, "elapsed_s": res["elapsed_s"], **extra}
    result = {"status": "ok", "output": text, "outputs": outputs, "elapsed_s": res["elapsed_s"], **extra}
    # Al final, lo producido se carga en la vista de ENVI para que el usuario vea como quedo y continue.
    if show and not gui and _persistent():
        rasters = _rasters_from_result(outputs, text)
        if rasters:
            shown = _display_impl(rasters)
            result["displayed"] = shown.get("status") == "ok"
            result["displayed_paths"] = rasters
            if shown.get("error"):
                result["display_error"] = shown["error"]
    return result


def _display_impl(paths: list[str]) -> dict[str, Any]:
    exe, err = _need_exe()
    if err:
        return err
    missing = [p for p in paths if not Path(p).exists()]
    if missing:
        return {"error": f"No existen: {missing}"}
    body = ["  v = e.GetView()"]
    try:
        for p in paths:
            body += [
                f"  r = e.OpenRaster({_path(p)})",
                "  l = v.CreateLayer(r)",
                "  printf, u, 'OUT'+tab+'shown'+tab+r.URI+tab+strtrim(string(r.NCOLUMNS),2)+'x'+strtrim(string(r.NROWS),2)+'x'+strtrim(string(r.NBANDS),2)",
            ]
    except ValueError as exc:
        return {"error": f"Ruta no valida: {exc}"}
    body.append("  v.Zoom, /full_extent")
    res = _run_body(exe, f"req_{uuid.uuid4().hex[:10]}", body, 300.0, gui=True)
    if "error" in res:
        return {"status": "error", **res}
    outputs, error, done = _parse_lines(res["lines"])
    if error or not done:
        return {"status": "error", "error": error or "ENVI no pudo mostrar el raster."}
    return {"status": "ok", "shown": outputs.get("shown"), "elapsed_s": res["elapsed_s"]}


def _cleanup(workdir: Path) -> None:
    for f in workdir.glob("*"):
        try:
            f.unlink()
        except OSError:
            pass
    try:
        workdir.rmdir()
    except OSError:
        pass


# ---------------------------------------------------------------------------
# Tools MCP
# ---------------------------------------------------------------------------


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
async def envi_check() -> dict[str, Any]:
    """Comprueba que ENVI esta instalado: ruta, ejecutable headless y numero de tareas del catalogo.
    Ejecutala primero. Requiere ENVI_HOME o ENVI_IDL_EXE en .env solo si no se autodetecta."""
    return await asyncio.to_thread(_check_impl)


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
async def search_envi_tasks(query: str, limit: int = 15) -> dict[str, Any]:
    """Busca tareas nativas de ENVI (ENVITask) por nombre, etiqueta o descripcion (ej. "ndvi",
    "clasificacion", "pansharpening", "isodata", "change detection"; en ingles funciona mejor).
    Equivalente a `search_geoprocessing_tools` de QGIS. Usa `task_name` en get_envi_task_details / run_envi_task."""
    return await asyncio.to_thread(_search_impl, query, max(1, min(limit, 50)))


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
async def get_envi_task_details(task_name: str) -> dict[str, Any]:
    """Parametros de una tarea ENVI: nombre, tipo, entrada/salida, requerido, defecto, rango y opciones.
    Equivalente a `get_algorithm_details` de QGIS. Llamala antes de run_envi_task."""
    return await asyncio.to_thread(_details_impl, task_name)


@mcp.tool()
async def run_envi_task(
    task_name: str,
    params: dict[str, Any] | None = None,
    output_dir: str | None = None,
    overwrite: bool = False,
    timeout: float = 900.0,
    show: bool = True,
) -> dict[str, Any]:
    """Ejecuta una tarea nativa de ENVI en modo headless y devuelve sus salidas.

    `params`: {NOMBRE_PARAMETRO: valor}. Rasters/vectores de entrada = ruta de archivo (se abren solos);
    numeros, textos, booleanos y listas van tal cual. Las salidas raster (`*_URI`) se autoasignan dentro de
    `output_dir` (default: carpeta `envi_outputs` junto a la primera entrada) salvo que las indiques; nunca
    se sobrescribe un archivo existente sin `overwrite=true`. Devuelve rutas y tamano (cols x filas x bandas)
    de los rasters generados. Usa la sesion de ENVI ya abierta (solo la primera llamada tarda ~30 s en abrirla) y muestra
    en su vista los rasters generados (`show=false` para no mostrarlos). Se ejecutan de una en una.
    Tipos no soportados (ROI, clasificadores, DAG...) -> usa run_idl_code.
    """
    return await asyncio.to_thread(_run_task_impl, task_name, params, output_dir, overwrite, timeout, show)


@mcp.tool()
async def prepare_landsat_for_envi(mtl_path: str) -> dict[str, Any]:
    """Prepara una escena Landsat 9 para ENVI que no la reconoce: crea junto al original una copia del *_MTL.txt
    declarada como Landsat 8 (SPACECRAFT_ID) y devuelve su ruta. No modifica el original. Usala cuando ENVI falle
    al abrir un Landsat 9 (LC09_*). Para Landsat 8 y otros sensores devuelve el MTL tal cual."""
    return await asyncio.to_thread(_prepare_landsat_impl, mtl_path)


@mcp.tool(annotations=ToolAnnotations(destructiveHint=True))
async def run_idl_code(code: str, timeout: float = 900.0, gui: bool = False, show: bool = True) -> dict[str, Any]:
    """ÚLTIMO RECURSO: antes usa search_envi_tasks / get_envi_task_details / run_envi_task (hay ~240 tareas).
    Ejecuta codigo IDL/ENVI arbitrario para lo que no cubre una ENVITask (ROIs, clasificadores, API
    de objetos, rutinas clasicas). El codigo corre dentro de un procedimiento con `e` (ENVI headless) y
    `u` (unidad de salida) ya definidos: escribe resultados con `printf, u, 'texto'`; `print` NO se
    captura. Ej.: `r = e.OpenRaster('C:/img.dat') & printf, u, r.NBANDS`. Devuelve las lineas escritas.
    El codigo corre en un proceso de calculo (la ventana de ENVI no se congela); `e` ahi es headless y no
    tiene vista. Usa `gui=true` solo para tocar la vista/ventana (CreateLayer, Zoom): corre en el hilo de la
    ventana y la bloquea mientras dura, asi que debe ser codigo corto.
    Al terminar, los rasters que el codigo produjo (rutas en salidas o impresas con printf) se cargan solos en
    la vista de ENVI (`show=false` para no mostrarlos): imprime la ruta de cada salida con printf.
    No sobrescribas datos originales (escribe en una carpeta de salida)."""
    return await asyncio.to_thread(_run_code_impl, code, timeout, gui, show)


@mcp.tool()
async def envi_display(paths: list[str]) -> dict[str, Any]:
    """Abre uno o varios rasters (rutas) y los muestra como capas en la vista de la sesion de ENVI abierta."""
    return await asyncio.to_thread(_display_impl, paths)


@mcp.tool()
async def envi_open_session() -> dict[str, Any]:
    """Abre la sesion de ENVI (ventana visible) si no esta abierta. Se abre una sola vez y se reutiliza
    en todas las tareas; llamarla de nuevo no abre otra."""

    def _open() -> dict[str, Any]:
        exe, err = _need_exe()
        if err:
            return err
        with _RUN_LOCK:
            was = _SESSION.alive()
            e = _SESSION.ensure(exe)
        if e:
            return {"error": e}
        # Comprobacion real: el proceso puede estar vivo con la ventana cerrada (objeto ENVI invalido);
        # el bucle lo recrea antes de ejecutar, asi que esta llamada tambien lo repara.
        probe = _run_body(exe, f"req_{uuid.uuid4().hex[:10]}",
                          ["  printf, u, 'OUT'+tab+'valid'+tab+strtrim(string(fix(obj_valid(e))),2)"], 120.0, gui=True)
        if "error" in probe:
            return {"status": "error", **probe}
        outs, err, done = _parse_lines(probe["lines"])
        valid = str(outs.get("valid", "0")) == "1"
        if err or not done or not valid:
            return {"status": "error", "error": err or "ENVI esta abierto pero su objeto no es valido; "
                    "usa envi_close_session y vuelve a abrir."}
        return {"status": "ok", "already_open": was, "envi_valid": True}

    return await asyncio.to_thread(_open)


@mcp.tool(annotations=ToolAnnotations(destructiveHint=True))
async def envi_close_session() -> dict[str, Any]:
    """Cierra la sesion de ENVI. Usala solo cuando el usuario lo pida: se pierde lo mostrado en la vista."""

    def _close() -> dict[str, Any]:
        with _RUN_LOCK:
            was = _SESSION.alive()
            _SESSION.stop()
        return {"status": "ok", "was_open": was}

    return await asyncio.to_thread(_close)


if __name__ == "__main__":
    mcp.run(transport="stdio")
