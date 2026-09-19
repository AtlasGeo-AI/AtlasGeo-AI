# -*- coding: utf-8 -*-
"""Toolbox de Python para ArcGIS Pro: "Atlas AI > Cargar capas de Atlas".

arcpy fuera de Pro no puede tocar la ventana abierta ("CURRENT" solo existe DENTRO de Pro). Este
toolbox es el puente: Atlas deja las capas pedidas por el LLM en una cola (queue.json) y esta
herramienta, ejecutada dentro de tu sesion, las anade al mapa activo.

Uso: Catalogo > Toolboxes > Add Toolbox... > AtlasBridge.pyt > "Cargar capas de Atlas" (doble clic).
"""

import json
import os

import arcpy

QUEUE_PATH = r"__QUEUE_PATH__"
LAS_EXTS = (".las", ".laz", ".zlas")


class Toolbox(object):
    def __init__(self):
        self.label = "Atlas AI"
        self.alias = "atlas"
        self.tools = [CargarCapas]


class CargarCapas(object):
    def __init__(self):
        self.label = "Cargar capas de Atlas"
        self.description = "Anade al mapa activo las capas que el LLM dejo en la cola de Atlas."
        self.canRunInBackground = False   # dentro del proceso de Pro: asi "CURRENT" funciona

    def getParameterInfo(self):
        return []

    def execute(self, parameters, messages):
        if not os.path.isfile(QUEUE_PATH):
            messages.addMessage("La cola de Atlas esta vacia.")
            return
        with open(QUEUE_PATH, encoding="utf-8") as fh:
            queue = json.load(fh)
        aprx = arcpy.mp.ArcGISProject("CURRENT")
        added = 0
        for item in queue.get("items", []):
            target = aprx.activeMap
            if item.get("map"):
                named = aprx.listMaps(item["map"])
                target = named[0] if named else aprx.createMap(item["map"])
            if target is None:
                maps = aprx.listMaps()
                target = maps[0] if maps else aprx.createMap("Mapa")
            names = item.get("layer_names") or []
            for i, path in enumerate(item.get("paths", [])):
                try:
                    source = path
                    if path.lower().endswith(LAS_EXTS):
                        folder = os.path.join(aprx.homeFolder, "lasd")
                        os.makedirs(folder, exist_ok=True)
                        source = os.path.join(folder, os.path.splitext(os.path.basename(path))[0] + ".lasd")
                        if not os.path.isfile(source):
                            arcpy.management.CreateLasDataset(path, source)
                    layer = target.addDataFromPath(source)
                    if i < len(names) and names[i]:
                        layer.name = names[i]
                    added += 1
                    messages.addMessage("Capa anadida: " + layer.name)
                except Exception as exc:  # una capa mala no detiene las demas
                    messages.addWarningMessage("No se pudo anadir " + path + ": " + str(exc))
        os.remove(QUEUE_PATH)
        messages.addMessage("Listo: %d capa(s) anadidas desde Atlas." % added)
