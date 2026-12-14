"""Parte de AtlasGeo AI -- QGIS SIN VENTANA: corre en el Python de QGIS (``python-qgis.bat``), sin interfaz.

Lo lanza ``headless.py`` cuando QGIS no esta abierto: lee un pedido JSON ``{"command", "params"}`` por stdin,
lo ejecuta con PyQGIS + Processing y escribe UNA linea ``<MARKER>{json}`` por stdout (QGIS puede imprimir avisos
propios antes). Responde con el mismo formato que el plugin (``plugin_mcp_qgis/server.py``), asi el servidor no distingue:

* ``search_geoprocessing_tools`` / ``get_algorithm_details``: catalogo de algoritmos.
* ``run_processing``: el algoritmo con sus parametros. Sin proyecto abierto no hay capas temporales que pasar al
  siguiente paso: un destino vacio o ``TEMPORARY_OUTPUT`` se escribe en un archivo de ``TEMP_DIR`` y la salida es su
  ruta. No va a la carpeta temporal de Processing porque QGIS la borra al cerrarse, y este proceso se cierra al
  terminar cada pedido.
* ``run_qgis_code``: PyQGIS sobre archivos (sin ``iface`` ni lienzo); los fragmentos fijos del servidor (modelos,
  CRS, tamano de recorte) tambien llegan por aqui.
* ``refresh_atlasgeo_tools``: tools del grupo AtlasGeo-AI cargadas y archivos con error. El grupo se registra al
  arrancar (carpeta en ``ATLASGEO_QGIS_TOOLS_DIR``), asi ``run_processing('atlasgeoai:...')`` tambien funciona aqui.

Solo usa la libreria estandar y PyQGIS: el Python de QGIS no tiene los paquetes del servidor MCP.
"""

import contextlib
import importlib.util
import io
import json
import os
import sys
import tempfile
import traceback
import uuid

MARKER = "@@ATLASGEO_QGIS@@"
_TRACEBACK_CHARS = 1500
_SEARCH_LIMIT = 15
TEMP_DIR = os.path.join(tempfile.gettempdir(), "atlasgeo_qgis_sin_ventana")
TOOLS_ENV = "ATLASGEO_QGIS_TOOLS_DIR"
_PROVIDER_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                              "plugin_mcp_qgis", "atlasgeo_provider.py")


def _jsonable(value):
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    return str(value)


def _start_qgis():
    from qgis.core import QgsApplication

    app = QgsApplication([], False)
    app.initQgis()
    plugins = os.path.join(QgsApplication.prefixPath(), "python", "plugins")
    if plugins not in sys.path:
        sys.path.append(plugins)
    from qgis.analysis import QgsNativeAlgorithms

    if QgsApplication.processingRegistry().providerById("native") is None:
        QgsApplication.processingRegistry().addProvider(QgsNativeAlgorithms())
    from processing.core.Processing import Processing

    Processing.initialize()
    _register_atlasgeo_tools()
    return app


