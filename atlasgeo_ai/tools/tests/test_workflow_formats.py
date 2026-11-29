# ==============================================================================
# SCRIPT_ID: workflow_formats_tests
# DESCRIPTION: Workflows de QGIS (.model3), ArcGIS Pro (.atbx/.tbx) y ENVI Modeler (.model): deteccion por
#   contenido, pasos en orden de dependencias, entradas, validacion, adaptadores del gateway (argumentos, registro
#   de la corrida), IDL generado para ENVI, worker de ArcGIS con arcpy simulado y busqueda de carpetas soltadas.
# INPUTS: {}
# OUTPUTS: {"asserts": "tools/workflow_formats.py, adaptadores y /api/locate-dir"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import asyncio
import json
import zipfile
from pathlib import Path

import pytest

from atlasgeo_ai.tools import config_store, workflow_formats as formats, workflows

MODEL3 = """<!DOCTYPE model>
<Option type="Map">
  <Option type="Map" name="children">
    <Option type="Map" name="native:clip_2">
      <Option type="bool" value="true" name="active"/>
      <Option type="QString" value="native:clip" name="alg_id"/>
      <Option type="QString" value="Recortar" name="description"/>
      <Option type="Map" name="params">
        <Option type="List" name="INPUT">
          <Option type="Map"><Option type="QString" value="native:buffer_1" name="child_id"/>
            <Option type="QString" value="OUTPUT" name="output_name"/><Option type="int" value="1" name="source"/>
          </Option>
        </Option>
      </Option>
      <Option type="Map" name="outputs">
        <Option type="Map" name="Recorte"><Option type="QString" value="Recorte" name="name"/></Option>
      </Option>
    </Option>
    <Option type="Map" name="native:buffer_1">
      <Option type="bool" value="true" name="active"/>
      <Option type="QString" value="native:buffer" name="alg_id"/>
      <Option type="QString" value="Buffer" name="description"/>
      <Option type="Map" name="params"/>
    </Option>
  </Option>
  <Option type="QString" value="cuencas" name="model_name"/>
  <Option type="Map" name="parameterDefinitions">
    <Option type="Map" name="rios">
      <Option type="QString" value="rios" name="name"/><Option type="QString" value="vector" name="parameter_type"/>
      <Option type="QString" value="Rios" name="description"/><Option type="int" value="0" name="flags"/>
    </Option>
    <Option type="Map" name="zona">
      <Option type="QString" value="zona" name="name"/><Option type="int" value="8" name="flags"/>
    </Option>
  </Option>
</Option>
"""

ENVI_MODEL = {
    "schema": "envimodel_1.0",
    "nodes": [
        {"envitask": {"name": "ClassificationSmoothing"}, "name": "task_2", "type": "task"},
        {"envitask": {"name": "ISODATAClassification"}, "name": "task_1", "type": "task",
         "static_input": {"number_of_classes": 5}},
        {"name": "view_1", "type": "view"},
        {"name": "parameters_1", "type": "inputparameters",
         "parameters": [{"name": "INPUT_RASTER", "type": "ENVIRASTER"}]},
    ],
    "edges": [
        {"from_node": "task_1", "from_parameters": ["output_raster"], "to_node": "task_2",
         "to_parameters": ["input_raster"]},
        {"from_node": "task_2", "from_parameters": ["output_raster"], "to_node": "view_1",
         "to_parameters": ["input_raster"]},
        {"from_node": "parameters_1", "from_parameters": ["input_raster"], "to_node": "task_1",
         "to_parameters": ["input_raster"]},
    ],
}


def _task(name: str, extra: list[dict] | None = None) -> dict:
    return {"name": name, "parameters": [
        {"name": "INPUT_RASTER", "type": "ENVIRaster", "direction": "INPUT", "required": True},
        {"name": "OUTPUT_RASTER", "type": "ENVIRaster", "direction": "OUTPUT", "required": True,
         "uri_param": "OUTPUT_RASTER_URI"},
        {"name": "OUTPUT_RASTER_URI", "type": "ENVIURI", "direction": "INPUT", "required": False},
        *(extra or [])]}


CATALOG = {"isodataclassification": _task("ISODATAClassification",
                                          [{"name": "NUMBER_OF_CLASSES", "type": "Int", "direction": "INPUT"}]),
           "classificationsmoothing": _task("ClassificationSmoothing")}


def _atbx(path: Path, tools: dict[str, dict]) -> Path:
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("toolbox.content", json.dumps({"alias": "mio", "toolsets": {"<root>": {
            "tools": [f"{n}:{n}.tool" for n in tools]}}}))
        for name, params in tools.items():
            z.writestr(f"{name}.tool/tool.content", json.dumps({"type": "ModelTool", "params": params}))
            z.writestr(f"{name}.tool/tool.model", json.dumps({"processes": [{"system_tool": "analysis.Buffer"},
                                                                            {"system_tool": "analysis.Clip"}]}))
    return path


