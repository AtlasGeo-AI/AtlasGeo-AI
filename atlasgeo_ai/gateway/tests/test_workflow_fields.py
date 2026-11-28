# ==============================================================================
# SCRIPT_ID: workflow_fields_tests
# DESCRIPTION: Presentacion de los campos en el editor de workflows: ocultos, avanzados, codigo, opciones cerradas y
#   a que se puede enlazar cada campo; y que las listas de opciones sigan coincidiendo con su servidor.
# INPUTS: {}
# OUTPUTS: {"asserts": "pistas ui/link/enum por campo"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import re
from pathlib import Path

from atlasgeo_ai.gateway import workflow_catalog, workflow_fields as wf

MCPS = Path(__file__).resolve().parents[2] / "builtin_mcps"


def _schema(**props):
    return {"type": "object", "properties": props, "required": list(props)}


def test_campos_de_gee_run_code_para_un_usuario():
    sch = wf.with_field_ui("gee_run_code", _schema(code={"type": "string"}, lang={"type": "string"},
                                                   region={"type": "string"}, edit={"type": "boolean"},
                                                   save={"type": "boolean"}, workspace={"type": "string"},
                                                   timeout={"type": "number"}))
    p = sch["properties"]
    assert (p["code"]["ui"], p["code"]["link"]) == ("code", "none")
    assert p["lang"]["enum"] == ["py", "js"] and p["lang"]["labels"]["js"] == "JavaScript" and p["lang"]["link"] == "inputs"
    assert {k for k, v in p.items() if v.get("ui") == "hidden"} == {"edit", "save", "workspace"}
    assert p["timeout"]["ui"] == "advanced" and p["region"]["link"] == "all"
    assert "edit" not in sch["required"] and "code" in sch["required"]


def test_confirmaciones_ocultas_y_booleanos_solo_como_entrada():
    p = wf.with_field_ui("db_save_layers", _schema(confirm_destructive={"type": "boolean"}, db={"type": "string"}))["properties"]
    assert p["confirm_destructive"]["ui"] == "hidden" and p["db"]["link"] == "all"
    assert wf.field_ui("classify_ground", "allow_geographic", {"type": "boolean"})["link"] == "inputs"
    assert wf.field_ui("db_migrate", "target", {"type": "string"}).get("ui") is None      # destino de la migracion: visible


def test_las_opciones_coinciden_con_su_servidor():
    """Cada valor de FIELD_CHOICES aparece en el codigo del servidor que define la tool (aviso si alguien lo cambia)."""
    sources = {p: p.read_text(encoding="utf-8", errors="ignore") for p in MCPS.rglob("*.py") if "tests" not in p.parts}
    for tool, fields in wf.FIELD_CHOICES.items():
        owner = next((p for p, text in sources.items() if re.search(rf"def {tool}\(", text)), None)
        assert owner is not None, tool
        server_dir = next(parent for parent in owner.parents if parent.parent == MCPS)
        text = "\n".join(t for p, t in sources.items() if server_dir in p.parents)
        for field, hint in fields.items():
            for value in hint["enum"]:
                assert re.search(rf"['\"]{re.escape(value)}['\"]", text), f"{tool}.{field}: '{value}'"


def test_formulario_dinamico_pregunta_opciones_al_ejecutar():
    params = workflow_catalog.normalize_details("run_envi_task", {"parameters": [
        {"name": "METHOD", "type": "string", "choice_list": ["a", "b"]}, {"name": "INPUT_RASTER", "type": "ENVIRaster"}]})
    assert {p["name"]: p["link"] for p in params} == {"METHOD": "inputs", "INPUT_RASTER": "all"}
    assert "gee_run_code" not in workflow_catalog.ALGORITHM_ARGS          # su codigo va primero; el script guardado es opcional
    saved = workflow_catalog.lookup(workflow_catalog.LOOKUP_RECIPE, "agua")["items"]
    assert any(i["id"] == "gee_water_mask" and i["group"] == "Receta de fabrica" for i in saved)


def test_la_paleta_solo_ofrece_herramientas_de_procesamiento():
    assert workflow_catalog.in_palette("run_processing") and workflow_catalog.in_palette("gee_export")
    assert workflow_catalog.in_palette("gee_run_code")                                   # caja de codigo
    for assistant_only in ("find_tool_for_task", "buscar_en_cerebro", "log_execution", "job_confirmation",
                           "gee_status", "search_geoprocessing_tools", "workspace_list"):
        assert not workflow_catalog.in_palette(assistant_only), assistant_only


def test_claves_del_export_de_un_script():
    from atlasgeo_ai.gateway import workflow_catalog as wc

    js = "var x = 1;\nvar EXPORT = {\n  ndvi: ndvi,  // raster\n  'agua': f({a: 1}),\n  rgb: img.select(['B4', 'B3'])\n};"
    assert wc.export_dict_keys(js) == ["ndvi", "agua", "rgb"]                  # solo el primer nivel
    assert wc.export_dict_keys('EXPORT = {"ndvi": a, "ndwi": b}') == ["ndvi", "ndwi"]
    assert wc.export_dict_keys("var EXPORT = ndvi;") == [] and wc.export_dict_keys("") == []
    assert "No se pudo leer" in wc.export_keys(code_file="C:/no/existe.js")["message"]


def test_paso_sin_ningun_elemento_hecho_falla():
    from atlasgeo_ai.tools import recipe_runner as rr

    assert "ningun elemento" in rr.item_errors({"loaded": [], "errors": [{"path": "x", "error": "no existe"}]})
    assert rr.item_errors({"loaded": ["a"], "errors": [{"error": "b"}]}) is None      # parcial: queda hecho con aviso
    assert rr.item_errors({"errors": ["x"]}) is None                                  # tool sin lista de hechos
    assert rr.item_errors({"loaded": []}) is None
