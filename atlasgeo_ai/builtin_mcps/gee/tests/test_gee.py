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
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))

from atlasgeo_ai.builtin_mcps.gee.engine import dataset, ee_session, inputs, op_search, op_timeseries, regions, transfer  # noqa: E402
import time  # noqa: E402
import urllib.request  # noqa: E402
from atlasgeo_ai.tools import gee_auth  # noqa: E402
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

    monkeypatch.setattr(dataset, "collection", lambda *a, **k: col)
    return ee, col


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


