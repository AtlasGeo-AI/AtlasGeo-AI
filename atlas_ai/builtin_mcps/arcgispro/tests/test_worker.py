"""Prueba la logica de despacho de worker.py (Layer B) con un modulo arcpy
FALSO, sin necesitar ArcGIS Pro instalado. worker.py nunca importa arcpy a
nivel de modulo, asi que sus funciones de despacho reciben el modulo arcpy
(real o falso) como parametro explicito y se pueden probar directamente.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

from arcgis_mcp import worker

# Cargado con un nombre de modulo distinto de "arcpy" (y sin tocar sys.path)
# a proposito: si lo registrasemos como sys.modules["arcpy"], contaminaria
# otros tests de la misma sesion de pytest (p.ej. test_server_import.py, que
# verifica que 'arcpy' NO este importado) porque pytest importa todos los
# modulos de test durante la fase de coleccion, antes de ejecutar nada.
_FAKE_ARCPY_PATH = Path(__file__).resolve().parent / "fixtures" / "fake_arcpy_env" / "arcpy.py"
_spec = importlib.util.spec_from_file_location("tests_fake_arcpy_module", _FAKE_ARCPY_PATH)
fake_arcpy = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fake_arcpy)  # type: ignore[union-attr]


def test_validate_identifier_accepts_simple_names():
    assert worker.validate_identifier("management", "toolbox") == "management"
    assert worker.validate_identifier("CreateFeatureclass", "tool_name") == "CreateFeatureclass"


@pytest.mark.parametrize(
    "bad_value",
    ["__class__", "__globals__", "os.system", "a b", "", "1abc", None, "a.b.c"],
)
def test_validate_identifier_rejects_dangerous_names(bad_value):
    with pytest.raises(worker.ArcpyDispatchError):
        worker.validate_identifier(bad_value, "toolbox")


def test_run_generic_tool_dispatches_to_fake_arcpy():
    # GetCount devuelve un objeto tipo arcpy.Result (con .getOutput()), no un
    # int pelado: coerce_result lo aplana a {"output_0": ..., "repr": ...}
    # para que sea serializable a JSON conservando la info util.
    result = worker.run_generic_tool(
        fake_arcpy,
        {
            "toolbox": "management",
            "tool_name": "GetCount",
            "params": {"in_rows": "roads"},
        },
    )
    assert result == {"output_0": 42, "repr": "Result<42>"}


def test_run_generic_tool_rejects_unknown_toolbox():
    with pytest.raises(worker.ArcpyDispatchError):
        worker.run_generic_tool(
            fake_arcpy, {"toolbox": "__class__", "tool_name": "x", "params": {}}
        )


def test_run_generic_tool_rejects_missing_tool():
    with pytest.raises(worker.ArcpyDispatchError):
        worker.run_generic_tool(
            fake_arcpy, {"toolbox": "management", "tool_name": "DoesNotExist", "params": {}}
        )


def test_run_generic_tool_wraps_arcpy_failures():
    with pytest.raises(worker.ArcpyExecutionError):
        worker.run_generic_tool(
            fake_arcpy, {"toolbox": "management", "tool_name": "Boom", "params": {}}
        )


def test_run_generic_tool_wraps_bad_kwargs_as_dispatch_error():
    with pytest.raises(worker.ArcpyDispatchError):
        worker.run_generic_tool(
            fake_arcpy,
            {"toolbox": "management", "tool_name": "Copy", "params": {"unexpected_kw": 1}},
        )


def test_list_toolbox_members_top_level():
    result = worker.list_toolbox_members(fake_arcpy, {})
    assert "management" in result["toolboxes"]
    assert "analysis" in result["toolboxes"]
    assert "mp" in result["toolboxes"]


def test_list_toolbox_members_specific_toolbox():
    result = worker.list_toolbox_members(fake_arcpy, {"toolbox": "management"})
    assert result["toolbox"] == "management"
    assert "CreateFeatureclass" in result["members"]


def test_curated_create_feature_class():
    result = worker.curated_create_feature_class(
        fake_arcpy,
        {"out_path": "C:/gis/data.gdb/roads", "geometry_type": "POLYLINE"},
    )
    assert "roads" in result["output_0"]


def test_curated_buffer_and_clip_roundtrip():
    buffered = worker.curated_buffer_features(
        fake_arcpy,
        {"in_path": "roads.shp", "out_path": "roads_buf.shp", "distance": "50 Meters"},
    )
    assert buffered["output_0"] == "roads_buf.shp"

    clipped = worker.curated_clip_features(
        fake_arcpy,
        {"in_path": "roads.shp", "clip_path": "aoi.shp", "out_path": "clipped.shp"},
    )
    assert clipped["output_0"] == "clipped.shp"


def test_curated_list_map_layers():
    result = worker.curated_list_map_layers(fake_arcpy, {"project_path": "proj.aprx"})
    assert result["maps"][0]["map"] == "Map"
    layer_names = {layer["name"] for layer in result["maps"][0]["layers"]}
    assert layer_names == {"roads", "parcels"}


def test_curated_export_layout():
    result = worker.curated_export_layout(
        fake_arcpy,
        {
            "project_path": "proj.aprx",
            "layout_name": "Layout1",
            "out_path": "out.pdf",
            "out_format": "pdf",
        },
    )
    assert result == {"exported_to": "out.pdf", "format": "PDF"}


def test_curated_export_layout_rejects_unknown_format():
    with pytest.raises(worker.ArcpyDispatchError):
        worker.curated_export_layout(
            fake_arcpy,
            {
                "project_path": "proj.aprx",
                "layout_name": "Layout1",
                "out_path": "out.xyz",
                "out_format": "XYZ",
            },
        )


def test_process_job_success_envelope():
    job = {
        "action": "run_generic_tool",
        "params": {"toolbox": "management", "tool_name": "GetCount", "params": {"in_rows": "x"}},
    }
    envelope = worker.process_job(fake_arcpy, job)
    assert envelope == {"ok": True, "result": {"output_0": 42, "repr": "Result<42>"}}


def test_process_job_unknown_action_envelope():
    envelope = worker.process_job(fake_arcpy, {"action": "does_not_exist"})
    assert envelope["ok"] is False
    assert envelope["error"]["type"] == "UnknownAction"


def test_process_job_never_raises_on_internal_error():
    # 'params' falta la clave requerida 'in_path' -> KeyError interno del handler,
    # debe volver como envelope de error, nunca como excepcion sin capturar.
    envelope = worker.process_job(
        fake_arcpy, {"action": "curated:copy_dataset", "params": {}}
    )
    assert envelope["ok"] is False
    assert envelope["error"]["type"] == "KeyError"
