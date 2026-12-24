"""run_qgis_code: Python del LLM dentro de QGIS (el servidor MCP ya lo reviso antes de enviarlo)."""

import contextlib
import io
import sys
import traceback

from qgis.core import (
    QgsApplication,
    QgsCategorizedSymbolRenderer,
    QgsClassificationEqualInterval,
    QgsClassificationJenks,
    QgsClassificationQuantile,
    QgsFillSymbol,
    QgsGraduatedSymbolRenderer,
    QgsLineSymbol,
    QgsMarkerSymbol,
    QgsProject,
    QgsRendererCategory,
    QgsRendererRange,
    QgsSingleSymbolRenderer,
    QgsStyle,
    QgsSymbol,
)
from qgis.PyQt.QtGui import QColor

TRACEBACK_CHARS = 1500
# Clases que el codigo puede usar sin importarlas (simbologia y clasificacion son lo mas frecuente).
_PRELOADED = {
    "QgsProject": QgsProject,
    "QgsApplication": QgsApplication,
    "QgsGraduatedSymbolRenderer": QgsGraduatedSymbolRenderer,
    "QgsCategorizedSymbolRenderer": QgsCategorizedSymbolRenderer,
    "QgsSingleSymbolRenderer": QgsSingleSymbolRenderer,
    "QgsRendererRange": QgsRendererRange,
    "QgsRendererCategory": QgsRendererCategory,
    "QgsSymbol": QgsSymbol,
    "QgsFillSymbol": QgsFillSymbol,
    "QgsLineSymbol": QgsLineSymbol,
    "QgsMarkerSymbol": QgsMarkerSymbol,
    "QgsClassificationJenks": QgsClassificationJenks,
    "QgsClassificationQuantile": QgsClassificationQuantile,
    "QgsClassificationEqualInterval": QgsClassificationEqualInterval,
    "QgsStyle": QgsStyle,
    "QColor": QColor,
}


class CodeCommands:
    def run_qgis_code(self, code: str, **kwargs):
        """Ejecuta `code` con iface, canvas, processing y las clases de _PRELOADED a mano. Lo impreso vuelve en
        `output`; asignar `_result` devuelve datos estructurados."""
        try:
            iface_obj = getattr(sys.modules.get("qgis.utils"), "iface", None)
            namespace = {
                **_PRELOADED,
                "iface": iface_obj,
                "canvas": iface_obj.mapCanvas() if iface_obj else None,
                "processing": sys.modules.get("processing"),
                "_result": None,
            }
            captured = io.StringIO()
            with contextlib.redirect_stdout(captured):
                # Ejecucion PyQGIS intencional en el proceso de QGIS para acceder a iface y al proyecto.
                # El cliente autenticado es de confianza. La revision del MCP no constituye un sandbox.
                exec(code, namespace)  # nosec B102
            output = captured.getvalue()
            result = namespace.get("_result")

            response = {"status": "success"}
            if output:
                response["output"] = output.strip()
            if result is not None:
                response["result"] = result
            if not output and result is None:
                response["message"] = "Código ejecutado correctamente"
            return response
        except (Exception, SystemExit) as e:  # noqa: BLE001 - el codigo del LLM puede lanzar cualquier error y se devuelve como resultado
            # SystemExit (sys.exit()/quit() en el codigo del LLM) no debe cerrar ni tumbar QGIS.
            return {"error": f"Error de ejecución: {(str(e) or type(e).__name__)}",
                    "traceback": traceback.format_exc()[-TRACEBACK_CHARS:]}
