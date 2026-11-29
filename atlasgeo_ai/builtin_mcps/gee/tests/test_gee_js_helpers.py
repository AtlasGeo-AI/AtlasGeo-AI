# ==============================================================================
# SCRIPT_ID: gee_js_helpers_tests
# DESCRIPTION: Ejecuta el runner de JavaScript de gee_run_code en Node con un modulo `@google/earthengine`
#   simulado (registra las llamadas) para comprobar los helpers `gee.*`: coleccion, mascara por banda de
#   calidad y Cloud Score+, aviso sin mascara y exportacion a Drive/asset. Se omite si no hay Node.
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

from atlasgeo_ai.builtin_mcps.gee.engine import dataset, exporter  # noqa: E402
from atlasgeo_ai.builtin_mcps.gee.tests import stac_fixtures as sf  # noqa: E402
from atlasgeo_ai.tools import gee_catalog, gee_runner  # noqa: E402

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="requiere Node.js")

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
const ee = {
  Image: make(Image), ImageCollection: make(ImageCollection), FeatureCollection: make(FeatureCollection),
  Feature: make(Feature), Geometry: make(Geometry),
  Filter: new Proxy({}, { get: (t, p) => (...a) => { calls.push('Filter.' + String(p)); return {}; } }),
  data: { setAuthToken: (a, b, c, d, e, cb) => cb() },
  initialize: (a, b, ok) => ok(),
  batch: { Export: {} },
};
ee.Image.prototype = Image.prototype; ee.Image.constant = (v) => { calls.push('Image.constant'); return ee.Image(); };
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
    pkg = gee_runner.node_dir() / "node_modules" / "@google" / "earthengine"
    pkg.mkdir(parents=True)
    (pkg / "index.js").write_text(FAKE_EE, encoding="utf-8")
    return tmp_path


def _run(code: str) -> dict:
    cards = {cid: dataset._js_card(gee_catalog.card_from_stac(stac)) for cid, stac in sf.STACS.items()}
    res = gee_runner.run_js(
        code, access_token="tok", project="mi-proyecto", timeout=60,
        aoi_geojson={"type": "Point", "coordinates": [-75.0, -10.0]}, cards=cards,
        index_exprs=dataset.index_expressions(),
        export_config=exporter.js_config("mi-proyecto", "", [-75.1, -10.1, -74.9, -9.9]),
    )
    assert not res.get("error"), res
    return res


def test_coleccion_mascara_e_indice(node_home):
    res = _run(f"""
      const col = gee.collection('{sf.S2_L1C_ID}', {{date_start: '2024-01-01', date_end: '2024-02-01'}});
      gee.index(ee.Image(), 'ndvi');
      print(JSON.stringify(globalThis.__calls));
    """)
    calls = json.loads(res["stdout"])
    assert "Image.linkCollection" in calls and "Image.updateMask" in calls       # L1C: Cloud Score+ por defecto
    assert "Image.normalizedDifference" in calls and "ImageCollection.filterDate" in calls


def test_aviso_sin_mascara_y_metodo_invalido(node_home):
    res = _run(f"gee.collection('{sf.NAIP_ID}', {{date_start: '2020-01-01', date_end: '2021-01-01'}});")
    assert "SIN enmascarar" in res["warnings"][0]
    out = gee_runner.run_js(
        f"gee.mask_clouds(ee.Image(), '{sf.L9_ID}', 'cloudscore');", access_token="tok", project="p", timeout=60,
        cards={sf.L9_ID: dataset._js_card(gee_catalog.card_from_stac(sf.STACS[sf.L9_ID]))},
    )
    assert "no esta disponible" in out["error"]


def test_export_drive_y_asset(node_home):
    res = _run("""
      gee.export(ee.Image(), 'ndvi_lote', {scale: 10, format: 'cog'});
      gee.export(ee.FeatureCollection(), 'limites', {format: 'shp'});
      gee.export(ee.Image(), 'mi_ndvi', {destination: 'asset', scale: 10});
      print(JSON.stringify(globalThis.__exports));
    """)
    img, table, asset = json.loads(res["stdout"])
    assert (img["kind"], img["fileFormat"], img["folder"]) == ("toDrive", "GeoTIFF", exporter.DEFAULT_DRIVE_FOLDER)
    assert "formatOptions" in img["cfg"] and table["fileFormat"] == "SHP"
    assert asset["kind"] == "toAsset" and asset["assetId"] == "projects/mi-proyecto/assets/mi_ndvi"
    assert res["task_ids"] == ["T1", "T2", "T3"]


def test_export_local_en_js_se_rechaza(node_home):
    out = gee_runner.run_js("gee.export(ee.Image(), 'x', {destination: 'local', scale: 10});",
                            access_token="tok", project="p", timeout=60, export_config=exporter.js_config("p", "", None))
    assert "no hay descarga directa" in out["error"]


def test_nombre_desconocido_en_gee_js(node_home):
    out = gee_runner.run_js("gee.Image('x');", access_token="tok", project="p", timeout=60)
    assert "usa ee.Image" in out["error"]
