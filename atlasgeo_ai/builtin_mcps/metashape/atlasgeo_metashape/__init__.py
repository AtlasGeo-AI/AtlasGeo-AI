"""Codigo de AtlasGeo que corre DENTRO de Agisoft Metashape (Python 3.9 embebido, modulo `Metashape`).

No importa nada de `atlasgeo_ai`: se copia tal cual a la carpeta de scripts de Metashape (puente en vivo) y se
ejecuta con `metashape.exe -r` (headless). Toda la logica es un despachador de operaciones con nombre
(`dispatch.run`) que reciben un pedido JSON y devuelven un resultado JSON.
"""

RUNTIME_VERSION = "1.0.3"   # = session/bridge.py BRIDGE_VERSION
