# ==============================================================================
# SCRIPT_ID: envi_mcp_tests
# DESCRIPTION: Tests del MCP de ENVI. Las pruebas de conversion Python->IDL,
#   parseo de salidas y catalogo NO necesitan ENVI; la de ejecucion real se
#   omite si no hay instalacion (o si ATLASGEO_ENVI_E2E != 1, porque tarda ~25 s).
# INPUTS: {}
# OUTPUTS: {"asserts": "cobertura de server.py"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))

from atlasgeo_ai.builtin_mcps.envi import server as envi  # noqa: E402

HAS_ENVI = envi._find_exe() is not None


def test_idl_input_conversion():
    assert envi._idl_input("ENVIRaster", r"C:\a\b.dat") == "e.OpenRaster('C:/a/b.dat')"
    assert envi._idl_input("ENVIRasterArray", ["a.dat", "b.dat"]) == "[e.OpenRaster('a.dat'),e.OpenRaster('b.dat')]"
    assert envi._idl_input("UInt", 4) == "4L"
    assert envi._idl_input("Double", 2.5) == "2.5d"
    assert envi._idl_input("Boolean", True) == "1b"
    assert envi._idl_input("String", "O'Brien") == "'O''Brien'"
    assert envi._idl_input("DoubleArray", [1, 2]) == "[1L,2L]"
    assert envi._idl_input("ENVIROIArray", ["x"]) is None


def test_parse_lines():
    lines = ["OUT\toutput_raster\tC:/o.dat\t10x20x3", "OUT\tcount\t5", "OUT\tvals\t1.5,2", "DONE"]
    outputs, error, done = envi._parse_lines(lines)
    assert done and error is None
    assert outputs["output_raster"] == {"path": "C:/o.dat", "size_cols_rows_bands": "10x20x3"}
    assert outputs["count"] == 5 and outputs["vals"] == [1.5, 2.0]
    assert envi._parse_lines(["ERR\tboom"])[1] == "boom"


def test_wrap_pro_catches_errors():
    src = envi._wrap_pro("atlasgeo_x", Path("C:/t/o.txt"), ["  print, 1"])
    assert "catch, err" in src and "ENVI(/HEADLESS)" in src and src.strip().endswith("end")


@pytest.mark.skipif(not HAS_ENVI, reason="ENVI no instalado")
def test_catalog_search_and_details():
    r = envi._search_impl("isodata", 5)
    assert r["tasks"][0]["task_name"] == "ISODATAClassification"
    d = envi._details_impl("isodataclassification")
    assert any(p["name"] == "INPUT_RASTER" and p["required"] for p in d["parameters"])
    assert "error" in envi._details_impl("NoExiste")


@pytest.mark.skipif(not HAS_ENVI, reason="ENVI no instalado")
def test_run_validations_without_launching_envi(tmp_path):
    assert "desconocidos" in envi._run_task_impl("ISODATAClassification", {"bogus": 1}, None, False, 10)["error"]
    assert "Faltan" in envi._run_task_impl("ISODATAClassification", {}, None, False, 10)["error"]
    assert "No existe" in envi._run_task_impl("ISODATAClassification", {"input_raster": str(tmp_path / "x.dat")}, None, False, 10)["error"]


@pytest.mark.skipif(not HAS_ENVI or os.getenv("ATLASGEO_ENVI_E2E") != "1", reason="e2e real: ATLASGEO_ENVI_E2E=1")
def test_run_isodata_real(tmp_path):
    raster = Path(envi._envi_home(envi._find_exe())) / "data" / "qb_boulder_msi"
    res = envi._run_task_impl("ISODATAClassification", {"input_raster": str(raster), "number_of_classes": 3, "iterations": 2}, str(tmp_path), False, 600)
    assert res["status"] == "ok" and Path(res["outputs"]["output_raster"]["path"]).exists()


# ---- Sesion persistente ------------------------------------------------------
def test_session_pro_estructura():
    src = envi._session_pro("req_abc", ["  printf, u, 'x'"])
    assert src.startswith("pro req_abc, e, u\n")
    assert "tab = string(9b)" in src and src.rstrip().endswith("end")


def test_loop_pro_atiende_mostrar_y_calculo():
    assert "dsp_*.pro" in envi._LOOP_PRO and "req_*.pro" in envi._LOOP_PRO
    assert "widget_control, ev.id, timer" in envi._LOOP_PRO      # temporizador: la ventana no se congela
    assert "while 1" not in envi._LOOP_PRO                       # sin bucle bloqueante