@pytest.fixture()
def recetas(tmp_path, monkeypatch):
    monkeypatch.setenv("ATLASGEO_HOME", str(tmp_path / "perfil"))
    monkeypatch.setattr(config_store, "CONFIG_PATH", tmp_path / "perfil" / "atlasgeo_config.json")
    (tmp_path / "cuencas.model3").write_text(MODEL3, encoding="utf-8")
    (tmp_path / "clasificar.model").write_text(json.dumps(ENVI_MODEL), encoding="utf-8")
    _atbx(tmp_path / "caja.atbx", {
        "Inundacion": {"dem": {"datatype": {"type": "DERasterDataset"}},
                       "salida": {"direction": "out", "datatype": {"type": "DEFeatureClass"}},
                       "umbral": {"type": "optional", "datatype": {"type": "GPDouble"}}},
        "Pendientes": {}})
    (tmp_path / "vieja.tbx").write_bytes(b"\xd0\xcf\x11\xe0" + b"\0" * 64)
    (tmp_path / "otro.xml").write_text("<cosas/>", encoding="utf-8")
    (tmp_path / "otro.model").write_text("{}", encoding="utf-8")
    return tmp_path


def test_deteccion_por_contenido(recetas):
    t = recetas
    assert formats.software_of(t / "cuencas.model3") == "qgis"
    assert formats.software_of(t / "clasificar.model") == "envi"
    assert formats.software_of(t / "caja.atbx") == "arcgis"
    assert formats.software_of(t / "vieja.tbx") == "arcgis"
    for no in ("otro.xml", "otro.model"):
        assert formats.software_of(t / no) is None


def test_pasos_en_orden_de_dependencias_y_entradas(recetas):
    q = formats.read(recetas / "cuencas.model3", "qgis")
    assert [p["paso"] for p in q["pasos"]] == ["native:buffer", "native:clip"]      # el clip usa la salida del buffer
    assert {e["nombre"]: e["opcional"] for e in q["entradas"]} == {"rios": False, "zona": True}
    assert q["modelo"] == "cuencas" and q["salidas"] == [{"nombre": "Recorte", "paso": "native:clip_2"}]
    e = formats.read(recetas / "clasificar.model", "envi")
    assert [p["paso"] for p in e["pasos"]] == ["ISODATAClassification", "ClassificationSmoothing"]
    assert e["entradas"][0]["nombre"] == "INPUT_RASTER" and not e["nodos_no_soportados"]
    a = formats.read(recetas / "caja.atbx", "arcgis")
    assert [p["paso"] for p in a["pasos"]] == ["Inundacion", "Pendientes"]
    assert a["pasos"][0]["procesos"] == ["analysis.Buffer", "analysis.Clip"]
    assert "no lee sus pasos" in formats.read(recetas / "vieja.tbx", "arcgis")["nota"]
    with pytest.raises(formats.FormatError, match="circular"):
        formats.topo_order({"a": {"b"}, "b": {"a"}})


def test_validacion_de_entradas_y_herramienta(recetas):
    for archivo in ("cuencas.model3", "clasificar.model", "caja.atbx", "vieja.tbx"):
        assert workflows.add(str(recetas / archivo))["estado"] == "ok"
    res = workflows.validate("cuencas")
    assert not res["valido"] and res["entradas_obligatorias"] == ["rios"]
    assert workflows.validate("cuencas", parametros={"rios": "D:/rios.shp"})["valido"]
    res = workflows.validate("caja")
    assert not res["valido"] and "varias herramientas" in res["problemas"][0]
    assert workflows.validate("caja", parametros={"dem": "x", "salida": "y"}, herramienta="Inundacion")["valido"]
    assert "no tiene la herramienta" in workflows.validate("caja", herramienta="Nada")["problemas"][0]
    assert workflows.validate("vieja")["valido"]                          # .tbx: se ejecuta aunque no se lea
    assert workflows.validate("clasificar", parametros={"INPUT_RASTER": "a.dat"})["valido"]
    roto = dict(ENVI_MODEL, nodes=ENVI_MODEL["nodes"] + [{"name": "it", "type": "iterator"}])
    (recetas / "roto.model").write_text(json.dumps(roto), encoding="utf-8")
    workflows.add(str(recetas / "roto.model"))
    assert "iterator" in " ".join(workflows.validate("roto", parametros={"INPUT_RASTER": "a"})["problemas"])


