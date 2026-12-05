# ==============================================================================
# SCRIPT_ID: gee_export_tests
# DESCRIPTION: Tests offline de la exportacion unica de GEE (engine/exporter.py y gee_export): destinos local,
#   Drive, Cloud Storage y asset, formatos de imagen y tabla, paso automatico a Drive cuando no cabe, no
#   sobrescribir, y el registro y la descarga de exportaciones de cualquier formato.
# INPUTS: {}
# OUTPUTS: {"asserts": "llamadas a Earth Engine simulado y archivos escritos"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))

from atlasgeo_ai.builtin_mcps.gee.engine import ee_session, exporter, op_export, regions, transfer  # noqa: E402
from atlasgeo_ai.builtin_mcps.gee.tests import stac_fixtures as sf  # noqa: E402
from atlasgeo_ai.tools import gee_exports  # noqa: E402


class _Obj:
    def __init__(self, *args):
        self.args = args

    def __getattr__(self, name):           # cualquier metodo encadenado devuelve un objeto de la misma clase
        return lambda *a, **k: self


class Image(_Obj):
    def getDownloadURL(self, params):
        FakeEE.last_download = params
        return "https://ee.test/dl"


class FeatureCollection(_Obj):
    def getDownloadURL(self, filetype=""):
        FakeEE.last_download = {"filetype": filetype}
        return "https://ee.test/table"


class Feature(_Obj):
    pass


class Geometry(_Obj):
    pass


class ImageCollection(_Obj):
    pass


class _Task:
    def __init__(self, kind, kw):
        self.id = f"TASK_{kind}"
        self.kw = kw

    def start(self):
        FakeEE.started.append(self)


class FakeEE:
    Image, FeatureCollection, Feature, Geometry, ImageCollection = Image, FeatureCollection, Feature, Geometry, ImageCollection
    started: list[_Task] = []
    last_download: dict = {}
    existing_assets: set[str] = set()

    class data:
        @staticmethod
        def getAsset(asset_id):
            if asset_id in FakeEE.existing_assets:
                return {"type": "IMAGE"}
            raise RuntimeError("Asset not found")

    class batch:
        class Export:
            image = SimpleNamespace(**{k: (lambda kind: lambda **kw: _Task(f"image_{kind}", kw))(k)
                                       for k in ("toDrive", "toCloudStorage", "toAsset")})
            table = SimpleNamespace(**{k: (lambda kind: lambda **kw: _Task(f"table_{kind}", kw))(k)
                                       for k in ("toDrive", "toCloudStorage", "toAsset")})


@pytest.fixture()
def ctx(tmp_path, monkeypatch):
    FakeEE.started, FakeEE.last_download, FakeEE.existing_assets = [], {}, set()
    monkeypatch.setattr(transfer, "_finalize_tif", lambda *a, **k: True)
    return exporter.ExportContext(FakeEE, tmp_path / "outputs" / "gee", "tws", "mi-proyecto", Geometry(),
                                  [-75.1, -10.1, -74.9, -9.9])


def _fake_download(monkeypatch, fail: str = ""):
    def download(url, path):
        if fail:
            raise RuntimeError(fail)
        Path(path).write_bytes(b"II*\x00tif")
        return {"output_path": path, "size_bytes": 6}

    monkeypatch.setattr(transfer, "_download", download)


def test_imagen_local_tif(ctx, monkeypatch):
    _fake_download(monkeypatch)
    out = exporter.export(ctx, Image(), "ndvi.tif", scale=10)
    assert out["status"] == "ok" and out["destination"] == "local" and out["output_path"].endswith("ndvi.tif")
    assert FakeEE.last_download["format"] == "GEO_TIFF" and FakeEE.last_download["crs"] == "EPSG:4326"
    assert FakeEE.last_download["scale"] == 10 and out["nodata"] == -9999.0


