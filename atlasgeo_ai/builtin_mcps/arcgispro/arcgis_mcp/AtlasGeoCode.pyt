# -*- coding: utf-8 -*-
"""Parte de AtlasGeo AI -- caja de herramientas de Python que el add-in (addin/Module1.cs, accion ``run_code``)
ejecuta DENTRO de ArcGIS Pro para ``run_arcpy_code`` en vivo.

La herramienta ``RunCode`` recibe la ruta de una peticion JSON ``{"code_file", "args", "result_file"}`` que deja
el MCP en ``<perfil AtlasGeo>/arcgis/code/``; ejecuta el codigo con ``code_runner.run`` sobre el proyecto ABIERTO
(``arcpy.mp.ArcGISProject("CURRENT")``) y escribe el resultado en ``result_file``. Si el codigo falla, ademas lo
marca como error de la herramienta para que el add-in lo informe.
"""

import importlib.util
import json
import os

import arcpy

_HERE = os.path.dirname(os.path.abspath(__file__))


def _code_runner():
    """code_runner.py de esta misma carpeta, sin tocar sys.path de la sesion de Pro."""
    spec = importlib.util.spec_from_file_location("atlasgeo_code_runner", os.path.join(_HERE, "code_runner.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Toolbox(object):
    def __init__(self):
        self.label = "AtlasGeo (interno)"   # la caja visible de tools es AtlasGeo-AI.pyt
        self.alias = "atlasgeo"
        self.tools = [RunCode]


class RunCode(object):
    def __init__(self):
        self.label = "Ejecutar codigo de AtlasGeo"
        self.description = "Ejecuta el codigo Python que envia AtlasGeo sobre el proyecto abierto."
        self.canRunInBackground = False

    def getParameterInfo(self):
        request = arcpy.Parameter(displayName="Peticion de AtlasGeo", name="request", datatype="GPString",
                                  parameterType="Required", direction="Input")
        return [request]

    def execute(self, parameters, messages):
        with open(parameters[0].valueAsText, encoding="utf-8") as fh:
            request = json.load(fh)
        with open(request["code_file"], encoding="utf-8") as fh:
            code = fh.read()
        project = arcpy.mp.ArcGISProject("CURRENT")
        outcome = _code_runner().run(code, request.get("args") or {}, arcpy, project=project)
        with open(request["result_file"], "w", encoding="utf-8") as fh:
            json.dump(outcome, fh, ensure_ascii=False, default=str)
        if not outcome.get("ok"):
            arcpy.AddError(outcome.get("error") or "El codigo fallo.")
