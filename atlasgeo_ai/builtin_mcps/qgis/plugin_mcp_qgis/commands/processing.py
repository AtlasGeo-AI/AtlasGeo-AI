"""Processing: buscar algoritmos, ver sus parametros y ejecutarlos (en segundo plano si el cliente puede esperar)."""

from qgis.core import QgsApplication, QgsMessageLog, QgsProject

from ..qt_compat import enum_member
from ..serialize import jsonable
from ..ui import LOG_TAG, MSG_WARNING

MAX_SEARCH_RESULTS = 15
DEFERRED = object()      # run_processing en segundo plano: el servidor no responde ahora, responde al terminar
TEMPORARY_OUTPUT = "TEMPORARY_OUTPUT"
# Marca de las capas temporales que AtlasGeo paso al proyecto: remove_temporary_layers quita solo estas.
ATLASGEO_TEMP_PROPERTY = "atlasgeo/temporary"


def adopt_temporary_layers(algorithm, results, context) -> dict:
    """Salidas de un algoritmo como {clave: texto}. Las capas TEMPORALES (TEMPORARY_OUTPUT) viven en el contexto
    del algoritmo y se perderian al terminar: se pasan al proyecto y la salida pasa a ser su id, para que el
    siguiente paso las use como INPUT sin escribir nada en disco. Nunca lanza: ante un fallo deja el texto original."""
    out: dict = {}
    base = str(algorithm).split(":")[-1]
    adopted = False
    for key, value in dict(results or {}).items():
        if isinstance(value, str) and context is not None:
            try:
                layer = None
                take = getattr(context, "takeResultLayer", None)
                if take is not None:
                    layer = take(value)
                if layer is None:
                    store = context.temporaryLayerStore()
                    found = store.mapLayer(value)
                    layer = store.takeMapLayer(found) if found is not None else None
                if layer is not None and layer.id() == value:  # solo si el valor ES el id de esa capa
                    layer.setName(f"{base}_{key}")
                    layer.setCustomProperty(ATLASGEO_TEMP_PROPERTY, True)
                    QgsProject.instance().addMapLayer(layer)
                    out[key] = layer.id()
                    adopted = True
                    continue
            except Exception as exc:  # noqa: BLE001 - adoptar es un extra: el resultado original no se pierde
                QgsMessageLog.logMessage(f"No se pudo adoptar la capa temporal '{key}': {exc}", LOG_TAG, MSG_WARNING)
        out[key] = str(value)
    if adopted:
        out["NOTA_temporal"] = (
            "Capa temporal en el proyecto (no hay archivo): usa su id como INPUT del siguiente paso. "
            "Guarda en disco solo el resultado final."
        )
    return out


