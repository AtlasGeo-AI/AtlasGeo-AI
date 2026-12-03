"""Plantilla de una tool de AtlasGeo-AI para RustGIS.

Reglas:
- Una sola clase, llamada EXACTAMENTE como el archivo (y como el script_id con que se guarda).
- `parameters`: lista de {name, kind, label, description, default?, choices?, extensions?}. `kind` es un tipo de
  parametro de RustGIS: layer, vectorLayer, polygonLayer, pointLayer, field, numericField, number, text,
  choice (con `choices`), bool, file. Sin `default` el parametro es obligatorio.
- `execute(self, ctx, params)`: una capa llega por su NOMBRE en params; sus entidades (GeoJSON, en EPSG:4326) con
  `ctx.features(nombre)`. `ctx.log(texto)` y `ctx.progress(texto)` informan del avance.
- Devuelve {"layers": [{"name", "geojson"}], "tables": [...], "messages": [...]} (RustGIS anade las capas al
  mapa) o un texto. Solo biblioteca estandar de Python: las coordenadas estan en grados; para medir distancias o
  areas usa una formula geodesica o proyecta a UTM.
- Ficha: `description` (que hace, en una o dos frases), `tags` (palabras para encontrarla) y la description de
  cada parametro: es lo que AtlasGeo compara con la tarea para reutilizarla. El usuario puede mejorarlos; al
  corregir la tool se conservan sus textos. `version` es opcional.
- Nada escrito a mano dentro (rutas, nombres de capa, umbrales): todo lo variable es un parametro.
- Todas las tools van en Plugins > AtlasGeo-AI: la caja de plugins de RustGIS no admite grupos.
"""


class nombre_de_la_tool:
    label = "Nombre visible de la tool"
    description = "Que hace la tool en una frase."
    tags = ["palabra", "clave"]   # lo que la tool hace, sin nombres de capas ni lugares
    version = "1.0"               # opcional
    parameters = [
        {"name": "capa", "kind": "vectorLayer", "label": "Capa de entrada", "description": "Capa a resumir"},
        {"name": "campo", "kind": "field", "label": "Campo", "description": "Campo por el que se agrupa"},
        {"name": "minimo", "kind": "number", "label": "Minimo", "description": "Grupos con menos se omiten",
         "default": 1},
    ]

    def execute(self, ctx, params):
        conteo = {}
        for feature in ctx.features(params["capa"]):
            clave = (feature.get("properties") or {}).get(params["campo"])
            conteo[clave] = conteo.get(clave, 0) + 1
        filas = sorted((str(k), n) for k, n in conteo.items() if n >= params["minimo"])
        ctx.log(f"{len(filas)} grupos")
        return {"messages": [f"{clave}: {n}" for clave, n in filas]}
