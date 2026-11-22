# ==============================================================================
# SCRIPT_ID: gee_mcp_tests
# DESCRIPTION: Tests offline del MCP de Google Earth Engine y de su autenticacion: validaciones,
#   estimacion de descarga, mensajes accionables y el flujo de composite con `ee` simulado.
#   El comportamiento contra los servidores reales de Google requiere sesion del usuario y se
#   prueba en vivo aparte.
# INPUTS: {}
# OUTPUTS: {"asserts": "estado, login, proyecto, verificacion, composite, serie, descarga"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import io
import json
import sys
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))

from atlasgeo_ai.builtin_mcps.gee.engine import dataset, ee_session, imagery, inputs, op_composite, op_script, op_search, op_timeseries, regions, settings, transfer  # noqa: E402
import time  # noqa: E402
import urllib.request  # noqa: E402
from atlasgeo_ai.tools import gee_auth  # noqa: E402
from atlasgeo_ai.tools.gee_recipes import PRESETS as gr_presets  # noqa: E402
from atlasgeo_ai.builtin_mcps.gee.tests import stac_fixtures as sf  # noqa: E402

BBOX = [-76.30, -10.80, -76.20, -10.70]


@pytest.fixture(autouse=True)
def _perfil(tmp_path, monkeypatch):
    monkeypatch.setenv("ATLASGEO_HOME", str(tmp_path / "home"))
    monkeypatch.delenv("ATLASGEO_GEE_PROJECT", raising=False)
    monkeypatch.setattr(gee_auth, "credentials_path", lambda: tmp_path / "cred")
    monkeypatch.setattr(gee_auth, "installed", lambda: True)
    from atlasgeo_ai.gateway import workspace as gw

    gw.add_workspace("tws", str(tmp_path))              # los resultados solo se guardan dentro de un workspace
    monkeypatch.setattr(regions, "_workspace_target", lambda *a, **k: ("tws", tmp_path))
    ee_session._state["ee"] = None
    yield
    ee_session._state["ee"] = None


# ----------------------------- autenticacion -----------------------------

def test_status_guia_paso_a_paso(tmp_path):
    assert "Inicia sesion" in gee_auth.status()["next_step"] and not gee_auth.status()["ready"]
    (tmp_path / "cred").write_text("{}")
    assert "ID de tu proyecto" in gee_auth.status()["next_step"]
    assert gee_auth.set_project("mi-proyecto-gee")["status"] == "ok"
    st = gee_auth.status()
    assert st["project"] == "mi-proyecto-gee" and not st["verified"] and "Verifica" in st["next_step"]


def test_status_sin_paquete(monkeypatch):
    monkeypatch.setattr(gee_auth, "installed", lambda: False)
    assert "earthengine-api" in gee_auth.status()["next_step"]


@pytest.mark.parametrize("bad", ["", "ab", "Mi Proyecto", "UPPER-case-123", "-lleva", "x" * 40])
def test_project_id_invalido(bad):
    assert "error" in gee_auth.set_project(bad)


def test_login_abre_proceso_aparte_y_no_repite_si_ya_hay_sesion(tmp_path):
    llamadas = []

    def fake_popen(cmd, **kw):
        llamadas.append(cmd)
        return SimpleNamespace(pid=4321)

    res = gee_auth.login(popen=fake_popen)
    assert res["status"] == "started" and res["pid"] == 4321
    assert "Authenticate" in llamadas[0][2] and "localhost" in llamadas[0][2]
    assert gee_auth.status()["login_pending"]
    (tmp_path / "cred").write_text("{}")
    again = gee_auth.login(popen=fake_popen)
    assert again.get("already_logged_in") and len(llamadas) == 1
    assert gee_auth.login(force=True, popen=fake_popen)["status"] == "started" and len(llamadas) == 2


