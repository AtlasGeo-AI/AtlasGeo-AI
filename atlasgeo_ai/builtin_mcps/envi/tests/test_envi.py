# ==============================================================================
# SCRIPT_ID: envi_mcp_tests
# DESCRIPTION: Tests del MCP de ENVI. Las pruebas de conversion Python->IDL,
#   parseo de salidas y catalogo NO necesitan ENVI; la de ejecucion real se
#   omite si no hay instalacion (o si ATLASGEO_ENVI_E2E != 1, porque tarda ~25 s).
# INPUTS: {}
# OUTPUTS: {"asserts": "cobertura de core/, idl/ y ops/"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))

from atlasgeo_ai.builtin_mcps.envi.core import catalog, install  # noqa: E402
from atlasgeo_ai.builtin_mcps.envi.idl import codegen, results  # noqa: E402
from atlasgeo_ai.builtin_mcps.envi.ops import code, landsat, tasks  # noqa: E402
from atlasgeo_ai.builtin_mcps.envi.session import manager  # noqa: E402

HAS_ENVI = install.find_exe() is not None


def test_idl_input_conversion():
    assert codegen.idl_input("ENVIRaster", r"C:\a\b.dat") == "(e.OpenRaster('C:/a/b.dat'))[0]"
    assert codegen.idl_input("ENVIRasterArray", ["a.dat", "b.dat"]) == "[(e.OpenRaster('a.dat'))[0],(e.OpenRaster('b.dat'))[0]]"
    assert codegen.idl_input("UInt", 4) == "4L"
    assert codegen.idl_input("Double", 2.5) == "2.5d"
    assert codegen.idl_input("Boolean", True) == "1b"
    assert codegen.idl_input("String", "O'Brien") == "'O''Brien'"
    assert codegen.idl_input("DoubleArray", [1, 2]) == "[1L,2L]"
    assert codegen.idl_input("ENVIROIArray", ["x"]) is None


def test_dobles_con_exponente_usan_la_sintaxis_de_idl():
    """Regresion (Prueba10, Landsat TOA): 2.3e-05 se escribia '2.3e-05d', error de sintaxis en IDL."""
    assert codegen.idl_input("DoubleArray", [2.3237e-05, -0.1161]) == "[2.3237d-05,-0.1161d]"
    assert codegen.idl_input("Double", 1e20) == "1d+20"
    assert codegen.idl_input("Double", 2.5) == "2.5d"


def test_tipos_de_envi_que_se_pasan_como_texto():
    """Regresion (Prueba10, NDVI/NBR): SpectralIndex.INDEX es ENVISpectralIndex y se rechazaba."""
    assert codegen.idl_input("ENVISpectralIndex", "Normalized Burn Ratio") == "'Normalized Burn Ratio'"
    assert codegen.idl_input("ENVISpectralIndexArray", ["NDVI", "NBR"]) == "['NDVI','NBR']"
    assert codegen.idl_input("ENVISensorName", "Landsat OLI") == "'Landsat OLI'"


def test_parse_lines():
    lines = ["OUT\toutput_raster\tC:/o.dat\t10x20x3", "OUT\tcount\t5", "OUT\tvals\t1.5,2", "DONE"]
    outputs, error, done = results.parse_lines(lines)
    assert done and error is None
    assert outputs["output_raster"] == {"path": "C:/o.dat", "size_cols_rows_bands": "10x20x3"}
    assert outputs["count"] == 5 and outputs["vals"] == [1.5, 2.0]
    assert results.parse_lines(["ERR\tboom"])[1] == "boom"


def test_pedido_es_una_sentencia_por_linea():
    assert codegen.request_text(["  a = 1", "  printf, u, a"]) == "  a = 1\n  printf, u, a\n"
    with pytest.raises(ValueError):
        codegen.request_text(["a = 1\nspawn, 'x'"])


def test_codigo_libre_une_continuaciones_y_quita_comentarios():
    code = "; comentario\nr = e.OpenRaster('C:/a.dat')\n\nprintf, u, $\nr.NBANDS\nif 1 then begin & a = 1 & endif"
    assert codegen.user_code_lines(code) == [
        "r = e.OpenRaster('C:/a.dat')", "printf, u,  r.NBANDS", "if 1 then begin & a = 1 & endif"]


@pytest.mark.parametrize("code", ["if x then begin\n  a = 1\nendif", "for i=0,3 do begin\n a = i\nendfor",
                                  "pro foo\n  a=1\nend"])
def test_bloques_en_varias_lineas_se_rechazan_con_la_forma_correcta(code):
    with pytest.raises(ValueError, match="UNA linea"):
        codegen.user_code_lines(code)


