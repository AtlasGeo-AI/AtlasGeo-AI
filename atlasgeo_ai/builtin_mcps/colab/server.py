# ==============================================================================
# SCRIPT_ID: colab_mcp_server
# DESCRIPTION: Servidor MCP de Google Colab. El LLM ejecuta Python en la maquina de Colab del usuario (cuenta
#   gratuita, API publica oficial): analisis espacial, estadistica, entrenamiento de modelos y Earth Engine en
#   Python, sin gastar la maquina del usuario. Comparte la maquina y el kernel con la pestaña Colab de la WebUI: lo
#   que ejecuta el LLM aparece ahi con sus graficos, tablas y mapas. Al LLM solo vuelve texto y rutas.
#   Apaga la maquina tras `idle_minutes` sin actividad.
# INPUTS: {"code": "Python", "accelerator": "CPU (el LLM) | T4 | V5E1 si el usuario lo permite", "path": "archivo del workspace"}
# OUTPUTS: {"dict": "estado, salida de la ejecucion o archivo transferido"}
# DEPENDENCIES: [google-colab-cli]
# EPSG_TARGET: n/a
# ==============================================================================
"""MCP de Colab: solo registra las tools; la logica vive en `engine/`."""

from __future__ import annotations

import asyncio
import logging
import threading
import time
from pathlib import Path
from typing import Any, Callable

from atlasgeo_ai.builtin_mcps.colab.engine import auth, drive, geo, outputs, report, runtimes, scripts, session, settings
from atlasgeo_ai.builtin_mcps.colab.engine.errors import ColabError
from atlasgeo_ai.builtin_mcps.server_kit import AtlasGeoFastMCP
from atlasgeo_ai.gateway.pathguard import within_workspace, workspace_roots
from atlasgeo_ai.paths import biblioteca_dir

log = logging.getLogger(__name__)

mcp = AtlasGeoFastMCP("colab", "Colab-Server")

IDLE_CHECK_S = 60


async def _call(fn: Callable[..., Any], *args: Any, **kwargs: Any) -> dict[str, Any]:
    """Ejecuta el motor fuera del bucle; un ColabError vuelve como {"error": ...} (mensaje accionable)."""
    try:
        return await asyncio.to_thread(fn, *args, **kwargs)
    except ColabError as exc:
        return {"error": str(exc)}


def _status() -> dict[str, Any]:
    out = {**auth.status(), "session": session.shared().status()}
    if out["logged_in"] and out["project"]:
        try:
            out["eligible"] = runtimes.Runtimes(auth.authorized_session(), out["project"]).eligible()
        except ColabError as exc:
            out["problem"] = str(exc)
    return out


@mcp.tool()
async def colab_status() -> dict[str, Any]:
    """Estado de Colab: sesion de Google, proyecto de cuota, maquinas que la cuenta puede usar (`eligible`) y la
    maquina encendida (acelerador, inactividad, apagado automatico). Llamala primero. Si no esta listo, explica al
    usuario `next_step` o `problem` (iniciar sesion o habilitar la API son acciones suyas)."""
    return await _call(_status)


@mcp.tool()
async def colab_connect(accelerator: str = runtimes.CPU) -> dict[str, Any]:
    """Enciende (o reutiliza) la maquina de Colab del usuario. `accelerator`: CPU (por defecto); GPU (T4...) o TPU
    (V5E1) solo si el usuario lo permitio. colab_run_code conecta CPU solo si no hay maquina: usa esta tool cuando
    necesites otra. La maquina se comparte con el usuario y se apaga sola tras la inactividad configurada."""
    return await _call(session.shared().connect, accelerator, source="llm")


def _for_llm(record: dict[str, Any]) -> dict[str, Any]:
    """Lo que el LLM necesita de una ejecucion: id, estado, texto y rutas de las figuras."""
    folder = settings.executions_dir() / record["id"]
    out = {"execution_id": record["id"], "status": record["status"], **outputs.llm_summary(record["outputs"], folder)}
    for key in ("notice", "message"):
        if record.get(key):
            out[key] = record[key]
    return out


