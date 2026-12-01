# Fragmento FIJO de AtlasGeo (no lo escribe el LLM): ejecuta una tool de la caja AtlasGeo-AI DENTRO de la sesion
# abierta de ArcGIS Pro (lo corre run_code del puente) y anade al mapa activo las salidas que existen.
# Recibe ARGS = {"toolbox", "alias", "tool", "params"}; code_runner aporta PROJECT y MAP.
import arcpy

toolbox = arcpy.ImportToolbox(ARGS["toolbox"], ARGS["alias"])
result = getattr(toolbox, ARGS["tool"])(**ARGS["params"])
outputs = [str(result.getOutput(i)) for i in range(result.outputCount)]
active_map = globals().get("MAP")      # code_runner lo define cuando hay proyecto abierto
added = []
if active_map is not None:
    for value in outputs:
        if value and arcpy.Exists(value):
            try:
                active_map.addDataFromPath(value)
                added.append(value)
            except Exception:  # noqa: BLE001 - una salida que no es capa (tabla, numero) no se anade al mapa
                pass
_result = {"tool": ARGS["tool"], "outputs": outputs, "added_to_map": added, "messages": result.getMessages()}
