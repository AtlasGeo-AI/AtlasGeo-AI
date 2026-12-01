# Plantilla de una tool de la caja AtlasGeo-AI de ArcGIS Pro (herramienta de una caja de Python).
#
# Reglas para que se pueda guardar y reutilizar:
# * UNA clase por archivo, llamada como la tool (minusculas, numeros y '_'): el mismo nombre que se pasa como
#   script_id a validate_script. Se ejecuta como run_arcpy_tool(toolbox='atlasgeoai', tool_name='<nombre>').
# * Todo lo que cambia entre usos es un parametro de getParameterInfo (capas, campos, distancias, salidas): nada de
#   rutas, fechas ni nombres de capas escritos en el codigo. El `name` de cada parametro es la clave en `params`.
# * Las salidas son parametros con direction="Output" (DEFeatureClass, DERasterDataset, DEFile...).
# * Mensajes con arcpy.AddMessage / AddWarning / AddError; un error se lanza con arcpy.ExecuteError o raise.
# * Guardar: validate_script(server='arcgispro', script_id='<nombre>', script=<codigo>, save=true,
#   test_parameters={...}). Una salida obligatoria sin valor en la prueba se escribe en memory.
import arcpy


class nombre_de_la_tool(object):
    def __init__(self):
        self.label = "Nombre legible de la tool"
        self.group = "Tema"   # opcional: conjunto de herramientas AtlasGeo-AI > Tema (un solo nivel)
        self.description = "Que hace, con que entradas y que devuelve (lo lee AtlasGeo para decidir si la reutiliza)."
        self.canRunInBackground = False

    def getParameterInfo(self):
        in_features = arcpy.Parameter(displayName="Capa de entrada", name="in_features", datatype="GPFeatureLayer",
                                      parameterType="Required", direction="Input")
        out_features = arcpy.Parameter(displayName="Resultado", name="out_features", datatype="DEFeatureClass",
                                       parameterType="Required", direction="Output")
        return [in_features, out_features]

    def execute(self, parameters, messages):
        in_features, out_features = (p.valueAsText for p in parameters)
        count = int(arcpy.management.GetCount(in_features)[0])
        arcpy.management.CopyFeatures(in_features, out_features)
        arcpy.AddMessage("Entidades copiadas: {}".format(count))
