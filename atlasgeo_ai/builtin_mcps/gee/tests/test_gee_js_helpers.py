# ==============================================================================
# SCRIPT_ID: gee_js_helpers_tests
# DESCRIPTION: Ejecuta el runner de JavaScript de gee_run_code en Node con un modulo `@google/earthengine`
#   simulado (registra las llamadas) para comprobar el require de modulos del Code Editor y los modulos de
#   lib/ del repositorio de AtlasGeo-AI (mascara por sensor, busqueda de escenas, mosaico y mediana), y que `gee` ya no existe en
#   JavaScript. Se omite si no hay Node.
# INPUTS: {}
# OUTPUTS: {"asserts": "llamadas registradas por el ee simulado"}
# DEPENDENCIES: [pytest, node]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))

from atlasgeo_ai.tools import gee_lib, gee_runner, gee_scripts_repo  # noqa: E402

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="requiere Node.js")

REPO = "users/ana/AtlasGeo-AI"

# Earth Engine simulado: cada metodo devuelve otro objeto de la misma clase y deja rastro en `globalThis.__calls`.
FAKE_EE = r"""
const calls = []; globalThis.__calls = calls; globalThis.__exports = [];
function make(cls) {
  return function (...args) {
    const self = Object.create(cls.prototype);
    return new Proxy(self, { get(t, p) {
      if (p in t || typeof p === 'symbol') return t[p];
      return (...a) => {
        calls.push(cls.name + '.' + String(p));
        if (p === 'map') { a[0](ee.Image()); return ee.ImageCollection(); }
        if (cls === ImageCollection) return ee.ImageCollection();
        return ee.Image();
      };
    } });
  };
}
function Image() {} function ImageCollection() {} function FeatureCollection() {} function Feature() {} function Geometry() {}
const anything = (name) => new Proxy({}, { get: (t, p) => (...a) => { calls.push(name + '.' + String(p)); return ee.Image(); } });
const ee = {
  Image: make(Image), ImageCollection: make(ImageCollection), FeatureCollection: make(FeatureCollection),
  Feature: make(Feature), Geometry: make(Geometry), Date: make(Image), Number: make(Image), String: make(Image),
  Algorithms: anything('Algorithms'), Reducer: anything('Reducer'),
  Filter: new Proxy({}, { get: (t, p) => (...a) => { calls.push('Filter.' + String(p)); return {}; } }),
  data: { setAuthToken: (a, b, c, d, e, cb) => cb() },
  initialize: (a, b, ok) => ok(),
  batch: { Export: {} },
};
ee.Image.prototype = Image.prototype; ee.Image.constant = (v) => { calls.push('Image.constant'); return ee.Image(); };
ee.Image.cat = (...a) => { calls.push('Image.cat'); return ee.Image(); };
ee.Number.parse = (v) => { calls.push('Number.parse'); return ee.Image(); };
ee.Dictionary = make(Image);
ee.Serializer = { toJSON: (v) => '{}' };
ee.ImageCollection.prototype = ImageCollection.prototype; ee.FeatureCollection.prototype = FeatureCollection.prototype;
ee.Feature.prototype = Feature.prototype; ee.Geometry.prototype = Geometry.prototype;
for (const group of ['image', 'table']) {
  ee.batch.Export[group] = new Proxy({}, { get: (t, kind) => (cfg) => {
    globalThis.__exports.push({ group: group, kind: String(kind), cfg: Object.keys(cfg).sort(), fileFormat: cfg.fileFormat,
                                assetId: cfg.assetId, folder: cfg.folder });
    return { id: 'T' + globalThis.__exports.length, start: (ok) => ok() };
  } });
}
module.exports = ee;
"""