def test_verify_ok_y_errores_explicados(tmp_path):
    (tmp_path / "cred").write_text("{}")
    assert "error" in gee_auth.verify("")                                   # sin proyecto
    ok = SimpleNamespace(stdout=json.dumps({"ok": True}) + "\n", stderr="")
    res = gee_auth.verify("mi-proyecto-gee", run=lambda *a, **k: ok)
    assert res["status"] == "ok" and res["ready"] and res["verified"]
    noreg = SimpleNamespace(stdout=json.dumps({"ok": False, "error": "Project is not registered to use Earth Engine"}), stderr="")
    assert "register" in gee_auth.verify("mi-proyecto-gee", run=lambda *a, **k: noreg)["error"]
    # cambiar de proyecto invalida la verificacion
    gee_auth.set_project("otro-proyecto-gee")
    assert not gee_auth.status()["verified"]


def test_logout_borra_token(tmp_path):
    (tmp_path / "cred").write_text("{}")
    assert gee_auth.logout()["logged_in"] is False and not (tmp_path / "cred").exists()


# ----------------------------- validaciones -----------------------------

def test_get_ee_mensajes_accionables(tmp_path, monkeypatch):
    ee, err = ee_session._get_ee()
    assert ee is None and "iniciado sesion" in err
    (tmp_path / "cred").write_text("{}")
    assert "ID de tu proyecto" in ee_session._get_ee()[1]
    monkeypatch.setattr(gee_auth, "installed", lambda: False)
    assert "earthengine-api" in ee_session._get_ee()[1]


def test_bbox_y_fechas():
    assert inputs._check_bbox(BBOX) is None
    assert inputs._check_bbox([-76.3, -100.0, -76.2, -95.0]) is not None        # latitud fuera de rango
    assert inputs._check_bbox([-76.2, -10.8, -76.3, -10.7]) is not None         # min > max
    assert inputs._check_bbox([1, 2, 3]) is not None
    assert inputs._check_dates("2024-01-01", "2024-02-01") is None
    assert inputs._check_dates("2024-02-01", "2024-01-01") is not None
    assert inputs._check_dates("ayer", "hoy") is not None


def test_estimacion_de_descarga():
    chico = inputs.estimate_download(BBOX, 10, 4)
    assert chico["fits"] and chico["cols"] > 1000
    grande = inputs.estimate_download([-77, -11, -75, -9], 10, 4)
    assert not grande["fits"] and grande["min_scale_m"] > 10
    assert inputs.estimate_download([-77, -11, -75, -9], grande["min_scale_m"], 4)["fits"]


def test_bandas_e_indices_por_sensor():
    s2, l8, s1 = gr_presets["sentinel2"], gr_presets["landsat8"], gr_presets["sentinel1"]
    assert imagery._bands_for(s2, "ndvi", None) == (["ndvi"], None)
    assert imagery._bands_for(s2, "", None)[0] == ["blue", "green", "red", "nir"]
    assert "opticos" in imagery._bands_for(s1, "ndvi", None)[1]
    assert "no soportado" in imagery._bands_for(s2, "foo", None)[1]
    assert "no validas" in imagery._bands_for(l8, "", ["rededge"])[1]
    assert imagery._bands_for(l8, "nbr", None)[0] == ["nbr"]
    assert imagery._bands_for(l8, "ndre", None)[1]                               # ndre no esta soportado


def test_sensor_y_reducer_invalidos():
    assert "no soportado" in op_composite._composite_impl(BBOX, "2024-01-01", "2024-02-01", "spot", "", None, "median",
                                                30, True, 0, "", False, "")["error"]
    assert "reducer" in op_composite._composite_impl(BBOX, "2024-01-01", "2024-02-01", "sentinel2", "ndvi", None, "modo",
                                           30, True, 0, "", False, "")["error"]


def test_area_grande_se_rechaza_antes_de_tocar_google(monkeypatch):
    monkeypatch.setattr(ee_session, "_get_ee", lambda: (_ for _ in ()).throw(AssertionError("no debe llamar a Google")))
    res = op_composite._composite_impl([-77, -11, -75, -9], "2024-01-01", "2024-02-01", "sentinel2", "ndvi", None,
                             "median", 30, True, 0, "", False, "")
    assert "to_drive" in res["error"] and res["estimate"]["min_scale_m"] > 10


# ----------------------------- flujo con ee simulado -----------------------------