def test_other_envi_instances_parsea_tasklist(monkeypatch):
    class R:
        stdout = '"envi_idl.exe","4242","Console","1","200,000 K"\n"notepad.exe","7","Console","1","1 K"\n'

    monkeypatch.setattr(envi.os, "name", "nt")
    monkeypatch.setattr(envi.subprocess, "run", lambda *a, **k: R())
    found = envi._other_envi_instances()
    assert found == [{"name": "envi_idl.exe", "pid": 4242}]


def test_ensure_falla_rapido_si_hay_otra_instancia(monkeypatch):
    monkeypatch.setattr(envi, "_other_envi_instances", lambda: [{"name": "envi.exe", "pid": 99}])
    err = envi._Session().ensure(Path("no-importa.exe"))
    assert err and "otra instancia" in err and "99" in err


def test_persistente_por_defecto_y_desactivable(monkeypatch):
    monkeypatch.delenv("ENVI_PERSISTENT", raising=False)
    assert envi._persistent() is True
    monkeypatch.setenv("ENVI_PERSISTENT", "0")
    assert envi._persistent() is False


def test_bucle_recrea_envi_si_el_objeto_es_invalido():
    """Regresion: la ventana cerrada dejaba el proceso vivo con `e` invalido (already_open + OBJ_VALID(e)=0)."""
    assert "if not obj_valid(e) then e = ENVI()" in envi._LOOP_PRO


def test_la_comprobacion_de_validez_devuelve_texto_1_no_un_byte():
    src = Path(envi.__file__).read_text(encoding="utf-8")
    assert "strtrim(string(fix(obj_valid(e))),2)" in src       # strtrim(byte) daria '\x01'


def test_run_body_reabre_y_reintenta_si_la_sesion_se_cerro(monkeypatch):
    calls = {"n": 0}

    class FakeSession:
        def ensure(self, exe):
            return None

        def request(self, name, src, timeout):
            calls["n"] += 1
            return "La sesion de ENVI se cerro durante la tarea." if calls["n"] == 1 else ["DONE"]

    monkeypatch.setattr(envi, "_SESSION", FakeSession())
    monkeypatch.setattr(envi, "_persistent", lambda: True)
    res = envi._run_body(Path("x.exe"), "req_t", ["  printf, u, 'x'"], 5.0)
    assert res.get("lines") == ["DONE"] and calls["n"] == 2


# ---- Capacidades reales, Landsat 9 y avisos de "programando lo que ya es tarea" ------------------
def test_capacidades_avisan_que_flaash_no_es_tarea():
    from atlasgeo_ai.builtin_mcps.envi import server as s

    caps = s._capabilities({"quac": {}, "radiometriccalibration": {}})
    assert caps["tareas_clave"]["atmosferica"]["flaash"] is False
    assert caps["tareas_clave"]["atmosferica"]["quac"] is True
    assert any("FLAASH" in n and "QUAC" in n for n in caps["notas"])
    assert s._version_from_home(Path("C:/Program Files/Harris/ENVI56")) == "5.6"


def test_prepare_landsat_copia_el_mtl_como_landsat8_sin_tocar_el_original(tmp_path):
    from atlasgeo_ai.builtin_mcps.envi import server as s

    mtl = tmp_path / "LC09_L1TP_007066_20240101_20240101_02_T1_MTL.txt"
    mtl.write_text('GROUP = M\n  SPACECRAFT_ID = "LANDSAT_9"\n  FILE_NAME_BAND_1 = "B1.TIF"\nEND_GROUP\n', encoding="utf-8")
    (tmp_path / "B1.TIF").write_bytes(b"x")
    r = s._prepare_landsat_impl(str(mtl))
    assert r["changed"] and "warning" not in r
    assert 'SPACECRAFT_ID = "LANDSAT_8"' in Path(r["mtl_path"]).read_text(encoding="utf-8")
    assert 'LANDSAT_9' in mtl.read_text(encoding="utf-8")            # original intacto
    again = s._prepare_landsat_impl(r["mtl_path"])
    assert again["changed"] is False                                  # ya no es Landsat 9


def test_codigo_idl_con_tarea_existente_o_flaash_devuelve_avisos():
    from atlasgeo_ai.builtin_mcps.envi import server as s

    s._CODE_CALLS["n"] = 0
    hints = s._code_hint("t = ENVITask('QUAC')\nflaash_params = 1", {"quac": {}})
    assert any("run_envi_task" in h for h in hints)
    assert any("FLAASH" in h for h in hints)
    for _ in range(4):
        hints = s._code_hint("a=1", {})
    assert any("llamadas de codigo IDL" in h for h in hints)
