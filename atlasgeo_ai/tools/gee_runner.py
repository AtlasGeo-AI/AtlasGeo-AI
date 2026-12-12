# ==============================================================================
# SCRIPT_ID: gee_runner
# DESCRIPTION: Ejecuta el codigo de Earth Engine escrito por el LLM: JavaScript del Code Editor en un subproceso
#   Node + @google/earthengine, con un adaptador de Map/print/Export/ui, require de modulos del repositorio del
#   Code Editor y un token de acceso. El calculo ocurre en los servidores de Google.
# INPUTS: {"code": "str JavaScript", "aoi_geojson": "dict|None", "output_dir": "str"}
# OUTPUTS: {"dict": "stdout, task_ids, archivos escritos, EXPORT serializado o error"}
# DEPENDENCIES: [node, @google/earthengine]
# EPSG_TARGET: EPSG:4326
# ==============================================================================
"""Ejecutor del codigo GEE del LLM: JavaScript del Code Editor con Node."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Any

DEFAULT_TIMEOUT_S = 600.0
MAX_TIMEOUT_S = 1800.0
MAX_OUTPUT_CHARS = 20000


def clamp_timeout(value: Any) -> float:
    try:
        t = float(value)
    except (TypeError, ValueError):
        return DEFAULT_TIMEOUT_S
    return min(max(t, 5.0), MAX_TIMEOUT_S) if t == t else DEFAULT_TIMEOUT_S


def node_dir() -> Path:
    from atlasgeo_ai.paths import gee_node_dir

    return gee_node_dir()


def node_ready() -> tuple[bool, str]:
    """(listo, mensaje). Requiere Node y `@google/earthengine` en ~/.atlasgeo/binarios/gee_node."""
    import shutil

    if not shutil.which("node"):
        return False, "Falta Node.js (https://nodejs.org): el codigo de Earth Engine (JavaScript) lo necesita."
    pkg = node_dir() / "node_modules" / "@google" / "earthengine"
    if not pkg.exists():
        d = node_dir()
        return False, (
            f"Falta el cliente JS oficial de Earth Engine. Instalalo una vez: "
            f'`npm install --prefix "{d}" @google/earthengine` (o `atlasgeo gee install-js`).'
        )
    return True, ""


def js_status() -> dict[str, Any]:
    """Estado del cliente JS para el asistente, el CLI y la WebUI."""
    import shutil

    has_node = bool(shutil.which("node"))
    has_npm = bool(shutil.which("npm"))
    ok, msg = node_ready()
    return {"node": has_node, "npm": has_npm, "installed": ok, "message": msg}


# Version fija del cliente JS (probada) y sin scripts de instalacion: npm no ejecuta codigo de terceros al instalar.
EE_JS_PACKAGE = "@google/earthengine"
EE_JS_VERSION = "1.7.55"


def install_js_client(timeout: float = 300.0) -> dict[str, Any]:
    """Instala `@google/earthengine` en ~/.atlasgeo/binarios/gee_node (una sola vez; descarga de npm)."""
    import shutil

    st = js_status()
    if st["installed"]:
        return {"ok": True, "message": "El cliente JS de Earth Engine ya esta instalado."}
    npm = shutil.which("npm")
    if not st["node"] or not npm:
        return {"error": "Falta Node.js/npm (https://nodejs.org). Instalalo y repite."}
    d = node_dir()
    d.mkdir(parents=True, exist_ok=True)
    try:
        proc = subprocess.run(  # noqa: S603 - argv fijo, sin shell
            [npm, "install", "--prefix", str(d), "--no-audit", "--no-fund", "--ignore-scripts",
             f"{EE_JS_PACKAGE}@{EE_JS_VERSION}"],
            capture_output=True, text=True, timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return {"error": f"npm tardo mas de {int(timeout)} s; reintenta."}
    except OSError as e:
        return {"error": f"No se pudo ejecutar npm: {e}"}
    if proc.returncode != 0 or not js_status()["installed"]:
        return {"error": ("npm fallo: " + (proc.stderr or proc.stdout or "sin mensaje"))[-600:]}
    return {"ok": True, "message": "Cliente JS de Earth Engine instalado."}


_JS_RUNNER = r"""
'use strict';
const ee = require('@google/earthengine');
// La entrada llega por stdin como JSON (no por variables de entorno: en Windows el entorno tiene un tope de ~32 KB
// y un script largo, un AOI detallado o varios modulos lo superaban).
const INPUT = JSON.parse(require('fs').readFileSync(0, 'utf8') || '{}');
const code = INPUT.code || '';
const project = INPUT.project || null;
const token = INPUT.access_token || '';
const aoiJson = INPUT.aoi ? JSON.stringify(INPUT.aoi) : '';
const outDir = INPUT.output_dir || '';
const PARAMS = INPUT.params || {};
const MODULES = INPUT.modules || {};
const logs = []; const pending = []; const taskIds = []; const evalErrors = []; let failed = null;