def _provider_module():
    """El mismo atlasgeo_provider.py que usa el plugin (una sola fuente), cargado por ruta. Queda en sys.modules
    con el mismo nombre que en el plugin: el snippet que valida una tool nueva lo busca ahi."""
    spec = importlib.util.spec_from_file_location("atlasgeo_provider", _PROVIDER_FILE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    sys.modules["atlasgeo_provider"] = module
    return module


_ATLASGEO = {"provider": None}       # grupo AtlasGeo-AI registrado en este proceso


def _register_atlasgeo_tools():
    """Grupo AtlasGeo con las tools del perfil (si el servidor indico su carpeta)."""
    folder = os.environ.get(TOOLS_ENV, "").strip()
    if folder:
        _ATLASGEO["provider"] = _provider_module().register(folder)


def refresh_atlasgeo_tools(params):
    """Cada pedido sin ventana arranca un QGIS nuevo: el grupo ya se cargo al iniciar, solo se informa."""
    provider = _ATLASGEO["provider"]
    if provider is None:
        return {"error": f"El grupo AtlasGeo-AI no esta registrado (falta {TOOLS_ENV})"}
    return provider.summary()


def search_geoprocessing_tools(params):
    from qgis.core import QgsApplication

    text = str(params.get("search") or "").lower()
    found = [a for a in QgsApplication.processingRegistry().algorithms() if text in a.displayName().lower()]
    return [{"id": a.id(), "title": a.displayName(), "description_short": a.shortDescription(), "tags": a.tags()}
            for a in found[:_SEARCH_LIMIT]]


def get_algorithm_details(params):
    from qgis.core import QgsApplication

    alg = QgsApplication.processingRegistry().algorithmById(str(params.get("alg_id") or ""))
    if not alg:
        return {"error": "Algorithm not found"}
    return {"id": alg.id(), "name": alg.displayName(),
            "parameters": [{"name": p.name(), "description": p.description(), "type": p.type(),
                            "default_value": _jsonable(p.defaultValue())} for p in alg.parameterDefinitions()]}


def _temp_file(name, extension):
    """Archivo para una salida intermedia: sobrevive al cierre de este proceso para que la use el paso siguiente."""
    folder = os.path.join(TEMP_DIR, uuid.uuid4().hex[:12])
    os.makedirs(folder, exist_ok=True)
    return os.path.join(folder, f"{name}.{extension}").replace("\\", "/")


def run_processing(params):
    import processing
    from qgis.core import (QgsApplication, QgsProcessingContext, QgsProcessingFeedback,
                           QgsProcessingParameterDefinition, QgsProject)

    algorithm = str(params.get("algorithm") or "")
    alg = QgsApplication.processingRegistry().createAlgorithmById(algorithm)
    if alg is None:
        return {"error": f"Processing error: Algorithm '{algorithm}' not found"}
    values = dict(params.get("parameter") or {})
    for dest in alg.destinationParameterDefinitions():
        current = values.get(dest.name())
        required = not (dest.flags() & QgsProcessingParameterDefinition.FlagOptional)
        if current == "TEMPORARY_OUTPUT" or (current is None and required):
            extension = dest.defaultFileExtension() if hasattr(dest, "defaultFileExtension") else ""
            values[dest.name()] = _temp_file(dest.name(), extension) if extension else "TEMPORARY_OUTPUT"
    context = QgsProcessingContext()
    context.setProject(QgsProject.instance())
    feedback = QgsProcessingFeedback()
    try:
        results = processing.run(algorithm, values, context=context, feedback=feedback)
    except Exception as exc:  # noqa: BLE001 - el error de QGIS va tal cual
        return {"error": f"Processing error: {exc}"}
    return {"algorithm": algorithm, "output": _jsonable(results), "mode": "headless"}


def run_qgis_code(params):
    import processing
    from qgis.core import QgsApplication, QgsProject

    namespace = {"QgsProject": QgsProject, "QgsApplication": QgsApplication, "processing": processing,
                 "iface": None, "canvas": None, "_result": None}
    exec("from qgis.core import *", namespace)          # las clases de qgis.core, como en la consola de QGIS
    captured = io.StringIO()
    try:
        with contextlib.redirect_stdout(captured):
            exec(compile(str(params.get("code") or ""), "<run_qgis_code>", "exec"), namespace)
    except (Exception, SystemExit) as exc:  # noqa: BLE001 - el codigo del LLM puede lanzar cualquier error y se devuelve como resultado
        return {"error": f"Error de ejecución: {(str(exc) or type(exc).__name__)}",
                "traceback": traceback.format_exc()[-_TRACEBACK_CHARS:]}
    response = {"status": "success", "mode": "headless"}
    output = captured.getvalue()
    if output:
        response["output"] = output.strip()
    if namespace.get("_result") is not None:
        response["result"] = _jsonable(namespace["_result"])
    if not output and namespace.get("_result") is None:
        response["message"] = "Código ejecutado correctamente"
    return response


# Mismos nombres que los comandos del plugin (headless.COMMANDS; "run_qgis_code" = headless.CODE_COMMAND).
COMMANDS = {
    "search_geoprocessing_tools": search_geoprocessing_tools,
    "get_algorithm_details": get_algorithm_details,
    "run_processing": run_processing,
    "run_qgis_code": run_qgis_code,
    "refresh_atlasgeo_tools": refresh_atlasgeo_tools,
}


def _emit(payload):
    sys.stdout.write("\n" + MARKER + json.dumps(payload, ensure_ascii=False, default=str) + "\n")
    sys.stdout.flush()


def main():
    for stream in (sys.stdin, sys.stdout):
        with contextlib.suppress(AttributeError, ValueError):
            stream.reconfigure(encoding="utf-8")
    try:
        job = json.loads(sys.stdin.read() or "{}")
        handler = COMMANDS.get(job.get("command"))
        if handler is None:
            _emit({"status": "error", "message": f"Comando sin ventana desconocido: {job.get('command')!r}"})
            return
        app = _start_qgis()          # la referencia mantiene viva la aplicacion (y su registro de algoritmos)
        _emit({"status": "success", "result": handler(job.get("params") or {})})
        del app
    except Exception as exc:  # noqa: BLE001 - siempre una respuesta JSON
        _emit({"status": "error", "message": f"{type(exc).__name__}: {exc}",
               "traceback": traceback.format_exc()[-_TRACEBACK_CHARS:]})


if __name__ == "__main__":
    main()
    sys.stdout.flush()
    os._exit(0)          # exitQgis() a veces cuelga o falla al cerrar sin ventana: el resultado ya se escribio
