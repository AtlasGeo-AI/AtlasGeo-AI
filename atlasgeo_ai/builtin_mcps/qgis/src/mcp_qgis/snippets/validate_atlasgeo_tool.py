# ==============================================================================
# SCRIPT_ID: qgis_snippet_validate_atlasgeo_tool
# DESCRIPTION: Valida una tool del grupo AtlasGeo-AI antes de instalarla: la carga como algoritmo de Processing (misma
#   regla que el grupo: una clase QgsProcessingAlgorithm con name() = nombre del archivo), la ejecuta con los
#   parametros de prueba y devuelve su ficha (parametros y salidas declarados).
# INPUTS: {"path": "str .py en una carpeta temporal", "parameters": "dict parametros de prueba"}
# OUTPUTS: {"_result": "dict status/name/display_name/description/parameters/outputs/result o error"}
# DEPENDENCIES: [pyqgis, processing]
# EPSG_TARGET: n/a
# ==============================================================================
# Fragmento FIJO: el servidor antepone `P = {...}` con los parametros y lo ejecuta en QGIS.
import sys
from pathlib import Path

import processing
from qgis.core import QgsProcessingContext, QgsProcessingFeedback, QgsProcessingParameterDefinition

P: dict  # noqa: F842 - inyectado por el servidor
TEMPORARY = "TEMPORARY_OUTPUT"


def describe(definition):
    return {"name": definition.name(), "description": definition.description(), "type": definition.type(),
            "optional": bool(definition.flags() & QgsProcessingParameterDefinition.FlagOptional),
            "default": None if definition.defaultValue() is None else str(definition.defaultValue())}


provider_module = sys.modules.get("atlasgeo_provider")
if provider_module is None:
    _result = {"error": "el grupo AtlasGeo-AI no esta cargado en QGIS: activa (o reinstala) el plugin de AtlasGeo"}
else:
    loaded, problem = provider_module.load_algorithm(Path(P["path"]))
    if problem:
        _result = {"error": problem}
    else:
        alg = loaded.create()
        values = dict(P["parameters"])
        inputs = [d for d in alg.parameterDefinitions() if not d.isDestination()]
        missing = [d.name() for d in inputs if not (d.flags() & QgsProcessingParameterDefinition.FlagOptional)
                   and d.name() not in values and d.defaultValue() is None]
        unknown = sorted(set(values) - {d.name() for d in alg.parameterDefinitions()})
        if missing or unknown:
            _result = {"error": "parametros de prueba incompletos o desconocidos", "missing": missing,
                       "unknown": unknown, "parameters": [describe(d) for d in inputs]}
        else:
            for dest in alg.destinationParameterDefinitions():
                values.setdefault(dest.name(), TEMPORARY)
            context = QgsProcessingContext()
            context.setProject(QgsProject.instance())  # noqa: F821
            result = processing.run(alg, values, context=context, feedback=QgsProcessingFeedback())
            _result = {
                "status": "ok", "name": alg.name(), "display_name": alg.displayName(), "group": alg.group(),
                "description": alg.shortHelpString() or alg.shortDescription() or alg.displayName(),
                "parameters": [describe(d) for d in inputs],
                "outputs": [{"name": o.name(), "description": o.description(), "type": o.type()}
                            for o in alg.outputDefinitions()],
                "result": {k: str(v) for k, v in result.items()},
            }