def _fake_ee(n=3, url="https://ee.test/dl"):
    ee = MagicMock()
    col = MagicMock()
    col.size.return_value.getInfo.return_value = n
    comp = ee.ImageCollection.return_value  # no se usa: _collection se parchea
    comp.size.return_value.getInfo.return_value = n
    return ee, col


def _patch_ee(monkeypatch, n=3):
    ee, col = _fake_ee(n)
    monkeypatch.setattr(ee_session, "_get_ee", lambda: (ee, None))
    monkeypatch.setattr(imagery, "_collection", lambda *a, **k: col)
    monkeypatch.setattr(dataset, "collection", lambda *a, **k: col)
    return ee, col


def _zip_tif(names):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for n in names:
            zf.writestr(n, b"II*\x00fake-tif")
    return buf.getvalue()


def _urlopen(payload):
    class R:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def __init__(self):
            self._data = payload

        def read(self, n=-1):
            out, self._data = self._data, b""
            return out

    return lambda url, timeout=0: R()


def test_composite_descarga_el_recorte(tmp_path, monkeypatch):
    ee, col = _patch_ee(monkeypatch, n=5)
    comp = col.map.return_value.map.return_value.map.return_value.median.return_value.select.return_value.clip.return_value
    f32 = comp.toFloat.return_value  # siempre float32 (con float64 un RGB pesaba el doble)
    filled = f32.unmask.return_value  # los pixeles enmascarados se rellenan con NODATA antes de descargar
    filled.getDownloadURL.return_value = "https://ee.test/dl"
    monkeypatch.setattr(urllib.request, "urlopen", _urlopen(_zip_tif(["a.ndvi.tif"])))
    out = tmp_path / "ndvi.tif"
    res = op_composite._composite_impl(BBOX, "2024-01-01", "2024-02-01", "sentinel2", "ndvi", None, "median",
                             20, True, 0, str(out), False, "")
    assert res["status"] == "ok" and res["scenes_used"] == 5 and res["bands"] == ["ndvi"]
    assert out.read_bytes().startswith(b"II*") and res["output_path"] == str(out)
    f32.unmask.assert_called_once_with(settings.NODATA, False)  # sameFootprint=False: tambien fuera del AOI recortado
    args = filled.getDownloadURL.call_args[0][0]
    assert args["scale"] == 10 and args["format"] == "GEO_TIFF" and args["crs"] == "EPSG:4326"


def test_composite_multibanda_en_carpeta(tmp_path, monkeypatch):
    ee, col = _patch_ee(monkeypatch)
    comp = col.map.return_value.map.return_value.median.return_value.select.return_value.clip.return_value
    comp.getDownloadURL.return_value = "https://ee.test/dl"
    monkeypatch.setattr(urllib.request, "urlopen", _urlopen(_zip_tif(["x.B.tif", "x.G.tif"])))
    res = op_composite._composite_impl(BBOX, "2024-01-01", "2024-02-01", "sentinel2", "", None, "median",
                             20, True, 0, str(tmp_path / "rgb.tif"), False, "")
    assert res["status"] == "ok" and len(res["files"]) == 2 and Path(res["output_dir"]).is_dir()


def test_composite_sin_escenas(monkeypatch):
    _patch_ee(monkeypatch, n=0)
    res = op_composite._composite_impl(BBOX, "2024-01-01", "2024-02-01", "sentinel2", "ndvi", None, "median",
                             5, True, 0, "", False, "")
    assert res["count"] == 0 and "No hay escenas" in res["error"]


def test_composite_a_drive(monkeypatch):
    ee, col = _patch_ee(monkeypatch)
    ee.batch.Export.image.toDrive.return_value.id = "TASK123"
    res = op_composite._composite_impl([-77, -11, -75, -9], "2024-01-01", "2024-02-01", "sentinel2", "ndvi", None,
                             "median", 30, True, 0, "", True, "MiCarpeta")
    assert res["status"] == "exportando" and res["task_id"] == "TASK123" and res["drive_folder"] == "MiCarpeta"
    ee.batch.Export.image.toDrive.return_value.start.assert_called_once()
    kw = ee.batch.Export.image.toDrive.call_args.kwargs
    assert kw["formatOptions"] == {"noData": settings.NODATA}  # el tif de Drive tambien marca nodata