def test_auto_pasa_a_drive_si_no_cabe(ctx, monkeypatch):
    _fake_download(monkeypatch, "HTTP 400: Total request size (90 MB) must be less than or equal to 48 MB")
    monkeypatch.setattr(exporter.drive_folders, "export_folder", lambda svc, name: name)
    monkeypatch.setattr(transfer, "_drive_service", lambda ee: object())
    out = exporter.export(ctx, Image(), "grande", scale=10)
    task = FakeEE.started[-1]
    assert out["status"] == "exportando" and "fallback" in out and task.id == "TASK_image_toDrive"
    assert task.kw["fileFormat"] == "GeoTIFF" and task.kw["formatOptions"] == {"noData": -9999.0}
    assert task.kw["folder"] == "grande" and "drive_note" not in out           # AtlasGeo-AI/GEE/grande
    with pytest.raises(RuntimeError):                                    # destino explicito: no se cambia solo
        exporter.export(ctx, Image(), "grande2", destination="local", scale=10)


def test_no_sobrescribe_sin_confirmacion(ctx, monkeypatch):
    _fake_download(monkeypatch)
    exporter.export(ctx, Image(), "ndvi", scale=10)
    with pytest.raises(exporter.ExportError, match="overwrite=true"):
        exporter.export(ctx, Image(), "ndvi", scale=10)
    assert exporter.export(ctx, Image(), "ndvi", scale=10, overwrite=True)["status"] == "ok"


def test_imagen_exige_escala_y_region(ctx):
    with pytest.raises(exporter.ExportError, match="scale"):
        exporter.export(ctx, Image(), "x")
    ctx.aoi = None
    with pytest.raises(exporter.ExportError, match="region"):
        exporter.export(ctx, Image(), "x", scale=10)


def test_formatos_y_destinos_validos(ctx):
    with pytest.raises(exporter.ExportError, match="no se puede enviar a 'drive'"):
        exporter.export(ctx, FeatureCollection(), "t", destination="drive", fmt="gpkg")
    with pytest.raises(exporter.ExportError, match="no valido para una tabla"):
        exporter.export(ctx, FeatureCollection(), "t", fmt="tif")
    with pytest.raises(exporter.ExportError, match="bucket"):
        exporter.export(ctx, Image(), "t", destination="gcs", scale=10)
    with pytest.raises(exporter.ExportError, match="coleccion"):
        exporter.export(ctx, ImageCollection(), "t", scale=10)
    with pytest.raises(exporter.ExportError, match="destination"):
        exporter.export(ctx, Image(), "t", destination="ftp", scale=10)


def test_tabla_local_gpkg_y_drive_shp(ctx, monkeypatch):
    monkeypatch.setattr(transfer, "_fetch", lambda url: b'{"type": "FeatureCollection", "features": []}')
    monkeypatch.setattr(transfer, "_geojson_to_gpkg_bytes", lambda data, layer: b"GPKG")
    out = exporter.export(ctx, FeatureCollection(), "lotes", fmt="gpkg")
    assert Path(out["output_path"]).read_bytes() == b"GPKG" and FakeEE.last_download == {"filetype": "geojson"}
    out = exporter.export(ctx, Geometry(), "contorno", destination="drive", fmt="shp")     # geometria -> tabla
    assert FakeEE.started[-1].kw["fileFormat"] == "SHP" and out["drive_folder"] == exporter.FALLBACK_DRIVE_FOLDER
    assert "No se pudo preparar AtlasGeo-AI/GEE/contorno" in out["drive_note"]      # sin Drive: sigue exportando
    out = exporter.export(ctx, Geometry(), "contorno", destination="drive", fmt="shp", drive_folder="Mis datos")
    assert out["drive_folder"] == "Mis datos" and "drive_note" not in out         # carpeta pedida: se respeta


