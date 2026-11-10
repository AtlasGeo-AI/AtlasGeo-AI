# ==============================================================================
# SCRIPT_ID: remote_sensing_sensores_tests
# DESCRIPTION: Tests de lo hallado al probar varios sensores en vivo: máscara de
#   nubes por bits (Landsat QA_PIXEL, HLS Fmask), cobertura por huella real,
#   aviso de nivel 1 / bucket de pago, escalas en change_detection, mosaico que
#   rechaza mezclar productos y descarga de escena completa con metadatos.
#   Rasters sintéticos y un servidor HTTP local: sin red.
# INPUTS: {}
# OUTPUTS: {"asserts": "cobertura de _apply_cloud_mask_impl/_download_scene_impl/_coverage_info/..."}
# DEPENDENCIES: [pytest, numpy, rasterio]
# EPSG_TARGET: 32718 (sintetico)
# ==============================================================================

from __future__ import annotations

import functools
import http.server
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

np = pytest.importorskip("numpy")
rasterio = pytest.importorskip("rasterio")

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))

from rasterio.transform import from_origin  # noqa: E402

from atlasgeo_ai.builtin_mcps.remote_sensing import catalog, raster  # noqa: E402


def _write(path: Path, arr, dtype="float32", res=10.0, nodata=None) -> str:
    arr = np.asarray(arr, dtype=dtype)
    with rasterio.open(
        path, "w", driver="GTiff", height=arr.shape[0], width=arr.shape[1], count=1, dtype=dtype,
        crs="EPSG:32718", transform=from_origin(500000.0, 8600000.0, res, res), nodata=nodata,
    ) as dst:
        dst.write(arr, 1)
    return str(path)


# ---------------------------------------------------------------- máscara de nubes por bits
def test_mascara_qa_pixel_de_landsat_por_bits(tmp_path):
    band = _write(tmp_path / "ndvi.tif", np.full((2, 3), 0.5))
    # 21824 = despejado; 22280 = nube (bit 3); 23888 = sombra (bit 4); 21952 = agua (bit 7); 55052 = cirro (bit 2)
    qa = _write(tmp_path / "qa.tif", [[21824, 22280, 23888], [21952, 55052, 21824]], dtype="uint16")
    res = raster._apply_cloud_mask_impl(band, qa, str(tmp_path / "o.tif"))
    assert res["mask_type"] == "qa_pixel" and res["masked_classes"] == [1, 2, 3, 4]
    assert res["masked_pixels"] == 3
    with rasterio.open(res["output_path"]) as src:
        out = src.read(1)
    assert np.isnan(out[0, 1]) and np.isnan(out[0, 2]) and np.isnan(out[1, 1])
    assert out[0, 0] == pytest.approx(0.5) and out[1, 0] == pytest.approx(0.5)      # despejado y agua se conservan
    agua = raster._apply_cloud_mask_impl(band, qa, str(tmp_path / "a.tif"), [7])
    assert agua["masked_pixels"] == 1
    assert "0 a 15" in raster._apply_cloud_mask_impl(band, qa, str(tmp_path / "x.tif"), [16])["error"]


def test_mascara_fmask_de_hls_por_bits(tmp_path):
    band = _write(tmp_path / "b.tif", np.full((1, 4), 0.3))
    # 64 = despejado (solo aerosol); 66 = nube (bit 1); 72 = sombra (bit 3); 96 = agua (bit 5)
    fmask = _write(tmp_path / "f.tif", [[64, 66, 72, 96]], dtype="uint8")
    res = raster._apply_cloud_mask_impl(band, fmask, str(tmp_path / "o.tif"))
    assert res["mask_type"] == "fmask" and res["masked_pixels"] == 2


def test_mascara_scl_sigue_igual_y_mask_type_explicito(tmp_path):
    band = _write(tmp_path / "b.tif", np.full((1, 4), 0.3))
    scl = _write(tmp_path / "s.tif", [[4, 8, 9, 3]], dtype="uint8")
    res = raster._apply_cloud_mask_impl(band, scl, str(tmp_path / "o.tif"))
    assert res["mask_type"] == "scl" and res["masked_pixels"] == 3
    assert "0 a 11" in raster._apply_cloud_mask_impl(band, scl, str(tmp_path / "x.tif"), [12])["error"]
    # Forzado como bits: 8 = bit 3 (sombra en Fmask); 9 = bits 0 y 3; 3 = bits 0 y 1; 4 = bit 2
    forzado = raster._apply_cloud_mask_impl(band, scl, str(tmp_path / "f.tif"), None, "fmask")
    assert forzado["mask_type"] == "fmask" and forzado["masked_pixels"] == 4
    assert "no soportado" in raster._apply_cloud_mask_impl(band, scl, str(tmp_path / "y.tif"), None, "raro")["error"]


