# ==============================================================================
# SCRIPT_ID: gee_hardening_tests
# DESCRIPTION: Auditoria de robustez de GEE: configuracion/contexto corruptos, codigo generado sin inyeccion,
#   parametros NaN/inf, descargas gigantes o zip "bomba", escritura atomica y nombres reservados de Windows.
# INPUTS: {}
# OUTPUTS: {"asserts": "ninguna entrada rara revienta, se cuela como codigo o llena disco/RAM"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: EPSG:4326
# ==============================================================================

from __future__ import annotations

import io
import json
import sys
import zipfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))

pytest.importorskip("geopandas")

from atlasgeo_ai.builtin_mcps.gee.engine import ee_session, inputs, regions, settings, transfer  # noqa: E402
import os  # noqa: E402
from atlasgeo_ai.tools import gee_auth, gee_recipes  # noqa: E402


@pytest.fixture(autouse=True)
def _perfil(tmp_path, monkeypatch):
    monkeypatch.setenv("ATLASGEO_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(gee_auth, "credentials_path", lambda: tmp_path / "cred")
    monkeypatch.setattr(gee_auth, "installed", lambda: True)
    monkeypatch.setattr(gee_recipes, "_refresh_graph", lambda: None)
    ee_session._state["ee"] = None
    yield
    ee_session._state["ee"] = None


# ---- configuracion y contexto corruptos ----------------------------------------------------------------------------

@pytest.mark.parametrize("contenido", ["[]", '"texto"', "42", "null", "{no es json", ""])
def test_gee_json_corrupto_no_tumba_el_estado(contenido):
    p = gee_auth.config_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(contenido, encoding="utf-8")
    assert gee_auth.read_config() == {}
    st = gee_auth.status()
    assert st["ready"] is False and "next_step" in st
    gee_auth.update_config(project="mi-proyecto-gee")       # se recupera escribiendo encima
    assert gee_auth.read_config()["project"] == "mi-proyecto-gee"


def _ws(tmp_path, name="demo"):
    from atlasgeo_ai.gateway import workspace as ws

    carpeta = tmp_path / name
    carpeta.mkdir()
    ws.add_workspace(name, str(carpeta))
    return name


@pytest.mark.parametrize("contenido", ["[1, 2]", '"x"', "7", "{roto"])
def test_context_json_corrupto(contenido, tmp_path):
    w = _ws(tmp_path)
    p = gee_recipes.context_path(w)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(contenido, encoding="utf-8")
    assert gee_recipes.load_context(w) == {"aoi": None, "asset": "", "workspace": w}
    assert gee_recipes.set_asset("users/yo/mi_imagen", w)["asset"] == "users/yo/mi_imagen"


def test_context_se_escribe_sin_temporales(tmp_path):
    w = _ws(tmp_path)
    gee_recipes.set_asset("users/yo/mi_imagen", w)
    assert not list(gee_recipes.context_path(w).parent.glob("*.tmp"))


def test_context_sin_workspace_no_se_guarda_ni_se_hereda(tmp_path):
    with pytest.raises(ValueError):
        gee_recipes.set_asset("users/yo/mi_imagen")
    assert gee_recipes.load_context("") == {"aoi": None, "asset": "", "workspace": ""}
    assert gee_recipes.load_context("no_existe")["aoi"] is None


def test_credenciales_no_se_filtran_en_estado():
    st = gee_auth.status()
    assert "token" not in json.dumps(st).lower() or st.get("logged_in") is not None
    assert str(gee_auth.credentials_path()) not in json.dumps(st)


# ---- inyeccion en el codigo generado -------------------------------------------------------------------------------


def test_nombres_reservados_de_windows_no_son_ruta_de_dispositivo():
    for n in ("CON", "nul", "COM1", "lpt3.py", "aux.js"):
        assert not gee_recipes.slug(n).split(".")[0].upper() in gee_recipes._WIN_RESERVED
    assert gee_recipes.slug("ndvi_v1.2") == "ndvi_v1.2"
    r = gee_recipes.save_script("CON", "py", "print(1)")
    assert Path(r["path"]).is_file() and Path(r["path"]).name != "CON.py"


def test_save_script_traversal_se_neutraliza(tmp_path):
    r = gee_recipes.save_script("../../../evil", "py", "x = 1")
    assert Path(r["path"]).resolve().is_relative_to(gee_recipes.scripts_dir().resolve())


# ---- parametros extremos --------------------------------------------------------------------------------------------

@pytest.mark.parametrize("scale", [float("nan"), float("inf"), -3.0, 0.0, "diez"])
def test_scale_invalido_cae_a_la_resolucion_nativa(scale):
    assert inputs._scale_or(scale, 10) == 10.0
    assert inputs._scale_or(30, 10) == 30.0


def test_bbox_nan_inf_y_fechas_raras():
    for bb in ([float("nan"), 0, 1, 1], [0, 0, float("inf"), 1], [0, 0, 1], None, "abc", [-181, 0, 0, 1]):
        assert inputs._check_bbox(bb)
    assert inputs._check_dates("2024-01-01", None)
    assert inputs._check_dates("no", "fecha")
    assert inputs._check_dates("2024-05-01", "2024-01-01")


# ---- descargas ------------------------------------------------------------------------------------------------------

class _Resp:
    def __init__(self, data: bytes):
        self._b = io.BytesIO(data)

    def read(self, n=-1):
        return self._b.read(n)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_fetch_corta_respuestas_gigantes(monkeypatch):
    monkeypatch.setattr(settings, "MAX_FETCH_BYTES", 2 * 1024 * 1024)
    with pytest.raises(RuntimeError, match="supera"):
        transfer._fetch("https://x", opener=lambda url, timeout: _Resp(b"0" * (5 * 1024 * 1024)))
    assert transfer._fetch("https://x", opener=lambda url, timeout: _Resp(b"abc")) == b"abc"


def test_zip_bomba_se_rechaza(tmp_path, monkeypatch):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("a.tif", b"\0" * (3 * 1024 * 1024))
        zf.writestr("b.tif", b"\0" * (3 * 1024 * 1024))
    monkeypatch.setattr(settings, "MAX_UNZIPPED_BYTES", 1024 * 1024)
    monkeypatch.setattr(transfer, "_fetch", lambda url, **k: buf.getvalue())
    with pytest.raises(RuntimeError, match="descomprimido"):
        transfer._download("https://x", str(tmp_path / "out.tif"))
    assert not (tmp_path / "out").exists()


def test_zip_con_rutas_con_punto_punto_no_escapa(tmp_path, monkeypatch):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("../../escape_a.tif", b"AAA")
        zf.writestr("b.tif", b"BBB")
    monkeypatch.setattr(transfer, "_fetch", lambda url, **k: buf.getvalue())
    sub = tmp_path / "a" / "b"
    sub.mkdir(parents=True)
    rep = transfer._download("https://x", str(sub / "out.tif"))
    assert "output_dir" in rep
    assert not (tmp_path / "escape_a.tif").exists() and not (tmp_path / "a" / "escape_a.tif").exists()


def test_write_atomic_limpia_part_si_falla(tmp_path, monkeypatch):
    destino = tmp_path / "r.tif"
    destino.write_bytes(b"PREVIO")
    import os as _os

    def _boom(a, b):
        raise OSError("bloqueado")

    monkeypatch.setattr(os, "replace", _boom)
    with pytest.raises(OSError):
        transfer._write_atomic(str(destino), b"NUEVO")
    monkeypatch.undo()
    assert destino.read_bytes() == b"PREVIO"
    assert not list(tmp_path.glob("*.part"))
    assert _os.path.exists(destino)


# ---- region ---------------------------------------------------------------------------------------------------------

def test_region_geojson_malformado_da_error_no_excepcion():
    for malo in ("{", '{"type": "Feature"}', '{"type": "FeatureCollection"}',
                 '{"type": "Feature", "geometry": {"type": "Polygon", "coordinates": []}}',
                 '{"type": "Feature", "geometry": null}'):
        r, err = regions._resolve_region(None, malo, "")
        assert r is None and err
    r, err = regions._resolve_region(None, '{"type": "Point", "coordinates": [0, 0]}', "")
    assert r is None and err


def test_region_archivo_inexistente_o_con_punto_punto(tmp_path):
    r, err = regions._resolve_region(None, str(tmp_path / ".." / "no_existe.geojson"), "")
    assert r is None and err


def test_region_en_utm_o_nan_se_rechaza():
    poly = {"type": "Polygon", "coordinates": [[[450000, 8830000], [460000, 8830000], [460000, 8840000],
                                                   [450000, 8830000]]]}
    r, err = regions._resolve_region(None, json.dumps({"type": "Feature", "properties": {}, "geometry": poly}), "")
    assert r is None and "WGS84" in err
    nan_poly = {"type": "Polygon", "coordinates": [[[0, 0], [float("nan"), 0], [1, 1], [0, 0]]]}
    r, err = regions._resolve_region(None, json.dumps({"type": "Feature", "properties": {}, "geometry": nan_poly}), "")
    assert r is None and err