def test_variable_que_empieza_por_end_no_es_un_bloque():
    assert codegen.user_code_lines("endpoint = 5\nendval = endpoint") == ["endpoint = 5", "endval = endpoint"]


@pytest.mark.skipif(not HAS_ENVI, reason="ENVI no instalado")
def test_catalog_search_and_details():
    r = catalog.search_impl("isodata", 5)
    assert r["tasks"][0]["task_name"] == "ISODATAClassification"
    d = catalog.details_impl("isodataclassification")
    assert any(p["name"] == "INPUT_RASTER" and p["required"] for p in d["parameters"])
    assert "error" in catalog.details_impl("NoExiste")


@pytest.mark.skipif(not HAS_ENVI, reason="ENVI no instalado")
def test_run_validations_without_launching_envi(tmp_path):
    assert "desconocidos" in tasks.run_task_impl("ISODATAClassification", {"bogus": 1}, timeout=10)["error"]
    assert "Faltan" in tasks.run_task_impl("ISODATAClassification", {}, timeout=10)["error"]
    assert "No existe" in tasks.run_task_impl(
        "ISODATAClassification", {"input_raster": str(tmp_path / "x.dat")}, timeout=10)["error"]


@pytest.mark.skipif(not HAS_ENVI or os.getenv("ATLASGEO_ENVI_E2E") != "1", reason="e2e real: ATLASGEO_ENVI_E2E=1")
def test_run_isodata_real(tmp_path):
    raster = Path(install.envi_home(install.find_exe())) / "data" / "qb_boulder_msi"
    res = tasks.run_task_impl("ISODATAClassification", {"input_raster": str(raster), "number_of_classes": 3,
                                                        "iterations": 2}, output_dir=str(tmp_path), timeout=600)
    assert res["status"] == "ok" and Path(res["outputs"]["output_raster"]["path"]).exists()


# ---- Ejecutable: idlrt.exe (como el acceso directo de ENVI), nunca el IDL Workbench ----------------------
def test_find_exe_usa_idlrt_y_no_el_workbench(tmp_path, monkeypatch):
    """envi_idl.exe abre el IDL Workbench (la 'segunda ventana de codigo'): se usa idlrt.exe de la misma carpeta."""
    bindir = tmp_path / "ENVI56" / "IDL88" / "bin" / "bin.x86_64"
    bindir.mkdir(parents=True)
    (bindir / "envi_idl.exe").write_bytes(b"")
    (bindir / install.RUNNER).write_bytes(b"")
    monkeypatch.setenv("ENVI_IDL_EXE", str(bindir / "envi_idl.exe"))
    assert install.find_exe() == bindir / install.RUNNER
    monkeypatch.delenv("ENVI_IDL_EXE")
    monkeypatch.setenv("ENVI_HOME", str(tmp_path / "ENVI56"))
    exe = install.find_exe()
    assert exe == bindir / install.RUNNER
    assert install.envi_home(exe) == tmp_path / "ENVI56"
    assert install.envi_rt_sav(exe) == tmp_path / "ENVI56" / "IDL88" / "lib" / "hook" / "envi_rt.sav"


def test_carpeta_de_extensiones_del_usuario_por_version(monkeypatch, tmp_path):
    monkeypatch.delenv("ENVI_USER_EXTENSIONS_DIR", raising=False)
    d = install.user_extensions_dir(Path("C:/Program Files/Harris/ENVI56"))
    assert d is not None and d.parts[-3:] == (".idl", "envi", "extensions5_6")
    monkeypatch.setenv("ENVI_USER_EXTENSIONS_DIR", str(tmp_path))
    assert install.user_extensions_dir(Path("C:/x/ENVI56")) == tmp_path
    monkeypatch.delenv("ENVI_USER_EXTENSIONS_DIR")
    assert install.user_extensions_dir(Path("C:/x/raro")) is None


# ---- Sesion ------------------------------------------------------------------------------------------------
def test_persistente_por_defecto_y_desactivable(monkeypatch):
    monkeypatch.delenv("ENVI_PERSISTENT", raising=False)
    assert manager.persistent() is True
    monkeypatch.setenv("ENVI_PERSISTENT", "0")
    assert manager.persistent() is False


def test_la_comprobacion_de_validez_devuelve_texto_1_no_un_byte():
    from atlasgeo_ai.builtin_mcps.envi.ops import session_ops

    src = Path(session_ops.__file__).read_text(encoding="utf-8")
    assert "strtrim(string(fix(obj_valid(e))),2)" in src       # strtrim(byte) daria '\x01'