def _run(code: str, timeout_s: int) -> dict[str, Any]:
    return _for_llm(session.shared().run(code, source="llm", idle_timeout=timeout_s or None))


@mcp.tool()
async def colab_run_code(code: str, timeout_s: int = 0) -> dict[str, Any]:
    """Ejecuta Python en la maquina de Colab del usuario (kernel compartido: las variables siguen vivas entre
    llamadas). Para trabajo pesado: analisis espacial (geopandas, rasterio, pysal/esda), estadistica, entrenamiento
    de modelos (scikit-learn, xgboost, torch, tensorflow) y Earth Engine en Python (`ee` ya inicializado con el
    proyecto del usuario si GEE esta configurado). La carpeta de trabajo es /content/atlasgeo: sube entradas con
    colab_upload y baja productos con colab_download. Graficos, tablas y mapas (folium, geemap.Map, ipyleaflet) se
    ven en la pestaña Colab de la WebUI (los widgets sin callbacks de Python); aqui vuelven el texto, el error y las
    rutas de esas figuras. Usa `print` para lo que necesites leer.
    `timeout_s`: segundos maximos SIN mensajes del kernel (0 = sin limite; no corta una ejecucion que sigue
    imprimiendo). Si no hay maquina, conecta una CPU."""
    return await _call(_run, code, timeout_s)


@mcp.tool()
async def colab_files(path: str = "") -> dict[str, Any]:
    """Lista la carpeta de trabajo de la maquina de Colab (/content/atlasgeo) o una subcarpeta (`path` relativa)."""
    return await _call(lambda: {"path": path or ".", "items": session.shared().contents().list(path)})


def _upload(path: str, remote: str) -> dict[str, Any]:
    local = Path(path).expanduser()
    allowed = within_workspace(local) or local.resolve().is_relative_to(biblioteca_dir().resolve())
    if not allowed:
        raise ColabError("Solo se suben archivos de un workspace registrado o de la biblioteca global.")
    return session.shared().contents().upload(local, remote)


@mcp.tool()
async def colab_upload(path: str, remote: str = "") -> dict[str, Any]:
    """Sube un archivo del workspace (o de la biblioteca global) a la carpeta de trabajo de Colab. `remote`: ruta
    relativa de destino (por defecto, su nombre). Archivos grandes se suben por trozos. Para datos que ya estan en la
    nube (Earth Engine, STAC, URLs) leelos directo desde el codigo: es mas rapido que subirlos."""
    return await _call(_upload, path, remote)


def _download(remote: str, workspace: str) -> dict[str, Any]:
    root = settings.workspace_root(workspace_roots(), workspace)
    return session.shared().contents().download(remote, settings.download_dest(root, remote))


@mcp.tool()
async def colab_download(remote: str, workspace: str = "") -> dict[str, Any]:
    """Baja un producto de la carpeta de trabajo de Colab a `<workspace>/outputs/colab/` (nunca sobrescribe: si el
    nombre existe agrega _2, _3...). Para carpetas, comprimelas antes en Colab (shutil.make_archive); un archivo
    demasiado grande se guarda en Drive desde Colab (el error lo indica)."""
    return await _call(_download, remote, workspace)


@mcp.tool()
async def colab_drive_list() -> dict[str, Any]:
    """Archivos guardados en la carpeta de Drive de AtlasGeo (Mi unidad/AtlasGeo-AI/colab): sobreviven al apagado
    de la maquina. Solo se ven los que guardo AtlasGeo (no los que se crearon desde Colab web)."""
    return await _call(drive.list_saved)