def test_asset_nuevo_y_existente(ctx):
    out = exporter.export(ctx, Image(), "mi ndvi", destination="asset", scale=10)
    assert out["asset_id"] == "projects/mi-proyecto/assets/mi_ndvi" and FakeEE.started[-1].kw["scale"] == 10
    FakeEE.existing_assets.add("projects/mi-proyecto/assets/mi_ndvi")
    with pytest.raises(exporter.ExportError, match="ya existe"):
        exporter.export(ctx, Image(), "mi ndvi", destination="asset", scale=10)


def test_cog_y_cloud_storage(ctx):
    exporter.export(ctx, Image(), "orto", destination="gcs", fmt="cog", scale=10, bucket="mi-bucket")
    kw = FakeEE.started[-1].kw
    assert kw["bucket"] == "mi-bucket" and kw["formatOptions"]["cloudOptimized"] is True


def test_exportacion_queda_registrada(ctx):
    exporter.export(ctx, FeatureCollection(), "tabla", destination="drive", fmt="csv")
    entry = gee_exports.list_exports()[0]
    assert entry["task_id"] == "TASK_table_toDrive" and entry["target"] == "drive" and entry["file_format"] == "csv"


def test_archivos_de_una_exportacion_en_drive():
    assert gee_exports.export_stem("ndvi.tif") == "ndvi" and gee_exports.export_stem("lotes") == "lotes"
    assert all(gee_exports.is_export_file("lotes", n) for n in ("lotes.shp", "lotes.dbf", "lotes.csv"))
    assert gee_exports.is_export_file("ndvi", "ndvi-0000000000-0000000000.tif")
    assert not gee_exports.is_export_file("ndvi", "ndvi_otro.tif") and not gee_exports.is_export_file("x", "x.docx")
    assert not gee_exports.is_drive_export({"kind": "export", "target": "asset"})
    assert gee_exports.is_drive_export({"kind": "export"})                    # registros viejos: Drive


# ----------------------------- tool gee_export -----------------------------


@pytest.fixture()
def tool(tmp_path, monkeypatch):
    FakeEE.started, FakeEE.last_download, FakeEE.existing_assets = [], {}, set()
    monkeypatch.setattr(ee_session, "_get_ee", lambda: (FakeEE, None))
    monkeypatch.setattr(regions, "_workspace_target", lambda *a, **k: ("tws", tmp_path))
    monkeypatch.setattr(op_export.dataset, "geometry", lambda ee, g: Geometry())
    monkeypatch.setattr(transfer, "_finalize_tif", lambda *a, **k: True)
    return tmp_path


def _call(**kw):
    base = dict(source="", name="", destination="auto", fmt="", scale=0, crs="", bbox=None, region="",
                region_filter="", drive_folder="", bucket="", asset_id="", overwrite=False, workspace="")
    return op_export._export_impl(**{**base, **kw})


def test_tool_exporta_una_imagen_del_catalogo(tool, monkeypatch):
    _fake_download(monkeypatch)
    out = _call(source=sf.SRTM_ID, scale=30, bbox=[-75.1, -10.1, -74.9, -9.9])
    assert out["status"] == "ok" and Path(out["output_path"]).name == "SRTMGL1_003.tif" and "next_step" in out
    assert "no encuentro" in _call(source="NO/EXISTE", scale=30)["error"].lower()
    assert "coleccion" in _call(source=sf.S2_ID, scale=10)["error"]
    assert "gee_run_code" in _call()["error"]               # sin id: lo procesado por un script se exporta alli


def _run(code="var EXPORT = ee.FeatureCollection([]);", lang="js", export=None):
    from atlasgeo_ai.builtin_mcps.gee.engine import op_run_code

    return op_run_code._run_code_impl(code, lang, [-75.1, -10.1, -74.9, -9.9], "", "", 60, "tws", "", None,
                                      export=export)


