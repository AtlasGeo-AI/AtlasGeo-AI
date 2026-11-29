# ==============================================================================
# SCRIPT_ID: gee_runner
# DESCRIPTION: Ejecuta codigo de Earth Engine escrito por el LLM (Python con `earthengine-api` o
#   JavaScript del Code Editor via Node + @google/earthengine). El calculo ocurre en los servidores
#   de Google: aqui solo se arma el grafo y se piden resultados. Python corre en el proceso del
#   servidor GEE (ee ya inicializado) con inspeccion AST, imports de lista blanca y timeout.
#   JS corre en un subproceso Node con un adaptador de Map/print/Export/ui y un token de acceso.
# INPUTS: {"code": "str", "lang": "py|js", "aoi_geojson": "dict|None", "output_dir": "str"}
# OUTPUTS: {"dict": "stdout, valor de `result`, task_ids, archivos escritos o error"}
# DEPENDENCIES: [earthengine-api, node (solo JS), @google/earthengine (solo JS)]
# EPSG_TARGET: EPSG:4326
# ==============================================================================
"""Ejecutor de codigo GEE del LLM (Python y JavaScript)."""

from __future__ import annotations

import builtins
import json
import os
import subprocess
import threading
from pathlib import Path
from typing import Any, Callable

from atlasgeo_ai.executor import ast_inspector

DEFAULT_TIMEOUT_S = 600.0
MAX_TIMEOUT_S = 1800.0
MAX_OUTPUT_CHARS = 20000

# Imports permitidos al codigo Python del LLM (todo lo demas se rechaza en tiempo de ejecucion).
ALLOWED_IMPORTS = frozenset(
    {
        "ee", "math", "json", "re", "time", "datetime", "collections", "itertools", "functools",
        "statistics", "typing", "numpy", "pandas", "calendar", "string", "decimal", "fractions",
    }
)

_RUN_LOCK = threading.Lock()  # el parche de Task.start y el stdout capturado son por-ejecucion


def clamp_timeout(value: Any) -> float:
    try:
        t = float(value)
    except (TypeError, ValueError):
        return DEFAULT_TIMEOUT_S
    return min(max(t, 5.0), MAX_TIMEOUT_S) if t == t else DEFAULT_TIMEOUT_S


def node_dir() -> Path:
    from atlasgeo_ai.paths import user_home

    return Path(user_home()) / "gee_node"


def node_ready() -> tuple[bool, str]:
    """(listo, mensaje). Requiere Node y `@google/earthengine` en ~/.atlasgeo/gee_node."""
    import shutil

    if not shutil.which("node"):
        return False, "Falta Node.js (https://nodejs.org). Sin Node, el codigo JS no se puede ejecutar: usa lang='py'."
    pkg = node_dir() / "node_modules" / "@google" / "earthengine"
    if not pkg.exists():
        d = node_dir()
        return False, (
            f"Falta el cliente JS oficial de Earth Engine. Instalalo una vez: "
            f'`npm install --prefix "{d}" @google/earthengine` (o usa lang=\'py\').'
        )
    return True, ""


def js_status() -> dict[str, Any]:
    """Estado del cliente JS para el asistente, el CLI y la WebUI."""
    import shutil

    has_node = bool(shutil.which("node"))
    has_npm = bool(shutil.which("npm"))
    ok, msg = node_ready()
    return {"node": has_node, "npm": has_npm, "installed": ok, "message": msg}