@mcp.tool()
async def colab_drive_save(paths: list[str] | None = None) -> dict[str, Any]:
    """Guarda en la carpeta de Drive archivos o carpetas de la maquina (`paths` relativas a /content/atlasgeo; sin
    `paths`, toda la carpeta). Pasa directo de la maquina a Drive. Un archivo igual no se vuelve a subir; uno que
    cambio queda como nueva version. Usala para conservar productos antes de apagar la maquina."""
    return await _call(drive.save, session.shared(), paths)


@mcp.tool()
async def colab_drive_load(paths: list[str]) -> dict[str, Any]:
    """Trae de la carpeta de Drive a la maquina encendida los archivos o carpetas indicados (rutas de
    `colab_drive_list`), a la misma ruta en /content/atlasgeo (nunca sobrescribe: agrega _2, _3...)."""
    return await _call(drive.load, session.shared(), paths)


def _drive_download(path: str, workspace: str) -> dict[str, Any]:
    return drive.download(path, settings.workspace_root(workspace_roots(), workspace))


@mcp.tool()
async def colab_drive_download(path: str, workspace: str = "") -> dict[str, Any]:
    """Baja un archivo de la carpeta de Drive (ruta de `colab_drive_list`) a `<workspace>/outputs/colab/`, sin
    encender la maquina (nunca sobrescribe)."""
    return await _call(_drive_download, path, workspace)


@mcp.tool()
async def colab_send_layer(source: str, name: str = "", table: str = "", path: str = "", where: str = "",
                           schema: str = "public", workspace: str = "", variable: str = "", sheet: str = "",
                           x: str = "", y: str = "", crs: str = "") -> dict[str, Any]:
    """Abre una capa o una tabla en el kernel de Colab como variable (GeoDataFrame, raster de rasterio o DataFrame de
    pandas), como celda visible del cuaderno y con su linaje. `source`: spatial_db (SpatiaLite/GeoPackage registrado:
    `name` y `table`), postgis (conexion PostGIS o Supabase registrada: `name`, `table`, `schema`) o file (`path` de
    un workspace o de la biblioteca global: capa, CSV, Excel o Parquet). Una tabla sin geometria llega como DataFrame.
    De una base solo viaja el subconjunto `where` (filtra SIEMPRE lo que no necesitas). Con `workspace` la capa llega
    reproyectada a su UTM. Excel: `sheet` (nombre o numero, por defecto la primera). Tabla con coordenadas: `x`, `y`
    (nombres de columna) y `crs` en que estan (p. ej. EPSG:4326) la vuelven GeoDataFrame. `variable`: nombre en el
    kernel (por defecto, el de la tabla o archivo)."""
    return await _call(lambda: _for_llm(geo.send_layer(
        session.shared(), source, name=name, table=table, path=path, where=where, schema=schema,
        workspace=workspace, variable=variable, sheet=sheet, x=x, y=y, crs=crs, caller="llm")))


@mcp.tool()
async def colab_layers() -> dict[str, Any]:
    """Capas del kernel de Colab (GeoDataFrame y rasters abiertos, con su CRS) y archivos espaciales de la carpeta de
    trabajo."""
    return await _call(geo.spatial_items, session.shared())


def _get_layer(workspace: str, variable: str, path: str) -> dict[str, Any]:
    root = settings.workspace_root(workspace_roots(), workspace)
    return geo.fetch(session.shared(), root, remote=path, variable=variable)


@mcp.tool()
async def colab_get_layer(workspace: str, variable: str = "", path: str = "") -> dict[str, Any]:
    """Baja a `<workspace>/outputs/colab/` una capa del kernel (`variable`, se guarda como GeoPackage) o un archivo
    espacial de la carpeta de trabajo (`path`; un shapefile baja con sus compañeros). Para verla en el SIG, pasa la
    ruta devuelta a load_layer_from_path (QGIS) o load_layers_in_arcgis (ArcGIS Pro)."""
    return await _call(_get_layer, workspace, variable, path)