def test_error_de_google_se_explica(monkeypatch):
    ee, col = _patch_ee(monkeypatch)
    col.size.return_value.getInfo.side_effect = RuntimeError("Earth Engine client library not initialized: project is not registered")
    res = op_composite._composite_impl(BBOX, "2024-01-01", "2024-02-01", "sentinel2", "ndvi", None, "median",
                             20, True, 0, "", False, "")
    assert "registrado" in res["error"] or "register" in res["error"]


def test_timeseries_ordena_y_resume(monkeypatch):
    ee, col = _patch_ee(monkeypatch)
    feats = [{"properties": {"date": "2024-02-01", "value": 0.6}}, {"properties": {"date": "2024-01-01", "value": 0.4}}]
    ee.FeatureCollection.return_value.filter.return_value.limit.return_value.getInfo.return_value = {"features": feats}
    res = op_timeseries._timeseries_impl(BBOX, "2024-01-01", "2024-03-01", sf.S2_ID, "ndvi", "", 30, True, 0, 100)
    assert [r["date"] for r in res["series"]] == ["2024-01-01", "2024-02-01"]
    assert res["mean"] == 0.5 and res["min"] == 0.4 and res["max"] == 0.6 and res["scale_m"] == 100


def test_search_formatea_escenas(monkeypatch):
    ee, col = _patch_ee(monkeypatch, n=2)
    lista = [{"system:index": "A", "system:time_start": 1704067200000, "CLOUDY_PIXEL_PERCENTAGE": 3.5},
             {"system:index": "B", "system:time_start": 1704844800000, "CLOUDY_PIXEL_PERCENTAGE": 11.0}]
    col.sort.return_value.limit.return_value.toList.return_value.map.return_value.getInfo.return_value = lista
    res = op_search._search_impl(BBOX, "2024-01-01", "2024-01-31", sf.S2_ID, 30, 10)
    assert res["count"] == 2 and res["scenes"][0]["id"] == "A" and res["scenes"][1]["cloud"] == 11.0


def test_download_directo_sin_zip(tmp_path, monkeypatch):
    monkeypatch.setattr(urllib.request, "urlopen", _urlopen(b"II*\x00solo-tif"))
    out = transfer._download("https://ee.test/x", str(tmp_path / "a" / "b.tif"))
    assert Path(out["output_path"]).read_bytes().startswith(b"II*")


# ----------------------------- tanda A: sensor, descarga, S1, sesion -----------------------------

def test_sensor_se_normaliza_en_servidor_y_generador():
    from atlasgeo_ai.tools import gee_recipes as gr
    assert gr.normalize_sensor("  Sentinel2 ") == "sentinel2"
    assert gr.normalize_sensor("ASSET:users/Ana/MiImagen") == "asset:users/Ana/MiImagen"   # el id conserva mayusculas
    spec = {"sensor": "Sentinel2", "date_start": "2024-01-01", "date_end": "2024-02-01", "index": "NDVI"}
    pt = {"type": "Point", "coordinates": [0, 0]}
    assert "COPERNICUS/S2_SR_HARMONIZED" in gr.to_py(spec, pt)
    assert "users/Ana/MiImagen" in gr.to_js({**spec, "sensor": "ASSET:users/Ana/MiImagen", "index": "",
                                             "bands": ["b1"]}, pt)
    with pytest.raises(ValueError, match="Disponibles: .*sentinel2"):
        gr.to_py({**spec, "sensor": "spot"}, pt)
    p, err = inputs._preset("Sentinel2")
    assert err is None and p["id"] == "COPERNICUS/S2_SR_HARMONIZED"
    assert inputs._preset("ASSET:users/x/Y")[0]["id"] == "users/x/Y"


