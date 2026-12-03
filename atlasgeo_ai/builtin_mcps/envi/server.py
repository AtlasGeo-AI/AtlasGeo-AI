# ==============================================================================
# SCRIPT_ID: envi_mcp_server
# DESCRIPTION: Servidor MCP de ENVI (teledeteccion, Harris/NV5). NO reimplementa algoritmos: expone el catalogo
#   nativo de ENVITask (~240 tareas: clasificacion, indices, pansharpening, atmosferica, cambios...) con el mismo
#   enfoque de QGIS/ArcGIS: buscar -> ver parametros -> ejecutar. Trabaja en TU ventana de ENVI si tiene la
#   extension AtlasGeo Bridge (como el add-in de ArcGIS Pro); si no hay ENVI abierto, abre uno. La logica vive en
#   core/ (instalacion, catalogo), idl/ (codigo IDL), session/ (puente y sesion) y ops/ (cada tool).
# INPUTS: {"task_name": "str nombre ENVITask", "params": "dict parametros de la tarea"}
# OUTPUTS: {"dict": "parametros de salida de la tarea (rutas de raster/vector, valores)"}
# DEPENDENCIES: [ENVI 5.6+ con licencia (idlrt.exe + extension compilada bridge/dist/atlasgeo_bridge.sav)]
# EPSG_TARGET: dynamic (lo define cada tarea/raster de entrada)
# ==============================================================================
"""Servidor MCP de ENVI.

Autodetecta la instalacion (`C:/Program Files/{Harris,NV5,Exelis}/ENVI*`) o usa `ENVI_HOME` (carpeta ENVI56) /
`ENVI_IDL_EXE` (un ejecutable de IDL88/bin/bin.x86_64) del `.env`. Sesion:
- **conectado**: tu ENVI con la extension AtlasGeo Bridge (`atlasgeo envi install-extension`) atiende los pedidos.
- **lanzado**: si no hay ENVI abierto, AtlasGeo lo abre como su acceso directo (sin IDL Workbench) con el mismo puente.
- `ENVI_PERSISTENT=0`: modo headless (un ENVI sin ventana por llamada).
Los pedidos son sentencias IDL de una linea que la extension ejecuta con EXECUTE: ENVI corre en modo runtime y no
puede compilar .pro.
"""

from __future__ import annotations

import asyncio
from typing import Any

from mcp.types import ToolAnnotations

from atlasgeo_ai.builtin_mcps.envi.core.catalog import details_impl, search_impl
from atlasgeo_ai.builtin_mcps.envi.ops.code import run_code_impl
from atlasgeo_ai.builtin_mcps.envi.ops.display import display_impl
from atlasgeo_ai.builtin_mcps.envi.ops import models
from atlasgeo_ai.builtin_mcps.envi.ops.landsat import prepare_landsat_impl
from atlasgeo_ai.builtin_mcps.envi.ops.session_ops import check_impl, close_session_impl, open_session_impl
from atlasgeo_ai.builtin_mcps.envi.ops.tasks import run_task_impl
from atlasgeo_ai.builtin_mcps.server_kit import AtlasGeoFastMCP

mcp = AtlasGeoFastMCP("envi", "ENVI-Server")


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
async def envi_check() -> dict[str, Any]:
    """Comprueba que ENVI esta instalado (ruta, version, tareas del catalogo) y como esta la sesion: `conectado`
    (tu ventana con AtlasGeo Bridge), `lanzado` (abierta por AtlasGeo) o `ninguno`, y si la extension esta
    instalada. Ejecutala primero. Requiere ENVI_HOME o ENVI_IDL_EXE en .env solo si no se autodetecta."""
    return await asyncio.to_thread(check_impl)


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
async def search_envi_tasks(query: str, limit: int = 15) -> dict[str, Any]:
    """Busca tareas nativas de ENVI (ENVITask) por nombre, etiqueta o descripcion (ej. "ndvi",
    "clasificacion", "pansharpening", "isodata", "change detection"; en ingles funciona mejor).
    Equivalente a `search_geoprocessing_tools` de QGIS. Usa `task_name` en get_envi_task_details / run_envi_task."""
    return await asyncio.to_thread(search_impl, query, max(1, min(limit, 50)))


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
async def get_envi_task_details(task_name: str) -> dict[str, Any]:
    """Parametros de una tarea ENVI: nombre, tipo, entrada/salida, requerido, defecto, rango y opciones.
    Equivalente a `get_algorithm_details` de QGIS. Llamala antes de run_envi_task."""
    return await asyncio.to_thread(details_impl, task_name)


