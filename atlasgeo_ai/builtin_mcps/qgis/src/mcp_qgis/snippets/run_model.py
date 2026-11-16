# ==============================================================================
# SCRIPT_ID: qgis_snippet_run_model
# DESCRIPTION: Ejecuta un modelo del Disenador de modelos de QGIS (.model3) TAL CUAL con sus entradas (la
#   herramienta qgis_run_model, adaptador de workflows). Rechaza parametros que el modelo no tiene.
# INPUTS: {"model_path": "str ruta .model3", "parameters": "dict {nombre_entrada: valor}"}
# OUTPUTS: {"_result": "dict status/modelo/outputs o error con las entradas validas"}
# DEPENDENCIES: [pyqgis, processing]
# EPSG_TARGET: el de las capas del modelo
# ==============================================================================
# Fragmento FIJO: el servidor antepone `P = {...}` con los parametros y lo ejecuta en QGIS.
P: dict  # noqa: F842 - inyectado por el servidor

import processing  # noqa: E402
from qgis.core import QgsProcessingModelAlgorithm  # noqa: E402

alg = QgsProcessingModelAlgorithm()
if not alg.fromFile(P["model_path"]):
    _result = {"error": f"QGIS no pudo leer el modelo: {P['model_path']}"}
else:
    valid = [d.name() for d in alg.parameterDefinitions()]
    unknown = sorted(set(P["parameters"]) - set(valid))
    if unknown:
        _result = {"error": f"El modelo no tiene las entradas {unknown}.", "entradas_validas": valid}
    else:
        try:
            res = processing.run(alg, P["parameters"])
            outputs = {k: (v if isinstance(v, (str, int, float, bool)) or v is None else str(v))
                       for k, v in (res or {}).items()}
            _result = {"status": "ok", "modelo": alg.displayName() or alg.name(), "output": outputs}
        except Exception as exc:  # noqa: BLE001 - el error de QGIS va tal cual al usuario
            _result = {"error": f"{type(exc).__name__}: {exc}"}