def test_script_con_sensor_en_mayusculas_y_lang_invalido(monkeypatch):
    from atlasgeo_ai.tools import gee_recipes as gr
    monkeypatch.setattr(gr, "_refresh_graph", lambda: None)
    res = op_script._script_impl(BBOX, "2024-01-01", "2024-02-01", "Sentinel2", "", None, "median", 20, True, 0, lang="py")
    assert "error" not in res and "COPERNICUS" in res["python"]
    bad = op_script._script_impl(BBOX, "2024-01-01", "2024-02-01", "sentinel2", "", None, "median", 20, True, 0, lang="xx")
    assert "lang" in bad["error"]


def test_fetch_lee_el_cuerpo_del_error_y_reintenta_429(monkeypatch):
    import urllib.error
    monkeypatch.setattr(time, "sleep", lambda s: None)
    calls = []

    def opener(url, timeout=0):
        calls.append(url)
        raise urllib.error.HTTPError(url, 400, "Bad Request", {},
                                     io.BytesIO(b'{"error":"Total request size must be <= 50331648 bytes"}'))

    with pytest.raises(RuntimeError, match="Total request size"):
        transfer._fetch("https://ee.test/x", opener=opener)
    assert len(calls) == 1                                                  # 400 no se reintenta

    estado = {"n": 0}

    def flaky(url, timeout=0):
        estado["n"] += 1
        if estado["n"] < 3:
            raise urllib.error.HTTPError(url, 429, "Too Many", {}, io.BytesIO(b"cuota"))
        return _urlopen(b"ok-data")(url, timeout)

    assert transfer._fetch("https://ee.test/x", opener=flaky) == b"ok-data" and estado["n"] == 3


def test_fetch_respeta_el_limite_total():
    with pytest.raises(TimeoutError):
        transfer._fetch("https://ee.test/x", deadline_s=0, opener=_urlopen(b"x"))


def test_sentinel1_filtra_modo_iw_y_polarizacion():
    ee = MagicMock()
    imagery._collection(ee, gr_presets["sentinel1"], "geom", "2024-01-01", "2024-02-01", 30, "DESCENDING")
    filtros = [c.args for c in ee.Filter.eq.call_args_list] + [c.args for c in ee.Filter.listContains.call_args_list]
    assert ("instrumentMode", "IW") in filtros
    assert ("transmitterReceiverPolarisation", "VV") in filtros and ("transmitterReceiverPolarisation", "VH") in filtros
    assert ("orbitProperties_pass", "DESCENDING") in filtros
    assert inputs._check_orbit("descending") == ("DESCENDING", None)
    assert inputs._check_orbit("lateral")[1]


def test_codigo_generado_de_sentinel1_lleva_los_mismos_filtros():
    from atlasgeo_ai.tools import gee_recipes as gr
    spec = {"sensor": "sentinel1", "date_start": "2024-01-01", "date_end": "2024-02-01", "bands": ["vv"],
            "orbit_pass": "ASCENDING"}
    pt = {"type": "Point", "coordinates": [0, 0]}
    assert "instrumentMode" in gr.to_js(spec, pt) and "ASCENDING" in gr.to_js(spec, pt)
    py = gr.to_py(spec, pt)
    assert "listContains" in py and "ASCENDING" in py
    import ast
    ast.parse(py)


def test_indice_por_defecto_solo_en_opticos():
    assert imagery._default_index(gr_presets["sentinel2"], "", None) == "ndvi"
    assert imagery._default_index(gr_presets["sentinel1"], "", None) == ""
    assert imagery._default_index(gr_presets["sentinel2"], "", ["red"]) == ""
    p1 = gr_presets["sentinel1"]
    assert imagery._bands_for(p1, imagery._default_index(p1, "", None), None)[1] is None


def test_asset_propio_aplica_filtro_de_fechas():
    from atlasgeo_ai.tools import gee_recipes as gr
    ee = MagicMock()
    ee.data.getAsset.return_value = {"type": "IMAGE_COLLECTION"}
    imagery._collection(ee, gr.custom_preset("users/a/b"), "geom", "2024-01-01", "2024-02-01", None)
    ee.ImageCollection.return_value.filterBounds.return_value.filterDate.assert_called_once_with(
        "2024-01-01", "2024-02-01")