def _report(cells: list[dict[str, Any]], workspace: str, title: str, include_code: bool) -> dict[str, Any]:
    return report.save(cells, settings.workspace_root(workspace_roots(), workspace), title, include_code=include_code)


@mcp.tool()
async def colab_report(cells: list[dict[str, Any]], workspace: str, title: str = report.DEFAULT_TITLE,
                       include_code: bool = True) -> dict[str, Any]:
    """Informe HTML autonomo en `<workspace>/outputs/colab/informes/`: `cells` en orden, cada una {"markdown": texto}
    (introduccion, metodo, conclusiones) o {"exec": execution_id} (codigo y resultados: texto, tablas, graficos,
    mapas). Agrega el linaje de los datos (capas enviadas con colab_send_layer, scripts usados)."""
    return await _call(_report, cells, workspace, title, include_code)


@mcp.tool()
async def colab_save_script(execution_ids: list[str], script_id: str, description: str) -> dict[str, Any]:
    """Guarda como tool reutilizable de Colab (~/.atlasgeo/tools/colab/) el codigo de ejecuciones que funcionaron (en
    orden); el cerebro guarda su referencia. Requiere un diccionario literal PARAMS = {...} con todo lo que cambia entre
    corridas (rutas, fechas, umbrales): sin rutas ni valores escritos en el codigo. Solo lo que procesa datos y se va a
    repetir, y solo si el usuario lo pide."""
    return await _call(scripts.save, [{"exec": i} for i in execution_ids], script_id, description)


@mcp.tool()
async def colab_scripts() -> dict[str, Any]:
    """Tools reutilizables de Colab guardadas (id, que hace y sus PARAMS con el valor guardado)."""
    return await _call(lambda: {"scripts": scripts.list_saved()})


@mcp.tool()
async def colab_remove_script(script_id: str) -> dict[str, Any]:
    """Quita una tool de Colab: su codigo se archiva, su ficha se borra y su referencia sale del cerebro. Solo si el
    usuario lo pide."""
    return await _call(scripts.remove, script_id)


@mcp.tool()
async def colab_run_script(script_id: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    """Ejecuta una tool de Colab guardada reemplazando solo los valores de PARAMS indicados en `params`."""
    return await _call(lambda: _for_llm(scripts.run(session.shared(), script_id, params, caller="llm")))


@mcp.tool()
async def colab_interrupt() -> dict[str, Any]:
    """Interrumpe la ejecucion en curso en Colab (KeyboardInterrupt); las variables se conservan."""
    return await _call(session.shared().interrupt)


@mcp.tool()
async def colab_restart() -> dict[str, Any]:
    """Reinicia el kernel de Colab: se pierden TODAS las variables (tambien las del usuario). Solo si el kernel quedo
    inservible o el usuario lo pide."""
    return await _call(session.shared().restart)


@mcp.tool()
async def colab_stop() -> dict[str, Any]:
    """Apaga y borra la maquina de Colab (deja de consumir la cuota del usuario; se pierden variables y archivos de la
    maquina que no se bajaron ni se guardaron en Drive, salvo que el usuario active el guardado en Drive al apagar).
    Usala al terminar una tarea larga si el usuario no la sigue usando."""
    return await _call(session.shared().stop)


def _idle_watch() -> None:
    """Apaga la maquina tras la inactividad configurada aunque nadie llame a una tool."""
    while True:
        time.sleep(IDLE_CHECK_S)
        try:
            session.shared().enforce_idle()
        except Exception as exc:  # noqa: BLE001 - sin red o sin sesion: se reintenta en la proxima vuelta
            log.debug("revision de inactividad de Colab: %s", exc)


if __name__ == "__main__":
    threading.Thread(target=_idle_watch, name="colab-idle", daemon=True).start()
    try:
        mcp.run()
    finally:
        session.release_shared()        # sin cerrar el cliente del kernel, sus hilos no dejarian terminar el proceso
