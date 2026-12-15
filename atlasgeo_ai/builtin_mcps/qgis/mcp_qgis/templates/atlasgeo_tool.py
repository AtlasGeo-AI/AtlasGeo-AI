# Plantilla de una tool del grupo AtlasGeo-AI (Caja de herramientas de Processing de QGIS).
#
# Reglas para que se pueda guardar y reutilizar:
# * UNA sola clase QgsProcessingAlgorithm por archivo; name() devuelve el nombre de la tool (minusculas, numeros y
#   '_'), el mismo que se pasa como script_id a validate_script. Su id sera atlasgeoai:<nombre>.
# * Todo lo que cambia entre usos es un parametro en initAlgorithm (capas, campos, distancias, rutas de salida):
#   nada de rutas, fechas ni ids de capas escritos en el codigo.
# * Las salidas son parametros de destino (FeatureSink, RasterDestination, FileDestination...): asi run_processing
#   las escribe donde se le pida y las carga en el mapa.
# * Ficha: shortHelpString() (que hace, en una o dos frases), tags() (palabras para encontrarla)
#   y la descripcion de cada parametro: es lo que AtlasGeo compara con la tarea para reutilizarla. El usuario puede
#   mejorarlos; al corregir la tool se conservan sus textos. VERSION es opcional.
# * Informa el avance con feedback y respeta feedback.isCanceled() en los bucles.
# * Guardar: validate_script(server='qgis', script_id='<nombre>', script=<codigo>, save=true,
#   test_parameters={...}). Reutilizar: run_processing(algorithm='atlasgeoai:<nombre>', parameter={...}).
from qgis.core import (
    QgsFeatureSink,
    QgsProcessing,
    QgsProcessingAlgorithm,
    QgsProcessingParameterFeatureSink,
    QgsProcessingParameterFeatureSource,
)


class NombreDeLaTool(QgsProcessingAlgorithm):
    VERSION = "1.0"           # opcional
    INPUT = "INPUT"
    OUTPUT = "OUTPUT"

    def name(self):
        return "nombre_de_la_tool"

    def displayName(self):
        return "Nombre legible de la tool"

    def group(self):
        return "Tema"           # opcional: AtlasGeo-AI > Tema (un solo nivel); sin estos dos metodos va suelta

    def groupId(self):
        return "tema"

    def shortHelpString(self):
        return "Que hace, con que entradas y que devuelve (lo lee AtlasGeo para decidir si la reutiliza)."

    def tags(self):
        return ["palabra", "clave"]   # lo que la tool hace, sin nombres de capas ni lugares

    def createInstance(self):
        return NombreDeLaTool()

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterFeatureSource(
            self.INPUT, "Capa de entrada", [QgsProcessing.SourceType.TypeVectorAnyGeometry]))
        self.addParameter(QgsProcessingParameterFeatureSink(self.OUTPUT, "Resultado"))

    def processAlgorithm(self, parameters, context, feedback):
        source = self.parameterAsSource(parameters, self.INPUT, context)
        sink, dest_id = self.parameterAsSink(parameters, self.OUTPUT, context, source.fields(), source.wkbType(),
                                             source.sourceCrs())
        total = source.featureCount() or 1
        for i, feature in enumerate(source.getFeatures()):
            if feedback.isCanceled():
                break
            sink.addFeature(feature, QgsFeatureSink.Flag.FastInsert)
            feedback.setProgress(100 * i / total)
        return {self.OUTPUT: dest_id}
