"""Toolbox AtlasGeo-AI de RustGIS: las tools reutilizables como un plugin de proceso de RustGIS.

La carpeta ``~/.atlasgeo/tools/rustgis/`` ES el plugin ``atlasgeoai``: un ``main.py`` que solo llama a ``host.main``
(con el Python de AtlasGeo), el ``plugin.json`` que AtlasGeo regenera con las tools y un ``.py`` por tool.
- ``tools``: la forma de una tool, su carga y sus parametros.
- ``host``: el protocolo de RustGIS (una linea JSON de pedido, lineas de log/progreso y el resultado).
- ``plugin``: el manifiesto, la instalacion en RustGIS y su estado.
"""