@pytest.fixture()
def node_home(tmp_path, monkeypatch):
    monkeypatch.setenv("ATLASGEO_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(gee_scripts_repo, "code_editor_user", lambda: "users/ana")   # tools: su repositorio AtlasGeo-AI
    pkg = gee_runner.node_dir() / "node_modules" / "@google" / "earthengine"
    pkg.mkdir(parents=True)
    (pkg / "index.js").write_text(FAKE_EE, encoding="utf-8")
    return tmp_path


LIB = gee_lib.require_paths(REPO)


def _run(code: str, read_remote=lambda repo, rel: None) -> dict:
    modules, err = gee_lib.resolve(code, read_remote)
    assert err is None, err
    res = gee_runner.run_js(code, access_token="tok", project="mi-proyecto", timeout=60,
                            aoi_geojson={"type": "Point", "coordinates": [-75.0, -10.0]}, modules=modules)
    assert not res.get("error"), res
    return res


def _calls(res: dict) -> list[str]:
    return json.loads(res["stdout"].splitlines()[-1])


def test_mascara_por_sensor(node_home):
    res = _run(f"""
      var nubes = require('{LIB['preproceso/nubes']}');
      nubes.sentinel2.preparar(ee.Image());
      print(JSON.stringify(globalThis.__calls));
    """)
    calls = _calls(res)
    assert "Image.select" in calls and "Image.updateMask" in calls and "Image.multiply" in calls
    assert "Image.eq" in calls                                            # clases SCL
    res = _run(f"""
      var nubes = require('{LIB['preproceso/nubes']}');
      nubes.landsat89.preparar(ee.Image());
      print(JSON.stringify(globalThis.__calls));
    """)
    assert "Image.bitwiseAnd" in _calls(res)                              # bits de QA_PIXEL


def test_buscar_y_mosaico_arman_el_grafo(node_home):
    res = _run(f"""
      var nubes = require('{LIB['preproceso/nubes']}'), buscar = require('{LIB['escenas/buscar']}'), cobertura = require('{LIB['mosaicos/cobertura']}');
      var s = nubes.sentinel2;
      var escenas = buscar.escenas(s, AOI, '2026-08-01', '2026-08-31', 22);
      var EXPORT = {{mosaico: cobertura.mosaico(escenas, s, AOI), mediana: cobertura.mediana(escenas, s, AOI),
                     anteriores: cobertura.mosaico(escenas, s, AOI, {{fechas_anteriores: true, max_dias: 5, inicio: '2026-08-01'}}),
                     a30m: cobertura.mosaico(escenas, s, AOI, {{scale: 30}}), a5m: cobertura.mosaico(escenas, s, AOI, {{scale: 5}})}};
      print(JSON.stringify([...new Set(globalThis.__calls)]));      // sin repetir: la salida del runner tiene tope
    """)
    calls = _calls(res)
    assert "ImageCollection.filterBounds" in calls and "ImageCollection.filterDate" in calls
    assert "Image.reduceRegion" in calls and "Algorithms.If" in calls     # nubes sobre el area y respaldo
    assert "ImageCollection.mosaic" in calls and "ImageCollection.median" in calls
    assert "Image.focalMax" in calls                                      # mascara estricta para el relleno
    assert "Number.parse" in calls                                        # banda fecha por pixel
    assert "Image.resample" in calls and "Image.reduceResolution" in calls  # PARAMS.scale: bilineal o promedio
    assert "Image.nominalScale" in calls                                  # segun la resolucion nativa de cada banda


def test_simbologia_del_map_addlayer_viaja_con_el_export(node_home):
    """La vista previa de un resultado se pinta como su Map.addLayer: por el mismo objeto o por el nombre de la capa;
    lo que no es un valor simple (un ee.Number) no se toma."""
    res = gee_runner.run_js("""
      var ndvi = ee.Image(), ndwi = ee.Image(), rgb = ee.Image();
      Map.addLayer(ndvi, {min: -0.2, max: 0.9, palette: ['a50026', '1a9850']}, 'NDVI');
      Map.addLayer(rgb.clip(AOI), {min: 0, max: 0.3}, 'RGB');
      Map.addLayer(ndwi, {min: ee.Number(1)}, 'agua');
      var EXPORT = {ndvi: ndvi, ndwi: ndwi, rgb: rgb};
    """, access_token="tok", project="p", timeout=60, aoi_geojson={"type": "Point", "coordinates": [-75.0, -10.0]},
        capture_export=True)
    assert not res.get("error"), res
    assert res["export_vis"] == {"ndvi": {"min": -0.2, "max": 0.9, "palette": ["a50026", "1a9850"]},
                                 "rgb": {"min": 0, "max": 0.3}}


def test_require_de_un_modulo_propio_y_encadenado(node_home):
    remotos = {"mios/a": "var b = require('users/ana/geo:mios/b'); exports.valor = function () { return b.dos * 21; };",
               "mios/b": "exports.dos = 2;"}
    res = _run("var a = require('users/ana/geo:mios/a'); print(a.valor());", lambda repo, rel: remotos.get(rel))
    assert res["stdout"].strip() == "42"
    modules, err = gee_lib.resolve("require('users/ana/geo:no/existe');", lambda repo, rel: None)
    assert "No encuentro el modulo" in err
    assert "forma" in gee_lib.resolve("require('nubes');", lambda repo, rel: None)[1]


def test_gee_ya_no_existe_en_javascript(node_home):
    out = gee_runner.run_js("gee.collection('X', {});", access_token="tok", project="p", timeout=60)
    assert "gee is not defined" in out["error"]


def test_un_print_que_google_no_evalua_queda_en_eval_errors(node_home):
    """El script sigue corriendo (como en el Code Editor), pero el error se informa aparte: con el, no se sube."""
    def run(code):
        return gee_runner.run_js(code, access_token="tok", project="p", timeout=60)

    mal = run("print('n', {evaluate: function (cb) { cb(null, \"No band named 'swir1'\"); }});")
    assert not mal.get("error") and mal["eval_errors"] == ["No band named 'swir1'"]
    bien = run("print('n', {evaluate: function (cb) { cb(13, null); }});")
    assert "eval_errors" not in bien and "13" in bien["stdout"].splitlines()