def _js_export(monkeypatch, obj):
    """El runner de JavaScript deja `obj` en EXPORT (sin Node ni red). Devuelve los argumentos con que se llamo."""
    from atlasgeo_ai.builtin_mcps.gee.engine import ee_session as session
    from atlasgeo_ai.builtin_mcps.gee.engine import op_run_code
    from atlasgeo_ai.tools import gee_runner

    seen = {}

    def run_js(code, **kw):
        seen.update(kw)
        return {"stdout": "", "export_object": None if obj is None else {"kind": "fake"}}

    monkeypatch.setattr(session, "_access_token", lambda ee: "tok")
    monkeypatch.setattr(gee_runner, "run_js", run_js)
    monkeypatch.setattr(op_run_code, "_from_js_export", lambda ee, packed: obj if packed else None)
    return seen


def test_run_code_exporta_su_resultado_en_la_misma_corrida(tool, monkeypatch):
    seen = _js_export(monkeypatch, FeatureCollection())
    out = _run(export={"destination": "drive", "format": "csv", "name": "lotes"})
    assert seen["capture_export"] is True and out["export"]["status"] == "exportando"
    assert FakeEE.started[-1].kw["fileFormat"] == "CSV" and "captured" not in out      # el objeto no sale en la respuesta
    _js_export(monkeypatch, None)
    assert "no dejo nada en la variable EXPORT" in _run(export={"destination": "local"})["error"]
    assert "export" not in _run()                                                   # sin destino: no exporta


def test_run_code_exporta_varios_resultados_con_su_nombre(tool, monkeypatch):
    result = {"ndvi": Image(), "ndwi": Image(), "agua": FeatureCollection()}
    _js_export(monkeypatch, result)
    _fake_download(monkeypatch)
    monkeypatch.setattr(transfer, "_fetch", lambda url: b'{"type": "FeatureCollection", "features": []}')
    out = _run(export={"destination": "local", "format": "tif", "scale": 10, "name": "agosto"})
    files = out["export"]["files"]
    assert not out.get("error") and out["export"]["count"] == 3
    assert Path(files["ndvi"]["output_path"]).name == "agosto_ndvi.tif"
    assert files["agua"]["format"] == "geojson"                      # una tabla no puede ir en tif: su formato propio
    result["malo"] = "texto"
    out = _run(export={"destination": "local", "scale": 10})
    assert "malo" in out["error"] and files["ndvi"]["status"] == "ok" and "error" in out["export"]["files"]["malo"]
    _js_export(monkeypatch, {})
    assert "diccionario" in _run(export={"destination": "local"})["error"]


def test_preview_elige_una_entrada_del_diccionario(monkeypatch):
    from atlasgeo_ai.builtin_mcps.gee.engine import sources

    ndvi, ndwi = Image(), Image()
    monkeypatch.setattr(sources, "_run_code_impl", lambda *a, **k: {"captured": {"EXPORT": {"ndvi": ndvi, "ndwi": ndwi}}})
    obj, run, err = sources.script_object("s", "EXPORT.ndwi", None, None, "", "", 60, "tws")
    assert obj is ndwi and err is None
    obj, run, _ = sources.script_object("s", "EXPORT", None, None, "", "", 60, "tws")
    assert obj is ndvi and "ndwi" in run["warnings"][0]
    assert "Tiene: ndvi, ndwi" in sources.script_object("s", "EXPORT.rgb", None, None, "", "", 60, "tws")[2]


def test_run_code_js_exporta_un_diccionario(tool, monkeypatch):
    from atlasgeo_ai.builtin_mcps.gee.engine import op_run_code

    packed = {"kind": "dict", "items": {"ndvi": {"kind": "image", "json": "1"}, "lotes": {"kind": "table", "json": "2"}}}
    monkeypatch.setattr(FakeEE, "deserializer", SimpleNamespace(fromJSON=lambda text: text), raising=False)
    got = op_run_code._from_js_export(FakeEE, packed)
    assert isinstance(got["ndvi"], Image) and isinstance(got["lotes"], FeatureCollection)


