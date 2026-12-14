"""Parte de AtlasGeo AI -- MCP de ArcGIS Pro.

Paquete original de AtlasGeo AI (sin dependencias ni codigo de terceros) que
expone operaciones de geoprocesamiento de ArcGIS Pro (arcpy) como tools MCP.

Arquitectura de dos capas (ver docstrings de cada modulo para el detalle):

* ``server.py``  (Layer A) -- servidor MCP stdio (FastMCP). Nunca importa
  ``arcpy`` directamente, por lo que puede arrancar en cualquier maquina sin
  ArcGIS Pro instalado.
* ``worker.py``  (Layer B) -- unico modulo que importa ``arcpy``. Se lanza
  como subprocess (un worker nuevo por cada job) usando el interprete de
  Python declarado en la variable de entorno ``ARCPY_PYTHON_PATH``.
* ``bridge.py``  -- puente async entre las dos capas (lanza el subprocess,
  envia el job por stdin como JSON, lee el resultado JSON por stdout).
* Las rutas de archivo de cada tool pasan por ``builtin_mcps/path_guard.PathGuard`` (comun con QGIS):
  solo valen las raices de ``ARCGIS_MCP_ALLOWED_ROOTS`` y las carpetas de los workspaces registrados.
"""
