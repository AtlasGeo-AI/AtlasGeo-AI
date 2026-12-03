# Plantilla de una tool de AtlasGeo-AI para Agisoft Metashape (Python 3.9 de Metashape).
#
# Reglas para que se pueda guardar y reutilizar:
# * UNA clase por archivo, llamada como la tool (minusculas, numeros y '_'): el mismo nombre que se pasa como
#   script_id a validate_script. Aparece en el menu AtlasGeo-AI > Tools de Metashape y se ejecuta con
#   run_metashape_tool(tool='<nombre>', params={...}, project=..., chunk=...).
# * `parameters`: todo lo que cambia entre usos (umbrales, rutas de salida, etiquetas...), cada uno con name, type
#   (str, path, int, float, bool), description y, si es opcional, default. Nada escrito a mano en el codigo.
# * Ficha: description (que hace, en una o dos frases), tags (palabras para encontrarla) y la description de cada
#   parametro: es lo que AtlasGeo compara con la tarea para reutilizarla. El usuario puede mejorarlos; al corregir la
#   tool se conservan sus textos. version es opcional.
# * `execute(self, ctx, params)`: ctx.Metashape (el modulo), ctx.doc, ctx.chunk (el chunk del pedido o el activo) y
#   ctx.progress(pct) para informar el avance. Devuelve un dict con el resultado. Un error se lanza con raise.
# * Guardar: validate_script(server='metashape', script_id='<nombre>', script=<codigo>, save=true,
#   test_parameters={..., 'project': 'C:/ruta/proyecto.psx', 'chunk': 'Chunk 1'}). La prueba corre sin ventana con
#   el proyecto en SOLO LECTURA: tu .psx no cambia. `project` y `chunk` no son parametros de la tool.


class nombre_de_la_tool(object):
    label = "Nombre legible de la tool"
    group = "Tema"   # opcional: submenu AtlasGeo-AI > Tools > Tema (un solo nivel)
    description = "Que hace, con que entradas y que devuelve (lo lee AtlasGeo para decidir si la reutiliza)."
    tags = ["palabra", "clave"]   # lo que la tool hace, sin nombres de proyectos ni lugares
    version = "1.0"               # opcional
    writes = False      # True si la tool modifica el proyecto: solo entonces se guarda al terminar
    parameters = [
        {"name": "min_aligned_pct", "type": "float", "default": 80.0,
         "description": "Porcentaje minimo de camaras alineadas para dar el chunk por bueno."},
    ]

    def execute(self, ctx, params):
        chunk = ctx.chunk
        if chunk is None:
            raise ValueError("El proyecto no tiene chunks.")
        cameras = list(chunk.cameras)
        aligned = [camera for camera in cameras if camera.transform is not None]
        ctx.progress(100)
        pct = 100.0 * len(aligned) / len(cameras) if cameras else 0.0
        return {"chunk": chunk.label, "cameras": len(cameras), "aligned": len(aligned),
                "aligned_pct": round(pct, 1), "ok": pct >= params["min_aligned_pct"]}