@mcp.tool()
async def run_envi_task(
    task_name: str,
    params: dict[str, Any] | None = None,
    output_dir: str | None = None,
    overwrite: bool = False,
    timeout: float = 900.0,
    show: bool = True,
) -> dict[str, Any]:
    """Ejecuta una tarea nativa de ENVI en la sesion de ENVI y devuelve sus salidas.

    `params`: {NOMBRE_PARAMETRO: valor}. Rasters/vectores de entrada = ruta de archivo (se abren solos);
    numeros, textos, booleanos y listas van tal cual. Las salidas raster (`*_URI`) se autoasignan dentro de
    `output_dir` (default: carpeta `envi_outputs` junto a la primera entrada) salvo que las indiques; nunca
    se sobrescribe un archivo existente sin `overwrite=true`. Devuelve rutas y tamano (cols x filas x bandas)
    de los rasters generados y los muestra en la vista de ENVI (`show=false` para no mostrarlos).
    Usa tu ENVI si tiene AtlasGeo Bridge; si no hay ninguno abierto, abre uno (~30 s la primera vez). La tarea
    corre en el hilo de la ventana de ENVI: mientras dura, ENVI no responde. Se ejecutan de una en una.
    Tipos no soportados (ROI, clasificadores, DAG...) -> usa run_idl_code.
    """
    return await asyncio.to_thread(run_task_impl, task_name, params, output_dir=output_dir, overwrite=overwrite,
                                   timeout=timeout, show=show)


@mcp.tool()
async def envi_run_model(model: str, params: dict[str, Any] | None = None, output_dir: str | None = None,
                         overwrite: bool = False, timeout: float = 3600.0, show: bool = True) -> dict[str, Any]:
    """Ejecuta un modelo de ENVI Modeler (.model) TAL CUAL: sus tareas en orden, pasando la salida de cada una a la
    siguiente. `params`: valores del nodo de entradas del modelo ({INPUT_RASTER: ruta, ...}). Las salidas de las
    tareas finales van a `output_dir` (default: `envi_outputs` junto a la primera entrada); nunca se sobrescriben
    sin overwrite=true. Adaptador de los workflows de AtlasGeo: usa workflow_run con el alias registrado."""
    return await asyncio.to_thread(models.run_model_impl, model, params, output_dir=output_dir, overwrite=overwrite,
                                   timeout=timeout, show=show)


@mcp.tool()
async def prepare_landsat_for_envi(mtl_path: str) -> dict[str, Any]:
    """Prepara una escena Landsat 9 para ENVI que no la reconoce: crea junto al original una copia del *_MTL.txt
    declarada como Landsat 8 (SPACECRAFT_ID) y devuelve su ruta. No modifica el original. Usala cuando ENVI falle
    al abrir un Landsat 9 (LC09_*). Para Landsat 8 y otros sensores devuelve el MTL tal cual."""
    return await asyncio.to_thread(prepare_landsat_impl, mtl_path)


@mcp.tool(annotations=ToolAnnotations(destructiveHint=True))
async def run_idl_code(code: str, timeout: float = 900.0, gui: bool = False, show: bool = True) -> dict[str, Any]:
    """ÚLTIMO RECURSO: antes usa search_envi_tasks / get_envi_task_details / run_envi_task (hay ~240 tareas).
    Ejecuta codigo IDL/ENVI arbitrario para lo que no cubre una ENVITask (ROIs, clasificadores, API
    de objetos, rutinas clasicas). Ya existen `e` (la sesion de ENVI, con vista), `u` (unidad de salida) y `tab`:
    escribe resultados con `printf, u, 'texto'`; `print` NO se captura. Devuelve las lineas escritas.
    ENVI corre en modo runtime (no compila): cada LINEA es una sentencia que se ejecuta sola, en orden, y las
    variables se conservan entre lineas. Bloques en UNA linea: `if n gt 0 then begin & a = 1 & b = 2 & endif`,
    `for i=0,n-1 do printf, u, i`; no definas pro/function. `$` al final une lineas. Se detiene en el primer error
    (devuelve el mensaje y el numero de linea).
    Corre en el hilo de la ventana de ENVI: mientras dura, ENVI no responde (el codigo largo tambien la bloquea).
    `gui=true` lo pone delante en la cola: usalo para lo corto que toca la vista (CreateLayer, Zoom).
    Al terminar, los rasters que el codigo produjo (rutas en salidas o impresas con printf) se cargan solos en
    la vista de ENVI (`show=false` para no mostrarlos): imprime la ruta de cada salida con printf.
    No sobrescribas datos originales (escribe en una carpeta de salida)."""
    return await asyncio.to_thread(run_code_impl, code, timeout, gui, show)


@mcp.tool()
async def envi_display(paths: list[str]) -> dict[str, Any]:
    """Abre uno o varios rasters (rutas) y los muestra como capas en la vista de la sesion de ENVI."""
    return await asyncio.to_thread(display_impl, paths)


@mcp.tool()
async def envi_open_session() -> dict[str, Any]:
    """Deja lista la sesion de ENVI: usa tu ventana si tiene AtlasGeo Bridge; si no hay ENVI abierto, abre uno.
    Llamarla de nuevo no abre otra. Devuelve `session_mode` (conectado / lanzado)."""
    return await asyncio.to_thread(open_session_impl)


@mcp.tool(annotations=ToolAnnotations(destructiveHint=True))
async def envi_close_session() -> dict[str, Any]:
    """Cierra el ENVI que abrio AtlasGeo (se pierde lo mostrado en su vista). Tu propia ventana conectada NUNCA se
    cierra: para desconectarla, el usuario usa el menu 'AtlasGeo Bridge' de ENVI. Usala solo si el usuario lo pide."""
    return await asyncio.to_thread(close_session_impl)


if __name__ == "__main__":
    mcp.run(transport="stdio")