def test_run_code_js_exporta_el_grafo_serializado(tool, monkeypatch):
    from atlasgeo_ai.builtin_mcps.gee.engine import ee_session as session
    from atlasgeo_ai.tools import gee_runner

    monkeypatch.setattr(session, "_access_token", lambda ee: "tok")
    monkeypatch.setattr(FakeEE, "deserializer", SimpleNamespace(fromJSON=lambda text: {"grafo": text}), raising=False)
    monkeypatch.setattr(gee_runner, "run_js", lambda code, **kw: {
        "stdout": "", "export_object": {"kind": "image", "json": '{"img": 1}'} if kw["capture_export"] else None})
    _fake_download(monkeypatch)
    out = _run("var EXPORT = ee.Image(1);", "js", {"destination": "local", "format": "tif", "scale": 10, "name": "js"})
    assert out.get("export", {}).get("status") == "ok", out
    assert Path(out["export"]["output_path"]).name == "js.tif"
    assert "export_object" not in out


# ----------------------------- validacion de vectores -----------------------------


def _ws(tmp_path):
    from atlasgeo_ai.gateway import workspace as gw

    gw.add_workspace("tws", str(tmp_path))
    return tmp_path


def test_valida_vector_geojson(tmp_path):
    import json

    from atlasgeo_ai.builtin_mcps.gee.engine import op_validate

    ws = _ws(tmp_path)
    feats = [
        {"type": "Feature", "properties": {"id": 1},
         "geometry": {"type": "Polygon", "coordinates": [[[-75.0, -10.0], [-74.99, -10.0], [-74.99, -9.99], [-75.0, -10.0]]]}},
        {"type": "Feature", "properties": {"id": 2},                       # moño: geometria invalida y fuera del AOI
         "geometry": {"type": "Polygon", "coordinates": [[[-70, -5], [-69, -4], [-69, -5], [-70, -4], [-70, -5]]]}},
    ]
    path = ws / "lotes.geojson"
    path.write_text(json.dumps({"type": "FeatureCollection", "features": feats}), encoding="utf-8")
    res = op_validate._validate_impl(str(path), bbox=[-75.1, -10.1, -74.9, -9.9])
    assert res["kind"] == "vector" and res["features"] == 2 and res["invalid_geometries"] == 1
    assert res["outside_aoi_pct"] == 50.0 and not res["ok"] and res["columns"] == ["id"]


def test_valida_csv_de_gee_sin_geometria(tmp_path):
    from atlasgeo_ai.builtin_mcps.gee.engine import op_validate

    path = _ws(tmp_path) / "tabla.csv"
    path.write_text("system:index,area\n0,12.5\n", encoding="utf-8")
    res = op_validate._validate_impl(str(path))
    assert res["features"] == 1 and res["columns"] == ["system:index", "area"]
    assert "no traen geometria" in " ".join(res["issues"]) and not res["ok"]


def test_finish_image_float32_rellena_con_nodata():
    from unittest.mock import MagicMock

    comp = MagicMock()
    img, nodata = transfer._finish_image(comp)
    comp.toFloat.return_value.unmask.assert_called_once_with(-9999.0, False)    # tambien fuera del AOI recortado
    assert nodata == -9999.0 and img is comp.toFloat.return_value.unmask.return_value


def test_sin_workspace_no_se_exporta_nada(tool, monkeypatch):
    monkeypatch.setattr(regions, "_workspace_target", lambda *a, **k: None)
    assert "workspace" in _call(source=sf.SRTM_ID, scale=30)["error"]


# ----------------------------- gee_preview -----------------------------


class _PreviewImage(Image):
    bands: list[str] = []
    stats: dict = {}
    styles: list[dict] = []

    def clip(self, geom):
        return self

    def select(self, bands):
        return self

    def bandNames(self):
        return SimpleNamespace(getInfo=lambda: list(_PreviewImage.bands))

    def reduceRegion(self, **kw):
        return SimpleNamespace(getInfo=lambda: dict(_PreviewImage.stats))

    def getMapId(self, style):
        _PreviewImage.styles.append(style)
        return {"tile_fetcher": SimpleNamespace(url_format="https://tiles.test/{z}/{x}/{y}")}


