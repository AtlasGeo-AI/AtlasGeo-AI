# ==============================================================================
# SCRIPT_ID: envi_mcp_tests
# DESCRIPTION: Tests del MCP de ENVI. Las pruebas de conversion Python->IDL,
#   parseo de salidas y catalogo NO necesitan ENVI; la de ejecucion real se
#   omite si no hay instalacion (o si ATLAS_ENVI_E2E != 1, porque tarda ~25 s).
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

from atlas_ai.builtin_mcps.envi import server as envi  # noqa: E402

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
    src = envi._wrap_pro("atlas_x", Path("C:/t/o.txt"), ["  print, 1"])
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


@pytest.mark.skipif(not HAS_ENVI or os.getenv("ATLAS_ENVI_E2E") != "1", reason="e2e real: ATLAS_ENVI_E2E=1")
def test_run_isodata_real(tmp_path):
    raster = Path(envi._envi_home(envi._find_exe())) / "data" / "qb_boulder_msi"
    res = envi._run_task_impl("ISODATAClassification", {"input_raster": str(raster), "number_of_classes": 3, "iterations": 2}, str(tmp_path), False, 600)
    assert res["status"] == "ok" and Path(res["outputs"]["output_raster"]["path"]).exists()