def install_js_client(timeout: float = 300.0) -> dict[str, Any]:
    """Instala `@google/earthengine` en ~/.atlasgeo/gee_node (una sola vez; descarga de npm)."""
    import shutil

    st = js_status()
    if st["installed"]:
        return {"ok": True, "message": "El cliente JS de Earth Engine ya esta instalado."}
    npm = shutil.which("npm")
    if not st["node"] or not npm:
        return {"error": "Falta Node.js/npm (https://nodejs.org). Instalalo y repite; mientras tanto usa lang='py'."}
    d = node_dir()
    d.mkdir(parents=True, exist_ok=True)
    try:
        proc = subprocess.run(  # noqa: S603 - argv fijo, sin shell
            [npm, "install", "--prefix", str(d), "--no-audit", "--no-fund", "@google/earthengine"],
            capture_output=True, text=True, timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return {"error": f"npm tardo mas de {int(timeout)} s; reintenta."}
    except OSError as e:
        return {"error": f"No se pudo ejecutar npm: {e}"}
    if proc.returncode != 0 or not js_status()["installed"]:
        return {"error": ("npm fallo: " + (proc.stderr or proc.stdout or "sin mensaje"))[-600:]}
    return {"ok": True, "message": "Cliente JS de Earth Engine instalado."}


def check_python(code: str) -> list[str]:
    """Hallazgos de seguridad del AST (barrera de mejor esfuerzo, igual que el sandbox)."""
    return [v.message for v in ast_inspector.inspect(code)]


def _limited_import() -> Callable[..., Any]:
    real = builtins.__import__

    def guarded(name: str, globals_: Any = None, locals_: Any = None, fromlist: Any = (), level: int = 0) -> Any:
        root = name.split(".")[0]
        if level == 0 and root not in ALLOWED_IMPORTS:
            raise ImportError(
                f"import '{root}' no permitido en gee_run_code. Permitidos: {', '.join(sorted(ALLOWED_IMPORTS))}."
            )
        return real(name, globals_, locals_, fromlist, level)

    return guarded


def run_python(
    ee: Any,
    code: str,
    *,
    timeout: float,
    namespace: dict[str, Any] | None = None,
    capture: tuple[str, ...] = (),
) -> dict[str, Any]:
    """Ejecuta `code` con `ee` listo. `namespace` aporta AOI, OUTPUT_DIR y helpers. El script puede
    dejar un valor en la variable `result` (se serializa). Devuelve stdout, result, task_ids o error.
    `capture`: variables que se devuelven tal cual (objetos de Earth Engine) en `captured`."""
    problems = check_python(code)
    if problems:
        return {"error": "El inspector AST bloqueo el codigo: " + "; ".join(problems)}

    out: list[str] = []

    def _print(*args: Any, **kw: Any) -> None:
        sep = kw.get("sep", " ")
        out.append(sep.join(str(a) for a in args))

    safe_builtins = {k: getattr(builtins, k) for k in dir(builtins) if k not in {"open", "input", "breakpoint", "exec", "eval", "compile", "exit", "quit", "help", "__loader__"}}
    safe_builtins["print"] = _print
    safe_builtins["__import__"] = _limited_import()
    ns: dict[str, Any] = {"__builtins__": safe_builtins, "__name__": "gee_run_code", "ee": ee, "print": _print}
    ns.update(namespace or {})

    task_ids: list[str] = []
    box: dict[str, Any] = {}

    def target() -> None:
        try:
            exec(compile(code, "<gee_run_code>", "exec"), ns)  # noqa: S102 - codigo ya inspeccionado por AST
            box["done"] = True
        except BaseException as exc:  # noqa: BLE001
            import traceback

            box["error"] = f"{type(exc).__name__}: {exc}"
            box["traceback"] = traceback.format_exc()[-2500:]

    with _RUN_LOCK:
        Task = getattr(getattr(ee, "batch", None), "Task", None)
        orig_start = getattr(Task, "start", None)

        def _start(self: Any, *a: Any, **kw: Any) -> Any:
            res = orig_start(self, *a, **kw)  # type: ignore[misc]
            tid = getattr(self, "id", None)
            if tid:
                task_ids.append(str(tid))
            return res

        if Task is not None and orig_start is not None:
            Task.start = _start
        try:
            th = threading.Thread(target=target, name="gee_run_code", daemon=True)
            th.start()
            th.join(timeout)
        finally:
            if Task is not None and orig_start is not None:
                Task.start = orig_start

    text = "\n".join(out)
    res: dict[str, Any] = {"stdout": text[-MAX_OUTPUT_CHARS:], "task_ids": task_ids}
    if th.is_alive():
        res["error"] = (
            f"Tiempo agotado ({int(timeout)} s). El calculo en Google puede seguir; "
            "si exportas, usa Export (tarea asincrona) en vez de getInfo/descarga directa."
        )
        res["timeout"] = True
        return res
    if "error" in box:
        res["error"] = box["error"]
        res["traceback"] = box.get("traceback", "")
        return res
    if capture:
        res["captured"] = {name: ns[name] for name in capture if name in ns}
    val = ns.get("result")
    if val is not None:
        try:
            res["result"] = json.loads(json.dumps(val, default=str))
        except Exception:  # noqa: BLE001
            res["result"] = str(val)
    return res


# ------------------------------------------------------------------------------ JavaScript

_JS_RUNNER = r"""
'use strict';
const ee = require('@google/earthengine');
const code = process.env.GEE_JS_CODE || '';
const project = process.env.GEE_PROJECT || null;
const token = process.env.GEE_ACCESS_TOKEN || '';
const aoiJson = process.env.GEE_AOI_JSON || '';
const outDir = process.env.GEE_OUTPUT_DIR || '';
const PARAMS = JSON.parse(process.env.GEE_PARAMS_JSON || '{}');
const CARDS = JSON.parse(process.env.GEE_CARDS_JSON || '{}');
const INDEX_EXPR = JSON.parse(process.env.GEE_INDEX_EXPR_JSON || '{}');
const EXPORT_CFG = JSON.parse(process.env.GEE_EXPORT_JSON || '{}');
const logs = []; const pending = []; const taskIds = []; const warnings = []; let failed = null;

// gee.*: mismas operaciones que el helper de Python, a partir de la ficha del catalogo que manda AtlasGeo.
function card(id) {
  const c = CARDS[id];
  if (!c) throw new Error("No tengo la ficha de '" + id + "': escribe el id de la coleccion como texto en el codigo o pasalo en PARAMS.");
  return c;
}
function cloudBad(img, rule) {
  const qa = img.select(rule.band); let bad = ee.Image.constant(0);
  if (rule.kind === 'classes') { rule.classes.forEach((c) => { bad = bad.or(qa.eq(c.value)); }); return bad; }
  rule.parts.forEach((p) => {
    const field = qa.rightShift(p.first_bit).bitwiseAnd((1 << p.bit_count) - 1);
    p.bad.forEach((v) => { bad = bad.or(field.eq(v)); });
  });
  return bad;
}
function scaleBands(img, names, gains, offsets, renamed) {
  if (!names.length) return img;
  const scaled = img.select(names).multiply(ee.Image.constant(gains)).add(ee.Image.constant(offsets)).rename(renamed);
  return img.addBands(scaled, null, true);
}
const CLOUD_METHODS = ['auto', 'qa', 'cloudscore'];
function cloudMethod(c, method) {
  const m = String(method || 'auto').toLowerCase();
  if (!CLOUD_METHODS.includes(m)) throw new Error('method debe ser uno de ' + CLOUD_METHODS.join(', '));
  if (m === 'auto') return c.cloud_method_default || null;
  if (!c.cloud_methods.includes(m)) throw new Error("El metodo '" + m + "' no esta disponible para " + c.id + '; disponibles: ' + (c.cloud_methods.join(', ') || 'ninguno'));
  return m;
}
function maskWith(img, c, method, threshold) {
  const m = cloudMethod(c, method);
  if (m === 'qa') return img.updateMask(cloudBad(img, c.cloud_mask).not());
  if (m === 'cloudscore') {
    const cs = c.cloud_score; const limit = threshold == null ? cs.clear_threshold : threshold;
    return img.updateMask(img.linkCollection(ee.ImageCollection(cs.collection), [cs.band]).select(cs.band).gte(limit));
  }
  const msg = c.id + ' no tiene banda de calidad de nubes: la imagen se uso SIN enmascarar.';
  if (c.optical && !warnings.includes(msg)) warnings.push(msg);
  return img;
}
function exportTo(obj, name, o) {
  o = o || {};
  const dest = String(o.destination || 'drive').toLowerCase();
  if (dest === 'auto' || dest === 'local') throw new Error('En JavaScript no hay descarga directa al workspace: usa destination drive, gcs o asset (o escribe el script en Python).');
  if (!['drive', 'gcs', 'asset'].includes(dest)) throw new Error('destination debe ser drive, gcs o asset.');
  if (!name) throw new Error('Indica el nombre de la exportacion.');
  let kind = null;
  if (obj instanceof ee.Image) kind = 'image';
  else if (obj instanceof ee.FeatureCollection) kind = 'table';
  else if (obj instanceof ee.Feature) { kind = 'table'; obj = ee.FeatureCollection([obj]); }
  else if (obj instanceof ee.Geometry) { kind = 'table'; obj = ee.FeatureCollection([ee.Feature(obj)]); }
  else throw new Error('Exporta un ee.Image, ee.FeatureCollection, ee.Feature o ee.Geometry (una coleccion de imagenes, reducela antes).');
  const cfg = { description: name };
  if (kind === 'image') {
    const region = o.region || AOI_GEOM;
    if (!region) throw new Error('Falta la region: pasa {region: ...} o define el AOI de la sesion.');
    if (!(o.scale > 0)) throw new Error('Indica {scale: <metros>}.');
    const crs = o.crs === 'workspace' ? EXPORT_CFG.workspace_crs : (o.crs || 'EPSG:4326');
    if (!crs) throw new Error("crs 'workspace' necesita el AOI de la sesion.");
    Object.assign(cfg, { region: region, scale: o.scale, crs: crs, maxPixels: EXPORT_CFG.max_pixels });
  }
  if (dest === 'asset') {
    const raw = o.asset_id || name;
    cfg.assetId = /^(projects|users)\//.test(raw) ? raw : 'projects/' + EXPORT_CFG.project + '/assets/' + raw;
    if (kind === 'image') { cfg.image = obj; return ExportShim.image.toAsset(cfg); }
    cfg.collection = obj; return ExportShim.table.toAsset(cfg);
  }
  const fmt = String(o.format || EXPORT_CFG.default_format[kind]).toLowerCase();
  const table = EXPORT_CFG[kind][fmt];
  if (!table || !table[dest]) throw new Error("Formato '" + fmt + "' no disponible hacia " + dest + ' para ' + kind + '. Validos: ' + Object.keys(EXPORT_CFG[kind]).join(', '));
  cfg.fileNamePrefix = name; cfg.fileFormat = table[dest];
  if (dest === 'drive') cfg.folder = o.drive_folder || EXPORT_CFG.folder;
  else { if (!o.bucket) throw new Error('Indica {bucket: ...} para Cloud Storage.'); cfg.bucket = o.bucket; }
  const group = kind === 'image' ? ExportShim.image : ExportShim.table;
  if (kind === 'image') {
    cfg.image = obj.toFloat().unmask(EXPORT_CFG.nodata, false);
    if (fmt !== 'tfrecord') cfg.formatOptions = Object.assign({ noData: EXPORT_CFG.nodata }, fmt === 'cog' ? { cloudOptimized: true } : {});
  } else cfg.collection = obj;
  return dest === 'drive' ? group.toDrive(cfg) : group.toCloudStorage(cfg);
}
const geeHelpers = {
  card: card,
  export: exportTo,
  mask_clouds: (img, id, method, threshold) => maskWith(img, card(id), method, threshold),
  add_roles: (img, id) => {
    const c = card(id); const roles = Object.keys(c.roles); const real = roles.map((r) => c.roles[r]);
    return scaleBands(img, real, real.map((b) => c.role_scale[b][0]), real.map((b) => c.role_scale[b][1]), roles);
  },
  to_reflectance: (img, id) => {
    const b = card(id).bands; const names = b.map((x) => x.name);
    return scaleBands(img, names, b.map((x) => x.scale ?? 1), b.map((x) => x.offset ?? 0), names);
  },
  index: (img, name) => {
    const expr = INDEX_EXPR[name];
    if (!expr) throw new Error("Indice '" + name + "' no soportado. Disponibles: " + Object.keys(INDEX_EXPR).join(', '));
    return (new Function('img', 'return ' + expr))(img);
  },
  collection: (id, o) => {
    o = o || {}; const c = card(id); const region = o.region || AOI_GEOM;
    let col = c.type === 'image' ? ee.ImageCollection([ee.Image(id)]) : ee.ImageCollection(id);
    if (c.type !== 'image') {
      if (region) col = col.filterBounds(region);
      if (o.date_start && o.date_end) col = col.filterDate(o.date_start, o.date_end);
      if (o.max_cloud != null && c.cloud_property && !o.scene_ids) col = col.filter(ee.Filter.lt(c.cloud_property, o.max_cloud));
      if (o.scene_ids) col = col.filter(ee.Filter.inList('system:index', o.scene_ids));
    }
    const masked = o.mask_clouds !== false;
    if (masked) cloudMethod(c, o.cloud_method);
    return col.map((im) => geeHelpers.add_roles(masked ? maskWith(ee.Image(im), c, o.cloud_method, o.clear_threshold) : ee.Image(im), id));
  },
};
// `gee` solo tiene los helpers: un nombre desconocido (p. ej. gee.Image, confusion con `ee`) explica cual usar.
const gee = new Proxy(geeHelpers, { get: (t, p) => {
  if (p in t || typeof p === 'symbol') return t[p];
  throw new Error('gee.' + String(p) + ' no existe: `gee` solo tiene ' + Object.keys(t).join(', ') + '. Para la API de Earth Engine usa ee.' + String(p) + '.');
} });
let AOI_GEOM = null;

function fmt(v) {
  if (v && typeof v.evaluate === 'function') {
    pending.push(new Promise((res) => v.evaluate((val, err) => {
      logs.push(err ? 'ERROR evaluando: ' + err : JSON.stringify(val)); res();
    })));
    return '(evaluando en Google...)';
  }
  try { return typeof v === 'string' ? v : JSON.stringify(v); } catch (e) { return String(v); }
}
const print = (...a) => { logs.push(a.map(fmt).join(' ')); };

const noop = () => stub;
const stub = new Proxy(function () {}, { get: (t, p) => (p === 'then' ? undefined : stub), apply: () => stub });
const MapShim = new Proxy({}, { get: (t, p) => (p === 'getCenter' ? () => ee.Geometry.Point([0, 0]) : noop) });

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

// EXPORT del script (si AtlasGeo debe exportarlo): viaja como el grafo serializado de Earth Engine, no como pixeles.
// Un objeto plano {nombre: resultado} exporta cada entrada como su propio archivo.
let exportObject = null;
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
  return { kind: kind, json: ee.Serializer.toJSON(value) };
}

function run() {
  let AOI = null;
  if (aoiJson) { AOI = ee.Geometry(JSON.parse(aoiJson), null, false); }
  AOI_GEOM = AOI;
  const body = code + "\n;return (typeof EXPORT !== 'undefined') ? EXPORT : undefined;";
  const fn = new Function('ee', 'Map', 'print', 'Export', 'ui', 'Chart', 'AOI', 'OUTPUT_DIR', 'PARAMS', 'gee', body);
  const value = fn(ee, MapShim, print, ExportShim, stub, stub, AOI, outDir, PARAMS, gee);
  if (process.env.GEE_CAPTURE_EXPORT === '1') exportObject = packExport(value);
}

function finish() {
  Promise.allSettled(pending).then(() => {
    process.stdout.write(JSON.stringify({ stdout: logs.join('\n'), task_ids: taskIds, warnings: warnings, error: failed,
                                          export_object: exportObject }));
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


def run_js(
    code: str,
    *,
    access_token: str,
    project: str,
    timeout: float,
    aoi_geojson: dict[str, Any] | None = None,
    output_dir: str = "",
    params: dict[str, Any] | None = None,
    cards: dict[str, Any] | None = None,
    index_exprs: dict[str, str] | None = None,
    export_config: dict[str, Any] | None = None,
    capture_export: bool = False,
) -> dict[str, Any]:
    """Ejecuta JS del Code Editor con Node + @google/earthengine (calculo en Google). `cards` e `index_exprs`
    alimentan el objeto `gee` (fichas de las colecciones del codigo y expresiones de los indices).
    `capture_export`: devuelve en `export_object` lo que el script dejo en EXPORT, serializado ({kind, json})."""
    ok, msg = node_ready()
    if not ok:
        return {"error": msg}
    if not access_token:
        return {"error": "No hay token de acceso de Earth Engine (inicia sesion con Google en la WebUI)."}
    env = {k: v for k, v in os.environ.items() if k.upper() in {"PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "USERPROFILE", "HOME", "APPDATA", "LOCALAPPDATA"}}
    env.update(
        {
            "GEE_JS_CODE": code,
            "GEE_PROJECT": project,
            "GEE_ACCESS_TOKEN": access_token,
            "GEE_AOI_JSON": json.dumps(aoi_geojson) if aoi_geojson else "",
            "GEE_OUTPUT_DIR": output_dir,
            "GEE_PARAMS_JSON": json.dumps(params or {}),
            "GEE_CARDS_JSON": json.dumps(cards or {}),
            "GEE_INDEX_EXPR_JSON": json.dumps(index_exprs or {}),
            "GEE_EXPORT_JSON": json.dumps(export_config or {}),
            "GEE_CAPTURE_EXPORT": "1" if capture_export else "",
            "NODE_PATH": str(node_dir() / "node_modules"),
        }
    )
    try:
        proc = subprocess.run(  # noqa: S603 - argv fijo, el codigo del LLM va por entorno, no por shell
            ["node", "-e", _JS_RUNNER],
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout,
            cwd=str(node_dir()),
        )
    except subprocess.TimeoutExpired:
        return {"error": f"Tiempo agotado ({int(timeout)} s) ejecutando el JS.", "timeout": True}
    raw = (proc.stdout or "").strip()
    try:
        data = json.loads(raw) if raw else {}
    except json.JSONDecodeError:
        data = {"stdout": raw[-MAX_OUTPUT_CHARS:]}
    if proc.returncode != 0 and not data.get("error"):
        data["error"] = (proc.stderr or "node fallo sin mensaje")[-2000:]
    if not data.get("error"):
        data.pop("error", None)
    if not data.get("warnings"):
        data.pop("warnings", None)
    if not data.get("export_object"):
        data.pop("export_object", None)
    data["stdout"] = str(data.get("stdout", ""))[-MAX_OUTPUT_CHARS:]
    return data