class _PreviewEE(FakeEE):
    Image = _PreviewImage

    class Reducer:
        @staticmethod
        def mean():
            return SimpleNamespace(combine=lambda *a, **k: SimpleNamespace(combine=lambda *a, **k: "reducer"))

        @staticmethod
        def minMax():
            return "minmax"

        @staticmethod
        def percentile(p):
            return "pct"


@pytest.fixture()
def preview(tmp_path, monkeypatch):
    from atlasgeo_ai.builtin_mcps.gee.engine import dataset

    _PreviewImage.styles = []
    monkeypatch.setattr(ee_session, "_get_ee", lambda: (_PreviewEE, None))
    monkeypatch.setattr(regions, "_workspace_target", lambda *a, **k: ("tws", tmp_path))
    monkeypatch.setattr(dataset, "geometry", lambda ee, g: Geometry())


def _preview(**kw):
    from atlasgeo_ai.builtin_mcps.gee.engine import op_preview

    base = dict(source=sf.SRTM_ID, script_id="", variable="EXPORT", params=None, bands=None, vis=None, scale=0,
                bbox=[-75.1, -10.1, -74.9, -9.9], region="", region_filter="", workspace="")
    return op_preview._preview_impl(**{**base, **kw})


def test_preview_indice_con_paleta_y_estiramiento(preview):
    _PreviewImage.bands = ["ndvi"]
    _PreviewImage.stats = {"ndvi_mean": 0.5, "ndvi_min": -0.1, "ndvi_max": 0.9, "ndvi_p2": 0.05, "ndvi_p98": 0.82}
    out = _preview()
    style = _PreviewImage.styles[-1]
    assert out["status"] == "ok" and out["tile_url"].startswith("https://tiles.test")
    assert (style["min"], style["max"], style["bands"]) == (0.05, 0.82, ["ndvi"]) and "palette" in style
    assert out["stats"]["mean"] == 0.5 and out["scale_m"] >= 10


def test_preview_rgb_automatico_y_vis_del_usuario(preview):
    _PreviewImage.bands = ["blue", "green", "red", "nir"]
    _PreviewImage.stats = {}
    _preview(vis={"min": 0, "max": 0.3})
    assert _PreviewImage.styles[-1] == {"bands": ["red", "green", "blue"], "min": 0, "max": 0.3}


def test_preview_errores(preview):
    _PreviewImage.bands = ["elevation"]
    _PreviewImage.stats = {}
    assert "no tiene datos" in _preview()["error"]
    assert "no tiene las bandas" in _preview(bands=["nir"])["error"]
    assert "1 banda" in _preview(bands=["elevation", "elevation"])["error"]
    assert "region" in _preview(bbox=None)["error"].lower() or "bbox" in _preview(bbox=None)["error"].lower()


def test_imagen_entera_conserva_su_tipo():
    from unittest.mock import MagicMock

    def comp_with(types):
        comp = MagicMock()
        comp.bandTypes.return_value.getInfo.return_value = types
        return comp

    rgb = comp_with({b: {"type": "PixelType", "precision": "int", "min": 0, "max": 255} for b in ("vis-red", "vis-green")})
    img, nodata = transfer._finish_image(rgb)
    rgb.toUint8.return_value.unmask.assert_called_once_with(0, False)               # 8 bits: 4 veces menos que float
    assert nodata == 0 and img is rgb.toUint8.return_value.unmask.return_value
    dem = comp_with({"elevation": {"type": "PixelType", "precision": "int", "min": -32768, "max": 32767}})
    assert transfer._finish_image(dem)[1] == -9999.0 and dem.toInt16.called
    ndvi = comp_with({"NDVI": {"type": "PixelType", "precision": "float"}})
    assert transfer._finish_image(ndvi)[1] == -9999.0 and ndvi.toFloat.called
