# ==============================================================================
# Ningun nombre de tool debe estar en dos MCP builtin: el router guarda un dict plano nombre->servidor y,
# si hay duplicado, "gana la ultima registrada" (asi zoom_to_layer de QGIS acabo enrutado a ArcGIS Pro).
# Las excepciones deliberadas (mismo nombre y parametros en ambos) se listan aqui de forma explicita.
# ==============================================================================
from collections import defaultdict

from atlasgeo_ai.tools.capabilities import discover_tools

# Compartidas a proposito (misma firma en QGIS y ArcGIS Pro; ver gateway/server.py y write_guard.py).
COMPARTIDAS = {"export_layers_to_gpkg"}


def test_no_hay_tools_duplicadas_entre_servidores_salvo_las_declaradas():
    por_nombre: dict[str, list[str]] = defaultdict(list)
    for servidor, nombres in discover_tools().items():
        for nombre in nombres:
            por_nombre[nombre].append(servidor)
    duplicadas = {n: s for n, s in por_nombre.items() if len(s) > 1 and n not in COMPARTIDAS}
    assert not duplicadas, f"tools expuestas por mas de un MCP (el router elegiria una al azar): {duplicadas}"