def test_run_body_reabre_y_reintenta_si_la_sesion_se_cerro(monkeypatch):
    calls = {"n": 0}

    class FakeSession:
        def ensure(self, exe):
            return None

        def request(self, name, src, timeout):
            calls["n"] += 1
            return manager.CLOSED_MSG if calls["n"] == 1 else ["DONE"]

    monkeypatch.setattr(manager, "SESSION", FakeSession())
    monkeypatch.setattr(manager, "persistent", lambda: True)
    res = manager.run_body(Path("x.exe"), ["printf, u, 'x'"], 5.0)
    assert res == {"lines": ["DONE"], "elapsed_s": res["elapsed_s"]} and calls["n"] == 2


def test_run_body_gui_va_delante_en_la_cola(monkeypatch):
    names = []

    class FakeSession:
        def ensure(self, exe):
            return None

        def request(self, name, src, timeout):
            names.append(name)
            return ["DONE"]

    monkeypatch.setattr(manager, "SESSION", FakeSession())
    monkeypatch.setattr(manager, "persistent", lambda: True)
    manager.run_body(Path("x.exe"), ["a = 1"], 5.0, gui=True)
    manager.run_body(Path("x.exe"), ["a = 1"], 5.0)
    assert names[0].startswith("dsp_") and names[1].startswith("req_") and names[0][4:] != names[1][4:]


def test_modo_headless_recibe_el_pedido_ya_armado(monkeypatch):
    llamadas = []
    monkeypatch.setattr(manager, "persistent", lambda: False)
    monkeypatch.setattr(manager.headless, "run", lambda exe, name, text, timeout: llamadas.append((name, text)) or {"lines": []})
    manager.run_body(Path("x.exe"), ["a = 1", "printf, u, a"], 5.0)
    assert llamadas[0][0].startswith("req_") and llamadas[0][1] == "a = 1\nprintf, u, a\n"


# ---- Capacidades reales, Landsat 9 y avisos de "programando lo que ya es tarea" ------------------
def test_capacidades_avisan_que_flaash_no_es_tarea():
    caps = catalog.capabilities({"quac": {}, "radiometriccalibration": {}})
    assert caps["tareas_clave"]["atmosferica"]["flaash"] is False
    assert caps["tareas_clave"]["atmosferica"]["quac"] is True
    assert any("FLAASH" in n and "QUAC" in n for n in caps["notas"])
    assert install.version_from_home(Path("C:/Program Files/Harris/ENVI56")) == "5.6"


def test_prepare_landsat_copia_el_mtl_como_landsat8_sin_tocar_el_original(tmp_path):
    mtl = tmp_path / "LC09_L1TP_007066_20240101_20240101_02_T1_MTL.txt"
    mtl.write_text('GROUP = M\n  SPACECRAFT_ID = "LANDSAT_9"\n  FILE_NAME_BAND_1 = "B1.TIF"\nEND_GROUP\n', encoding="utf-8")
    (tmp_path / "B1.TIF").write_bytes(b"x")
    r = landsat.prepare_landsat_impl(str(mtl))
    assert r["changed"] and "warning" not in r
    assert 'SPACECRAFT_ID = "LANDSAT_8"' in Path(r["mtl_path"]).read_text(encoding="utf-8")
    assert 'LANDSAT_9' in mtl.read_text(encoding="utf-8")            # original intacto
    again = landsat.prepare_landsat_impl(r["mtl_path"])
    assert again["changed"] is False                                  # ya no es Landsat 9


def test_run_idl_code_rechaza_bloques_multilinea_sin_ejecutar(monkeypatch):
    monkeypatch.setattr(install, "need_exe", lambda: (Path("idlrt.exe"), None))
    monkeypatch.setattr(manager, "run_body", lambda *a, **k: pytest.fail("no debe ejecutarse"))
    res = code.run_code_impl("if 1 then begin\n a = 1\nendif", 10)
    assert res["status"] == "error" and "UNA linea" in res["error"]


def test_codigo_idl_con_tarea_existente_o_flaash_devuelve_avisos():
    code.reset_code_calls()
    hints = code.code_hint("t = ENVITask('QUAC')\nflaash_params = 1", {"quac": {}})
    assert any("run_envi_task" in h for h in hints)
    assert any("FLAASH" in h for h in hints)
    for _ in range(4):
        hints = code.code_hint("a=1", {})
    assert any("llamadas de codigo IDL" in h for h in hints)


def test_server_expone_las_mismas_tools():
    import asyncio

    from atlasgeo_ai.builtin_mcps.envi import server

    names = {t.name for t in asyncio.run(server.mcp.list_tools())}
    assert names == {"envi_check", "search_envi_tasks", "get_envi_task_details", "run_envi_task",
                     "prepare_landsat_for_envi", "run_idl_code", "envi_display", "envi_open_session", "envi_run_model",
                     "envi_close_session"}