# ---------------------------------------------------------------- cobertura, nivel 1, acceso
def test_cobertura_usa_la_huella_real_y_no_el_rectangulo():
    # Rombo (como la huella inclinada de Landsat): su rectángulo envolvente cubre el bbox, la huella no.
    rombo = {"type": "Polygon", "coordinates": [[[0, 5], [5, 10], [10, 5], [5, 0], [0, 5]]]}
    env = [0, 0, 10, 10]
    assert catalog._coverage_info({}, env, [0.5, 0.5, 2.0, 2.0], rombo) == {"covers_bbox": False}
    assert catalog._coverage_info({}, env, [4.0, 4.0, 6.0, 6.0], rombo) == {"covers_bbox": True}
    assert catalog._coverage_info({}, env, [0.5, 0.5, 2.0, 2.0]) == {"covers_bbox": True}            # sin huella: envolvente
    assert catalog._coverage_info({}, env, [0.5, 0.5, 2.0, 2.0], {"type": "Point", "coordinates": [1, 1]}) == {
        "covers_bbox": True}


def test_bucket_de_pago_y_mensaje_de_error():
    assert catalog._is_requester_pays("s3://usgs-landsat/collection02/x.TIF")
    assert not catalog._is_requester_pays("s3://copernicus-dem-30m/x.tif")
    assert not catalog._is_requester_pays("https://usgs-landsat.s3.amazonaws.com/x.TIF")
    assert "planetary-computer" in raster._remote_error(Exception("AccessDenied"), "s3://usgs-landsat/x.TIF")
    assert raster._remote_error(Exception("timeout"), "https://a.com/x.tif") == "timeout"


def test_search_marca_nivel_1_y_bucket_de_pago(monkeypatch):
    def _item(href):
        return SimpleNamespace(
            id="A", collection_id="c", bbox=[0, 0, 1, 1], geometry=None,
            properties={"start_datetime": "2024-01-01T00:00:00Z"},
            assets={"vv": SimpleNamespace(href=href, media_type="image/tiff", roles=["data"], extra_fields={})})

    class _Client:
        def __init__(self, href):
            self._href = href

        def search(self, **_):
            return SimpleNamespace(items=lambda: iter([_item(self._href)]))

    monkeypatch.setattr(catalog, "_PYSTAC_AVAILABLE", True)
    monkeypatch.setattr(catalog, "_open_stac", lambda url: _Client("s3://sentinel-s1-l1c/GRD/x/iw-vv.tiff"))
    grd = catalog._search_stac_impl([0.1, 0.1, 0.2, 0.2], "2024-01-01", "2024-01-02", None, "sentinel-1-grd", "earth-search")[0]
    assert "download_scene" in grd["needs_calibration"] and "planetary-computer" in grd["access_note"]
    assert grd["datetime"] == "2024-01-01T00:00:00Z"                  # sin `datetime`: cae en start_datetime
    monkeypatch.setattr(catalog, "_open_stac", lambda url: _Client("https://a.com/x.tif"))
    l2 = catalog._search_stac_impl([0.1, 0.1, 0.2, 0.2], "2024-01-01", "2024-01-02", None, "sentinel-2-l2a", "earth-search")[0]
    assert "needs_calibration" not in l2 and "access_note" not in l2


# ---------------------------------------------------------------- cambios y mosaico
def test_change_detection_con_escalas_y_aviso_de_unidades(tmp_path):
    antes = _write(tmp_path / "antes.tif", np.full((2, 2), 3000), dtype="int16")       # NDVI x10000
    despues = _write(tmp_path / "despues.tif", np.full((2, 2), 0.5))                   # NDVI 0-1
    crudo = raster._change_detection_impl(antes, despues, str(tmp_path / "c.tif"))
    assert "unidades distintas" in crudo["warning"]
    bien = raster._change_detection_impl(antes, despues, str(tmp_path / "b.tif"), 0.1, 0.0001, 1.0)
    assert "warning" not in bien and bien["mean_difference"] == pytest.approx(0.2, abs=1e-4)
    assert bien["gain_pct"] == 100.0
    assert "distintos de 0" in raster._change_detection_impl(antes, despues, str(tmp_path / "z.tif"), 0.1, 0.0)["error"]


def test_merge_rechaza_mezclar_productos(tmp_path):
    ndvi = _write(tmp_path / "ndvi.tif", np.full((4, 4), 0.5))
    entero = _write(tmp_path / "red.tif", np.full((4, 4), 900), dtype="uint16")
    grueso = _write(tmp_path / "ndvi30.tif", np.full((2, 2), 0.5), res=30.0)
    assert "tipo de dato" in raster._merge_rasters_impl([ndvi, entero], str(tmp_path / "m.tif"))["error"]
    assert "resolución" in raster._merge_rasters_impl([ndvi, grueso], str(tmp_path / "n.tif"))["error"]