class ProcessingCommands:
    """Requiere en la clase final: `_jobs` (socket -> feedbacks en curso) y `_active_runs` (tareas vivas)."""

    def search_geoprocessing_tools(self, search: str, **kwargs):
        """Algoritmos de Processing cuyo nombre visible contiene `search`."""
        needle = search.lower()
        found = [a for a in QgsApplication.processingRegistry().algorithms() if needle in a.displayName().lower()]
        return [
            {"id": a.id(), "title": a.displayName(), "description_short": a.shortDescription(), "tags": a.tags()}
            for a in found[:MAX_SEARCH_RESULTS]
        ]

    def get_algorithm_details(self, alg_id, **kwargs):
        """Parametros de un algoritmo (nombre, descripcion, tipo, valor por defecto)."""
        alg = QgsApplication.processingRegistry().algorithmById(alg_id)
        if not alg:
            return {"error": "Algorithm not found"}
        return {
            "id": alg.id(),
            "name": alg.displayName(),
            "parameters": [
                {"name": p.name(), "description": p.description(), "type": p.type(),
                 "default_value": jsonable(p.defaultValue())}
                for p in alg.parameterDefinitions()
            ],
        }

    def run_processing(self, algorithm: str, parameter: dict = None, _reply=None, _client=None, **kwargs):
        """Ejecuta un algoritmo de Processing.

        Con cliente socket corre en un QgsProcessingAlgRunnerTask (hilo de fondo: la UI de QGIS no se congela) y la
        respuesta se envia al terminar. Si el algoritmo no admite hilos (FlagNoThreading) o no hay canal de
        respuesta, corre de forma sincrona.

        Args:
            algorithm: id completo del algoritmo (p. ej. 'native:buffer').
            parameter: parametros con los nombres exactos de get_algorithm_details.
        """
        from qgis.core import (
            QgsProcessingAlgorithm,
            QgsProcessingAlgRunnerTask,
            QgsProcessingContext,
            QgsProcessingFeedback,
            QgsProcessingParameterDefinition,
        )

        alg = QgsApplication.processingRegistry().createAlgorithmById(algorithm)
        if alg is None:
            raise Exception(f"Processing error: Algorithm '{algorithm}' not found")

        # Destinos obligatorios sin valor => salida temporal (paso intermedio), como promete la tool.
        params = dict(parameter or {})
        for dest in alg.destinationParameterDefinitions():
            if dest.name() not in params and not (
                dest.flags() & enum_member(QgsProcessingParameterDefinition, "Flag", "FlagOptional")
            ):
                params[dest.name()] = TEMPORARY_OUTPUT

        context = QgsProcessingContext()
        feedback = QgsProcessingFeedback()
        if QgsProject.instance():
            context.setProject(QgsProject.instance())

        no_threading = bool(alg.flags() & enum_member(QgsProcessingAlgorithm, "Flag", "FlagNoThreading"))
        if _reply is None or _client is None or no_threading:
            return self._run_processing_sync(algorithm, params, context, feedback)

        ok, msg = alg.checkParameterValues(params, context)
        if not ok:
            raise Exception(f"Processing error: invalid parameters: {msg}")

        task = QgsProcessingAlgRunnerTask(alg, params, context, feedback)
        key = id(task)
        self._active_runs[key] = (task, context, feedback)     # vivos hasta terminar (si no, el GC los libera)
        self._jobs.setdefault(_client, []).append(feedback)

        def _release():
            self._active_runs.pop(key, None)
            pending = self._jobs.get(_client)
            if pending is not None:
                if feedback in pending:
                    pending.remove(feedback)
                if not pending:
                    self._jobs.pop(_client, None)

        def _done(successful, results=None):
            # Slot de Qt: nunca debe lanzar y SIEMPRE libera y responde (si no, el cliente se queda esperando).
            _release()
            try:
                if successful:
                    resp = {"status": "success",
                            "result": {"algorithm": algorithm,
                                       "output": adopt_temporary_layers(algorithm, results, context)}}
                else:
                    detail = feedback.htmlLog() if hasattr(feedback, "htmlLog") else ""
                    resp = {"status": "error",
                            "message": "Processing error: algorithm failed" + (f" | log: {detail}" if detail else "")}
            except Exception as exc:  # noqa: BLE001
                resp = {"status": "error", "message": f"Processing error: {exc!s}"}
            try:
                _reply(resp)
            except Exception as exc:  # noqa: BLE001
                QgsMessageLog.logMessage(f"No se pudo responder run_processing: {exc!s}", LOG_TAG, MSG_WARNING)

        try:
            task.executed.connect(_done)
            QgsApplication.taskManager().addTask(task)
        except Exception:
            _release()          # no se pudo encolar: nada queda colgado (el error llega al cliente)
            raise
        return DEFERRED

    def _run_processing_sync(self, algorithm, params, context, feedback) -> dict:
        try:
            try:
                from qgis import processing
            except ImportError:
                import processing
            try:
                results = processing.run(algorithm, params, context=context, feedback=feedback)
            except Exception as exc:
                detail = feedback.htmlLog() if hasattr(feedback, "htmlLog") else ""
                raise RuntimeError(f"{exc}" + (f" | log: {detail}" if detail else "")) from exc
            return {"algorithm": algorithm, "output": adopt_temporary_layers(algorithm, results, context)}
        except Exception as e:
            raise RuntimeError(f"Processing error: {e!s}") from e