function fmt(v) {
  if (v && typeof v.evaluate === 'function') {
    pending.push(new Promise((res) => v.evaluate((val, err) => {
      if (err) evalErrors.push(String(err));
      logs.push(err ? 'ERROR evaluando: ' + err : JSON.stringify(val)); res();
    })));
    return '(evaluando en Google...)';
  }
  try { return typeof v === 'string' ? v : JSON.stringify(v); } catch (e) { return String(v); }
}
const print = (...a) => { logs.push(a.map(fmt).join(' ')); };

const noop = () => stub;
const stub = new Proxy(function () {}, { get: (t, p) => (p === 'then' ? undefined : stub), apply: () => stub });
// Map.addLayer no dibuja nada, pero guarda la simbologia de cada capa: la vista previa de un resultado de EXPORT
// la usa para verse igual que en el Code Editor.
const layers = [];
const VIS_KEYS = ['bands', 'min', 'max', 'palette', 'gamma'];
function plainVis(vis) {
  const out = {};
  VIS_KEYS.forEach((k) => {
    const v = vis && vis[k];
    if (typeof v === 'number' || typeof v === 'string') out[k] = v;
    else if (Array.isArray(v) && v.every((x) => typeof x === 'number' || typeof x === 'string')) out[k] = v;
  });
  return out;
}
const MapShim = new Proxy({}, { get: (t, p) => {
  if (p === 'getCenter') return () => ee.Geometry.Point([0, 0]);
  if (p === 'addLayer') return (obj, vis, name) => { layers.push({ obj: obj, vis: plainVis(vis), name: String(name || '') }); return stub; };
  return noop;
} });
// Simbologia de un resultado: la capa que pinta ese mismo objeto o, si no, la que se llama como su clave de EXPORT.
function visFor(value, key) {
  const same = layers.filter((l) => l.obj === value);
  const named = layers.filter((l) => key && l.name.toLowerCase() === key.toLowerCase());
  const hit = (same.length ? same : named).slice(-1)[0];
  return hit && Object.keys(hit.vis).length ? hit.vis : null;
}

function wrapExport(group) {
  return new Proxy({}, { get: (t, kind) => (cfg) => {
    const fn = ee.batch.Export[group][kind];
    if (!fn) throw new Error('Export.' + group + '.' + String(kind) + ' no existe');
    const task = fn(cfg);
    pending.push(new Promise((res) => task.start(() => { if (task.id) taskIds.push(String(task.id)); res(); },
      (e) => { logs.push('ERROR al iniciar la tarea: ' + e); res(); })));
    return task;
  } });
}
const ExportShim = { image: wrapExport('image'), table: wrapExport('table'), map: wrapExport('map'), video: wrapExport('video') };

// require('users/<u>/<repo>:<ruta>') como en el Code Editor: AtlasGeo manda el codigo de cada modulo que usa el script
// (atlasgeo/lib desde AtlasGeo, los demas desde el repositorio). Cada modulo se evalua una vez y comparte `ee`.
const loaded = {};
function requireModule(path) {
  if (Object.prototype.hasOwnProperty.call(loaded, path)) return loaded[path];
  if (!Object.prototype.hasOwnProperty.call(MODULES, path)) throw new Error("No encuentro el modulo '" + path + "'.");
  const exports = {}; loaded[path] = exports;
  new Function('ee', 'exports', 'require', 'Map', 'print', 'Export', 'ui', 'Chart', MODULES[path])(
    ee, exports, requireModule, MapShim, print, ExportShim, stub, stub);
  return exports;
}

// EXPORT del script (si AtlasGeo debe exportarlo): viaja como el grafo serializado de Earth Engine, no como pixeles.
// Un objeto plano {nombre: resultado} exporta cada entrada como su propio archivo.
let exportObject = null;
const exportVis = {};
function packExport(value) {
  if (value === undefined || value === null) return null;
  if (Object.getPrototypeOf(value) === Object.prototype) {
    const items = {};
    Object.keys(value).forEach((key) => { items[key] = packOne(value[key], key); });
    return { kind: 'dict', items: items };
  }
  return packOne(value, '');
}
function packOne(value, key) {
  const where = key ? 'EXPORT.' + key : 'EXPORT';
  let kind = null;
  if (value instanceof ee.Image) kind = 'image';
  else if (value instanceof ee.FeatureCollection) kind = 'table';
  else if (value instanceof ee.Feature) { kind = 'table'; value = ee.FeatureCollection([value]); }
  else if (value instanceof ee.Geometry) { kind = 'table'; value = ee.FeatureCollection([ee.Feature(value)]); }
  else throw new Error(where + ' debe ser un ee.Image, ee.FeatureCollection, ee.Feature o ee.Geometry.');
  const vis = kind === 'image' ? visFor(value, key) : null;
  if (vis) exportVis[key] = vis;
  return { kind: kind, json: ee.Serializer.toJSON(value) };
}