def test_adaptadores_del_gateway(recetas, monkeypatch):
    from atlasgeo_ai.gateway import local_tools, workspace

    for archivo in ("cuencas.model3", "clasificar.model", "caja.atbx"):
        workflows.add(str(recetas / archivo))
    monkeypatch.setattr(workspace, "focus_workspace", lambda: None)

    class Router:
        def __init__(self, reply):
            self.reply, self.calls = reply, []

        async def call_tool(self, name, args):
            self.calls.append((name, args))
            return {"isError": False, "content": [{"type": "text", "text": json.dumps(self.reply)}]}

    ok = Router({"status": "ok", "output": {"Recorte": "D:/w/r.gpkg"}})
    res = asyncio.run(local_tools._handle_workflow_run(ok, {"nombre": "cuencas", "parametros": {"rios": "D:/r.shp"}}))
    assert not res.get("isError")
    assert ok.calls == [("qgis_run_model", {"model_path": str(recetas / "cuencas.model3"),
                                            "parameters": {"rios": "D:/r.shp"}})]
    assert workflows.last_run("cuencas")["estado"] == "done"
    falla = Router({"status": "error", "error": "capa vacia"})
    asyncio.run(local_tools._handle_workflow_run(falla, {"nombre": "clasificar", "parametros": {"INPUT_RASTER": "a"},
                                                         "output_dir": "D:/s"}))
    assert falla.calls[0] == ("envi_run_model", {"model": str(recetas / "clasificar.model"),
                                                 "params": {"INPUT_RASTER": "a"}, "output_dir": "D:/s"})
    assert workflows.last_run("clasificar")["estado"] == "error" and "capa vacia" in workflows.last_run("clasificar")["error"]
    sin = Router({})
    res = asyncio.run(local_tools._handle_workflow_run(sin, {"nombre": "caja"}))
    assert res["isError"] and "varias herramientas" in res["content"][0]["text"] and not sin.calls
    asyncio.run(local_tools._handle_workflow_run(sin, {"nombre": "caja", "herramienta": "Pendientes"}))
    assert sin.calls[0] == ("arcgis_run_model", {"toolbox": str(recetas / "caja.atbx"), "tool": "Pendientes",
                                                 "params": {}})
    val = json.loads(asyncio.run(local_tools._handle_workflow_run(sin, {"nombre": "cuencas", "solo_validar": True}))
                     ["content"][0]["text"])
    assert val["entradas_obligatorias"] == ["rios"] and len(sin.calls) == 1


def test_idl_del_modelo_de_envi(tmp_path):
    from atlasgeo_ai.builtin_mcps.envi.ops import models
    from atlasgeo_ai.builtin_mcps.envi.ops.tasks import _Rejected

    raster = tmp_path / "s2.dat"
    raster.write_bytes(b"x")
    body, finals = models.model_body(ENVI_MODEL, {"INPUT_RASTER": str(raster)}, CATALOG, tmp_path / "out", "clasif",
                                     False)
    text = "\n".join(body)
    assert body[0] == "t1 = ENVITask('ISODATAClassification')"
    assert "t1.NUMBER_OF_CLASSES = 5L" in text and "t1.INPUT_RASTER = (e.OpenRaster(" in text
    assert "t2.INPUT_RASTER = t1.OUTPUT_RASTER" in text                     # la salida pasa a la siguiente tarea
    assert text.index("t1.Execute") < text.index("t2.INPUT_RASTER")
    assert finals == [str(tmp_path / "out" / "clasif_task_2_raster.dat")]   # solo la tarea final guarda en disco
    assert "t1.OUTPUT_RASTER_URI" not in text and "t = t2" in text
    with pytest.raises(_Rejected, match="Falta la entrada"):
        models.model_body(ENVI_MODEL, {}, CATALOG, tmp_path, "c", False)
    with pytest.raises(_Rejected, match="no tiene las entradas"):
        models.model_body(ENVI_MODEL, {"INPUT_RASTER": str(raster), "OTRA": 1}, CATALOG, tmp_path, "c", False)
    with pytest.raises(_Rejected, match="no existe en este ENVI"):
        models.model_body(ENVI_MODEL, {"INPUT_RASTER": str(raster)}, {}, tmp_path, "c", False)


def test_carpeta_soltada_se_encuentra_por_nombre_y_contenido(tmp_path, monkeypatch):
    from atlasgeo_ai.views.webui.routes import pickers

    for base in ("a", "b/c"):
        d = tmp_path / base / "Vuelo"
        d.mkdir(parents=True)
        (d / "IMG_0001.JPG").write_bytes(b"")
    (tmp_path / "b" / "c" / "Vuelo" / "IMG_0002.JPG").write_bytes(b"")
    monkeypatch.setattr(pickers, "_locate_roots", lambda: [(tmp_path, 4)])
    both = pickers.locate_dir("vuelo", ["IMG_0001.JPG"])
    assert len(both) == 2
    one = pickers.locate_dir("Vuelo", ["IMG_0001.JPG", "IMG_0002.JPG"])
    assert one == [str(tmp_path / "b" / "c" / "Vuelo").replace("\\", "/")]
    assert pickers.locate_dir("Nada", []) == []