def test_fecha_de_escena_en_utc_y_limit_saneado(monkeypatch):
    ee, col = _patch_ee(monkeypatch, n=1)
    lista = [{"system:index": "A", "system:time_start": 1704067200000, "CLOUDY_PIXEL_PERCENTAGE": 1.0}]
    col.sort.return_value.limit.return_value.toList.return_value.map.return_value.getInfo.return_value = lista
    res = op_search._search_impl(BBOX, "2024-01-01", "2024-01-31", sf.S2_ID, 30, 0)     # limit 0 -> 50
    assert res["scenes"][0]["date"] == "2024-01-01"
    col.sort.return_value.limit.assert_called_with(50)
    assert inputs._clamp_limit(-3, 500, 5000) == 500 and inputs._clamp_limit(99999, 500, 5000) == 5000


def test_region_geojson_en_utm_da_error_claro():
    utm = ('{"type":"Polygon","coordinates":[[[450000,8830000],[460000,8830000],[460000,8840000],'
           '[450000,8830000]]]}')
    r, err = regions._resolve_region(None, utm, "")
    assert r is None and "WGS84" in err


def test_la_receta_se_guarda_solo_si_la_descarga_funciona(tmp_path, monkeypatch):
    ee, col = _patch_ee(monkeypatch, n=2)
    guardadas = []
    monkeypatch.setattr(imagery, "_save_recipe", lambda spec, r, lang=None: guardadas.append(spec) or {"name": "x"})

    def boom(url, path):
        raise RuntimeError("HTTP 400: boom")

    monkeypatch.setattr(transfer, "_download", boom)
    res = op_composite._composite_impl(BBOX, "2024-01-01", "2024-02-01", "sentinel2", "ndvi", None, "median",
                             20, True, 0, str(tmp_path / "a.tif"), False, "")
    assert "error" in res and guardadas == []


def test_get_ee_reinicializa_si_cambia_el_proyecto(tmp_path, monkeypatch):
    fake = MagicMock()
    monkeypatch.setitem(sys.modules, "ee", fake)
    (tmp_path / "cred").write_text("{}")
    gee_auth.set_project("proyecto-uno-gee")
    assert ee_session._get_ee()[0] is fake and fake.Initialize.call_count == 1
    ee_session._get_ee()
    assert fake.Initialize.call_count == 1                                  # cacheado
    gee_auth.set_project("proyecto-dos-gee")
    ee_session._get_ee()
    assert fake.Initialize.call_count == 2 and fake.Initialize.call_args.kwargs["project"] == "proyecto-dos-gee"
    fake.data.setDeadline.assert_called()


def test_update_config_es_atomico_y_set_script_lang_lo_usa(tmp_path):
    from atlasgeo_ai.tools import gee_recipes as gr
    gee_auth.update_config(otro=1)
    assert gr.set_script_lang("python") == "py"
    cfg = gee_auth.read_config()
    assert cfg["script_lang"] == "py" and cfg["otro"] == 1
    assert not list((tmp_path / "home").glob("*.tmp"))


def test_composite_recorta_cada_escena_al_aoi_antes_de_procesar(tmp_path, monkeypatch):
    ee, col = _patch_ee(monkeypatch)
    comp = col.map.return_value.map.return_value.median.return_value.select.return_value.clip.return_value
    comp.getDownloadURL.return_value = "https://ee.test/dl"
    monkeypatch.setattr(urllib.request, "urlopen", _urlopen(_zip_tif(["x.B.tif", "x.G.tif"])))
    op_composite._composite_impl(BBOX, "2024-01-01", "2024-02-01", "sentinel2", "", None, "median",
                       20, True, 0, str(tmp_path / "a.tif"), False, "")
    clip_fn = col.map.call_args_list[0][0][0]            # primer .map(): el recorte, antes de preparar/enmascarar
    img = clip_fn("escena")
    ee.Image.assert_any_call("escena")
    ee.Image.return_value.clip.assert_called()
    assert img is ee.Image.return_value.clip.return_value