function run() {
  let AOI = null;
  if (aoiJson) { AOI = ee.Geometry(JSON.parse(aoiJson), null, false); }
  const body = code + "\n;return (typeof EXPORT !== 'undefined') ? EXPORT : undefined;";
  const fn = new Function('ee', 'Map', 'print', 'Export', 'ui', 'Chart', 'AOI', 'OUTPUT_DIR', 'PARAMS', 'require', body);
  const value = fn(ee, MapShim, print, ExportShim, stub, stub, AOI, outDir, PARAMS, requireModule);
  if (INPUT.capture_export) exportObject = packExport(value);
}

function finish() {
  Promise.allSettled(pending).then(() => {
    process.stdout.write(JSON.stringify({ stdout: logs.join('\n'), task_ids: taskIds, error: failed,
                                          eval_errors: evalErrors, export_object: exportObject, export_vis: exportVis }));
    process.exit(failed ? 1 : 0);
  });
}

function start() {
  try { run(); } catch (e) { failed = String(e && e.stack ? e.stack : e).slice(0, 2500); }
  finish();
}

ee.data.setAuthToken(null, 'Bearer', token, 3600, [], () => {
  ee.initialize(null, null, start, (e) => { failed = 'No se pudo inicializar Earth Engine: ' + e; finish(); }, null, project);
}, false);
"""


# Variables del sistema que Node necesita; nada mas del entorno del gateway llega al proceso.
_NODE_ENV_KEYS = {"PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "USERPROFILE", "HOME", "APPDATA", "LOCALAPPDATA"}


def run_js(
    code: str,
    *,
    access_token: str,
    project: str,
    timeout: float,
    aoi_geojson: dict[str, Any] | None = None,
    output_dir: str = "",
    params: dict[str, Any] | None = None,
    modules: dict[str, str] | None = None,
    capture_export: bool = False,
) -> dict[str, Any]:
    """Ejecuta JS del Code Editor con Node + @google/earthengine (calculo en Google). `modules`: codigo de cada modulo
    que el script importa con require('users/<u>/<repo>:<ruta>') ({ruta: codigo}).
    `capture_export`: devuelve en `export_object` lo que el script dejo en EXPORT, serializado ({kind, json}), y en
    `export_vis` la simbologia de su Map.addLayer ({clave de EXPORT ('' si es uno solo): {min, max, palette...}})."""
    ok, msg = node_ready()
    if not ok:
        return {"error": msg}
    if not access_token:
        return {"error": "No hay token de acceso de Earth Engine (inicia sesion con Google en la WebUI)."}
    env = {k: v for k, v in os.environ.items() if k.upper() in _NODE_ENV_KEYS}
    env["NODE_PATH"] = str(node_dir() / "node_modules")
    payload = {"code": code, "project": project, "access_token": access_token, "aoi": aoi_geojson or None,
               "output_dir": output_dir, "params": params or {}, "modules": modules or {},
               "capture_export": bool(capture_export)}
    try:
        proc = subprocess.run(  # noqa: S603 - argv fijo; el codigo y el token van por stdin, nunca por la shell
            ["node", "-e", _JS_RUNNER],
            input=json.dumps(payload),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=timeout,
            cwd=str(node_dir()),
        )
    except subprocess.TimeoutExpired:
        return {"error": f"Tiempo agotado ({int(timeout)} s) ejecutando el JS.", "timeout": True}
    except OSError as exc:
        return {"error": f"No se pudo ejecutar Node.js: {exc}"}
    raw = (proc.stdout or "").strip()
    try:
        data = json.loads(raw) if raw else {}
    except json.JSONDecodeError:
        data = {"stdout": raw[-MAX_OUTPUT_CHARS:]}
    if proc.returncode != 0 and not data.get("error"):
        data["error"] = (proc.stderr or "node fallo sin mensaje")[-2000:]
    if not data.get("error"):
        data.pop("error", None)
    if not data.get("eval_errors"):
        data.pop("eval_errors", None)
    for key in ("export_object", "export_vis"):
        if not data.get(key):
            data.pop(key, None)
    data["stdout"] = str(data.get("stdout", ""))[-MAX_OUTPUT_CHARS:]
    return data