def test_download_assets_sin_exitos_no_sugiere_siguiente_paso(tmp_path):
    res = raster._download_assets_impl({"x": str(tmp_path / "no.tif")}, str(tmp_path / "out"))
    assert res["downloaded"] == 0 and "next_step" not in res


# ---------------------------------------------------------------- escena completa con metadatos
@pytest.fixture()
def escena_http(tmp_path):
    """Sirve por HTTP local una 'escena' con estructura SAFE (medición + XML de calibración) y su manifest."""
    root = tmp_path / "remoto" / "S1A_TEST.SAFE"
    (root / "measurement").mkdir(parents=True)
    (root / "annotation" / "calibration").mkdir(parents=True)
    (root / "measurement" / "iw-vv.tiff").write_bytes(b"V" * 5000)
    (root / "measurement" / "iw-vh.tiff").write_bytes(b"H" * 7000)
    (root / "annotation" / "calibration" / "calibration-iw-vv.xml").write_bytes(b"<cal>vv</cal>")
    (root / "manifest.safe").write_bytes(b"<manifest/>")
    (root / "preview.png").write_bytes(b"png")
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(tmp_path / "remoto"))
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}/S1A_TEST.SAFE"

    def _asset(rel, mtype, roles):
        return SimpleNamespace(href=f"{base}/{rel}", media_type=mtype, roles=roles, extra_fields={})

    item = SimpleNamespace(id="S1A_TEST", assets={
        "vv": _asset("measurement/iw-vv.tiff", "image/tiff", ["data"]),
        "vh": _asset("measurement/iw-vh.tiff", "image/tiff", ["data"]),
        "schema-calibration-vv": _asset("annotation/calibration/calibration-iw-vv.xml", "application/xml", ["metadata"]),
        "safe-manifest": _asset("manifest.safe", "application/xml", ["metadata"]),
        "thumbnail": _asset("preview.png", "image/png", ["thumbnail"]),
    })
    yield item
    httpd.shutdown()


def _con_item(monkeypatch, item):
    client = SimpleNamespace(get_collection=lambda col: SimpleNamespace(get_item=lambda iid: item if iid == item.id else None))
    monkeypatch.setattr(catalog, "_PYSTAC_AVAILABLE", True)
    monkeypatch.setattr(catalog, "_open_stac", lambda url: client)


def test_download_scene_baja_todo_con_metadatos_y_estructura(tmp_path, monkeypatch, escena_http):
    _con_item(monkeypatch, escena_http)
    out = tmp_path / "escena"
    res = catalog._download_scene_impl("S1A_TEST", "sentinel-1-grd", str(out))
    assert "error" not in res, res
    assert res["downloaded"] == 4 and set(res["bands"]) == {"vv", "vh"} and len(res["metadata_files"]) == 2
    assert (out / "measurement" / "iw-vv.tiff").read_bytes() == b"V" * 5000         # bytes intactos, nombre original
    assert (out / "annotation" / "calibration" / "calibration-iw-vv.xml").exists()
    assert (out / "manifest.safe").exists() and not (out / "preview.png").exists()   # sin miniaturas
    assert "ENVI" in res["next_step"] and not list(out.rglob("*.part"))
    again = catalog._download_scene_impl("S1A_TEST", "sentinel-1-grd", str(out))
    assert again["downloaded"] == 0 and set(again["bands"]) == {"vv", "vh"}          # ya estaban: se omiten


def test_download_scene_subconjunto_incluye_siempre_metadatos(tmp_path, monkeypatch, escena_http):
    _con_item(monkeypatch, escena_http)
    out = tmp_path / "solo_vv"
    res = catalog._download_scene_impl("S1A_TEST", "sentinel-1-grd", str(out), assets=["vv"])
    assert set(res["bands"]) == {"vv"} and len(res["metadata_files"]) == 2
    assert not (out / "measurement" / "iw-vh.tiff").exists()


def test_download_scene_limite_de_tamano_y_errores(tmp_path, monkeypatch, escena_http):
    _con_item(monkeypatch, escena_http)
    grande = catalog._download_scene_impl("S1A_TEST", "sentinel-1-grd", str(tmp_path / "g"), max_gb=0.000005)
    assert "max_gb" in grande["error"] and set(grande["size_mb"]) == {"vv", "vh"}
    assert not (tmp_path / "g").exists()                                             # no bajó nada
    assert "No existe el item" in catalog._download_scene_impl("OTRO", "sentinel-1-grd", str(tmp_path / "o"))["error"]
    assert "Ningún asset" in catalog._download_scene_impl("S1A_TEST", "c", str(tmp_path / "n"), assets=["b99"])["error"]
    escena_http.assets["vv"].href = "s3://sentinel-s1-l1c/GRD/x/iw-vv.tiff"
    assert "planetary-computer" in catalog._download_scene_impl("S1A_TEST", "c", str(tmp_path / "p"))["error"]
