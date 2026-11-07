#!/usr/bin/env python3
"""
QGIS MCP Server
===============
Exposes QGIS operations as MCP tools via the FastMCP framework.

Architecture
------------
This module sits between the LLM (Claude) and the QGIS plugin:

    LLM  →  FastMCP (this file)  →  QgisMCPClient (TCP)  →  QGIS plugin

All communication with QGIS is done through a single persistent asyncio TCP
connection (``QgisMCPClient``).  Commands are serialised as length-prefixed
JSON frames, mirroring the framing used by ``QgisMCPServer`` inside QGIS.

Design philosophy
-----------------
Instead of exposing one MCP tool per QGIS feature, this server exposes a small
set of *composable* tools so the LLM can autonomously:

* Discover available geoprocessing algorithms (``search_geoprocessing_tools``).
* Inspect their parameters before execution (``get_algorithm_details``).
* Run any algorithm via the unified ``run_processing`` entry-point.
* Load layers, read project state, and execute arbitrary Python inside QGIS.

Connection Management
---------------------
A module-level ``QgisMCPClient`` instance is reused across tool calls to avoid
per-call TCP handshake overhead.  The connection is validated every
``_CONNECTION_TTL`` seconds (socket-level check) and automatically re-created
on failure.  First-connection attempts use longer retry windows to tolerate
QGIS startup delays.
"""

import asyncio
import contextlib
import hashlib
import hmac
import json
import os
import re
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from mcp.server.fastmcp import Context, FastMCP
from mcp.types import ToolAnnotations

from src.mcp_qgis import outguard
from src.mcp_qgis.client import QgisMCPClient
from src.setting.config import (
    DIR_LOG,
    GENERATED_SCRIPTS_PATH,
    HOST,
    PATH_SKILLS,
    TIMEOUT_DEFAULT,
    TIMEOUT_LONG,
    USER_SKILLS_PATH,
    resolve_port,
)
from src.setting.logger import get_logger

logger = get_logger("QgisMCPServer")


_qgis_connection: QgisMCPClient | None = None
_connection_validated_at: float = 0.0
_CONNECTION_TTL: float = 5.0 


_conn_lock: tuple[Any, asyncio.Lock] | None = None


def _get_conn_lock() -> asyncio.Lock:
    """Lock del cache de conexion, ligado al event loop actual (el servidor corre en uno solo)."""
    global _conn_lock
    loop = asyncio.get_running_loop()
    if _conn_lock is None or _conn_lock[0] is not loop:
        _conn_lock = (loop, asyncio.Lock())
    return _conn_lock[1]


async def get_qgis_connection() -> QgisMCPClient:
    """Get or create a persistent async QGIS connection (un solo cliente aunque haya llamadas concurrentes)."""
    global _qgis_connection, _connection_validated_at

    async with _get_conn_lock():
        if _qgis_connection is not None:
            now = time.monotonic()
            if now - _connection_validated_at < _CONNECTION_TTL:
                return _qgis_connection

            # Check if writer is closing or socket is bad
            try:
                if not _qgis_connection.writer or _qgis_connection.writer.is_closing():
                    raise ConnectionError("Writer is closed")
                # Get peer name of underlying socket to validate
                sock = _qgis_connection.writer.get_extra_info("socket")
                if sock:
                    sock.getpeername()

                _connection_validated_at = now
                return _qgis_connection
            except Exception:
                logger.warning("Existing connection is no longer valid, reconnecting")
                with contextlib.suppress(Exception):
                    await _qgis_connection.disconnect()
                _qgis_connection = None
                _connection_validated_at = 0.0

        # Conexion con qgis primera vez
        port = resolve_port()          # QGIS_MCP_PORT > ~/.atlasgeo/qgis_mcp.json (lo escribe el plugin) > 9876
        if not 1 <= port <= 65535:
            raise ValueError(f"QGIS_MCP_PORT must be an integer 1-65535, got: {port}")

        client = QgisMCPClient(host=HOST, port=port)
        if not await client.connect():
            raise ConnectionError(
                "Could not connect to QGIS. Make sure the QGIS plugin is running."
            )
        _qgis_connection = client
        _connection_validated_at = time.monotonic()
        logger.info(f"Created new persistent connection to QGIS at {HOST}:{port}")
        return client


async def _invalidate_connection(client: QgisMCPClient | None = None) -> None:
    """Force-close the cached connection so the next call reconnects.

    Con `client`, solo invalida si sigue siendo la conexion en cache (otra llamada ya pudo reconectar)."""
    global _qgis_connection, _connection_validated_at
    if _qgis_connection is not None and (client is None or client is _qgis_connection):
        with contextlib.suppress(Exception):
            await _qgis_connection.disconnect()
        _qgis_connection = None
        _connection_validated_at = 0.0


_CONNECTION_ERRORS = (
    OSError,
    ConnectionError,
    asyncio.IncompleteReadError,
)
# Con QGIS cerrado cada llamada espera poco: 2 intentos y ya.
_MAX_RETRIES = 2
_RETRY_DELAYS = (0.5,)
_FIRST_CONNECT_RETRIES = 2
_FIRST_CONNECT_DELAYS = (1.0,)
_first_successful_connection = False

# Solo estos comandos se pueden reenviar tras un fallo de conexion DESPUES de enviarse (no duplican efectos).
_IDEMPOTENT = {"ping", "search_geoprocessing_tools"}
_LONG_COMMANDS = {"run_processing", "execute_code", "save_project"}
_TRACEBACK_CHARS = 1500


def _is_idempotent(command_type: str) -> bool:
    return command_type in _IDEMPOTENT or command_type.startswith(("get_", "list_"))


def _timeout_for(command_type: str) -> float:
    return TIMEOUT_LONG if command_type in _LONG_COMMANDS else TIMEOUT_DEFAULT


async def _send(command_type: str, params: dict | None = None) -> dict:
    """Send a command asynchronously and return the unwrapped result.

    * Reintenta con espera creciente si NO se pudo conectar (nada se ejecuto) o si el comando es idempotente.
    * Un comando que cambia estado (execute_code, run_processing, save_project, delete_file...) no se reenvia
      tras un corte de conexion: pudo ejecutarse ya.
    * Un timeout cierra la conexion y propaga la excepcion (no se reintenta: duplicaria el trabajo).
    * Un `result` con clave `error` (error de negocio del plugin) se lanza como RuntimeError.
    """
    global _first_successful_connection
    last_exc: Exception | None = None

    if _first_successful_connection:
        max_retries = _MAX_RETRIES
        delays = _RETRY_DELAYS
    else:
        max_retries = _FIRST_CONNECT_RETRIES
        delays = _FIRST_CONNECT_DELAYS
    idempotent = _is_idempotent(command_type)

    result = None
    for attempt in range(max_retries):
        qgis = None
        sent = False
        try:
            qgis = await get_qgis_connection()
            sent = True
            result = await qgis.send_command(
                command_type, params, timeout=_timeout_for(command_type)
            )
            _first_successful_connection = True
            break
        except TimeoutError as exc:
            await _invalidate_connection(qgis)
            logger.warning(f"{command_type}: {exc}")
            raise
        except _CONNECTION_ERRORS as exc:
            last_exc = exc
            await _invalidate_connection(qgis)
            if sent and not idempotent:
                logger.warning(f"{command_type}: conexion perdida tras enviarlo; no se reenvia ({exc})")
                raise
            if attempt < max_retries - 1:
                delay = delays[min(attempt, len(delays) - 1)]
                logger.warning(
                    f"Connection error {exc}, retrying in {delay}s (attempt {attempt + 1}/{max_retries})"
                )
                await asyncio.sleep(delay)
            else:
                logger.warning(f"Connection failed after {max_retries} attempts: {exc}")
                raise
    else:
        raise last_exc  # type: ignore

    if not result or result.get("status") == "error":
        raise RuntimeError(
            result.get("message", "Command failed") if result else "No response"
        )
    inner = result.get("result", {})
    if isinstance(inner, dict) and inner.get("error"):
        msg = str(inner["error"])
        if inner.get("traceback"):
            msg += "\n" + str(inner["traceback"])[-_TRACEBACK_CHARS:]
        raise RuntimeError(msg)
    return inner


async def _confirm_destructive(ctx: Context, message: str, confirm: bool = False) -> bool:
    """Ask the user to confirm a destructive operation via MCP elicitation.

    Falla CERRADO: si el cliente no soporta elicitation (p. ej. Claude Code) la operacion solo procede si el
    llamador paso `confirm=True` de forma explicita (el LLM debe haberlo pedido antes al usuario).

    Args:
        ctx:     FastMCP request context, used to send an interactive prompt.
        message: Human-readable description of the operation to confirm.
        confirm: Confirmacion explicita del llamador (solo cuenta si no hay elicitation).

    Returns:
        ``True`` si el usuario acepto (o, sin elicitation, `confirm=True`); ``False`` en otro caso.
    """
    try:
        response = await ctx.elicit(
            message=message,
            schema={
                "type": "object",
                "properties": {
                    "confirm": {
                        "type": "boolean",
                        "description": "Confirm this operation",
                    },
                },
                "required": ["confirm"],
            },
        )
        return response.action == "accept" and bool((response.data or {}).get("confirm"))
    except Exception:
        logger.info("Elicitation no disponible en el cliente: se exige confirm=True explicito")
        return confirm is True


@asynccontextmanager
async def server_lifespan(server: FastMCP) -> AsyncIterator[dict[str, Any]]:
    """FastMCP lifespan context manager — handles startup and graceful shutdown.

    On startup the server only logs the target QGIS address; the actual TCP
    connection is deferred to the first tool call so QGIS does not need to be
    running before the MCP server starts.

    On shutdown the persistent ``QgisMCPClient`` connection is closed cleanly.
    """
    logger.info(
        f"QgisMCPServer starting up (will connect to QGIS at {HOST}:{resolve_port()} on first call)"
    )
    try:
        yield {}
    finally:
        if _qgis_connection:
            logger.info("Disconnecting from QGIS on shutdown")
            await _invalidate_connection()
        logger.info("QgisMCPServer shut down")


mcp = FastMCP(
    name="Qgis_mcp",
    instructions="""QGIS integration through the Model Context Protocol.
        Use tools for actions, resources for read-only data, prompts for workflows.
        Discover available geospatial skills with list_skills() before complex tasks.""",
    lifespan=server_lifespan,
)

# * ------------------------- MCP tools for QGIS control ------------------------------


@mcp.tool(
    title="Ping",
    annotations=ToolAnnotations(readOnlyHint=True),
    structured_output=True,
)
async def ping(ctx: Context) -> dict[str, Any]:
    """
    Check QGIS plugin server connectivity.

    * Use before complex commands to ensure QGIS is available.
    * Returns 'pong' if connection is active.
    """
    return await _send("ping")


@mcp.tool()
async def search_geoprocessing_tools(query: str):
    """
    Search QGIS processing algorithms by name.

    * Includes native tools, GRASS, SAGA, and plugins.
    * Use this to discover the exact `algorithm` ID needed to solve a spatial task.
    """
    return _prefer_native(await _send("search_geoprocessing_tools", {"search": query}))


@mcp.tool()
async def get_algorithm_details(alg_id: str) -> dict[str, Any]:
    """
    Get required parameters for a specific processing algorithm.

    * Requires `alg_id` (discover this using `search_geoprocessing_tools`).
    """
    res = await _send("get_algorithm_details", {"alg_id": alg_id})
    if isinstance(res, dict) and any(p.get("type") == "distance" for p in res.get("parameters", []) if isinstance(p, dict)):
        res["nota_unidades"] = ("Las distancias van en las unidades del CRS de la capa de entrada: en EPSG:4326 son GRADOS. "
                                "Para metros reproyecta antes a UTM.")
    return res


_LOADABLE_EXT = {".tif", ".tiff", ".gpkg", ".shp", ".geojson", ".json", ".vrt", ".img", ".dat", ".jp2", ".nc", ".asc", ".kml", ".csv"}


async def _load_outputs(response: Any, algorithm: str, limit: int = 6) -> list[dict]:
    """Carga en el proyecto los archivos que produjo el algoritmo (para que el usuario VEA el resultado)."""
    out = response.get("output") if isinstance(response, dict) else None
    loaded: list[dict] = []
    if not isinstance(out, dict):
        return loaded
    base = algorithm.split(":")[-1]
    for key, value in out.items():
        if len(loaded) >= limit:
            break
        path = str(value)
        if os.path.isfile(path) and os.path.splitext(path)[1].lower() in _LOADABLE_EXT:
            try:
                res = await _send("load_layer_from_path", {"path": path, "name": f"{base}_{key}"})
            except Exception as exc:  # noqa: BLE001 - cargar es un extra: nunca rompe el resultado
                res = {"error": str(exc)}
            loaded.append({"output": key, "path": path, **({"layer_id": res.get("layer_id")} if isinstance(res, dict) and res.get("layer_id") else {"load_error": str(res)[:160]})})
    return loaded


_MAX_OUTPUT_GB = float(os.getenv("QGIS_MCP_MAX_OUTPUT_GB", "2") or 2)


async def _check_clip_size(algorithm: str, parameter: dict) -> None:
    """Rechaza un recorte por mascara cuyo raster de salida superaria `_MAX_OUTPUT_GB`.

    Con CROP_TO_CUTLINE, `gdal:cliprasterbymasklayer` genera un raster del tamano de la extension de la mascara,
    no de la del raster de entrada. La estimacion es una ayuda: si no se puede calcular, el recorte sigue."""
    if algorithm != "gdal:cliprasterbymasklayer" or not parameter.get("CROP_TO_CUTLINE", True):
        return
    if not isinstance(parameter.get("INPUT"), str) or not isinstance(parameter.get("MASK"), str):
        return
    try:
        est = (await _run_snippet(_snippet("estimate_clip", input=parameter["INPUT"], mask=parameter["MASK"]))).get("estimate")
    except Exception:
        logger.debug("No se pudo estimar el tamano del recorte; se ejecuta sin comprobarlo", exc_info=True)
        return
    if est and est.get("gb", 0) > _MAX_OUTPUT_GB:
        raise RuntimeError(
            f"Recorte rechazado: la extension de la mascara produciria un raster de ~{est['gb']:.1f} GB "
            f"({est['width']}x{est['height']} px), por encima del limite de {_MAX_OUTPUT_GB:g} GB "
            "(QGIS_MCP_MAX_OUTPUT_GB). Recorta antes la mascara a la extension del raster (native:clip o "
            "native:extractbyextent) o usa CROP_TO_CUTLINE=false."
        )


# Algoritmos cuyo parametro DISTANCE va en las unidades del CRS de INPUT.
_DISTANCE_ALGS = frozenset({
    "native:buffer", "native:multiringconstantbuffer", "native:singlesidedbuffer", "native:wedgebuffers",
    "native:taperedbuffer", "native:offsetline", "native:simplifygeometries", "native:densifygeometriesgivenaninterval",
})
# En un CRS geografico la distancia son grados (1 grado ~ 111 km): por encima de este valor casi siempre es un error de unidades.
_MAX_PLAUSIBLE_DEGREES = 1.0


async def _check_geographic_distance(algorithm: str, parameter: dict, confirm_geographic: bool) -> None:
    """Exige reproyectar (o `confirm_geographic`) antes de un algoritmo de distancia sobre una capa en grados.

    La comprobacion es una ayuda: si no se puede leer el CRS de la capa, el algoritmo sigue."""
    dist = parameter.get("DISTANCE")
    if confirm_geographic or algorithm not in _DISTANCE_ALGS or not isinstance(dist, (int, float)) or isinstance(dist, bool):
        return
    if abs(dist) <= _MAX_PLAUSIBLE_DEGREES or not isinstance(parameter.get("INPUT"), str):
        return
    try:
        crs = await _run_snippet(_snippet("layer_crs", layer=parameter["INPUT"]))
    except Exception:
        logger.debug("No se pudo leer el CRS de %r; se ejecuta sin comprobarlo", parameter["INPUT"], exc_info=True)
        return
    if crs.get("geographic"):
        raise RuntimeError(
            f"{algorithm}: DISTANCE={dist} se interpretaria en GRADOS porque la capa de entrada esta en {crs.get('authid')} "
            "(coordenadas geograficas; 1 grado ~ 111 km). Reproyecta antes a un CRS proyectado (UTM de la zona, "
            "native:reprojectlayer) y repite, o pasa confirm_geographic=true si de verdad quieres grados."
        )


# Prioridad de los proveedores de algoritmos en los resultados de busqueda (menor = antes).
_PROVIDER_PRIORITY = {"native": 0, "qgis": 1, "gdal": 2, "grass": 3, "grass7": 3, "saga": 4}
_UNKNOWN_PROVIDER_PRIORITY = len(_PROVIDER_PRIORITY)


def _prefer_native(res: Any) -> Any:
    """Ordena los resultados de busqueda para que los algoritmos nativos vayan antes que GDAL, GRASS y SAGA."""
    if not isinstance(res, list):
        return res

    def priority(alg: Any) -> int:
        provider = str(alg.get("id", "")).split(":")[0] if isinstance(alg, dict) else ""
        return _PROVIDER_PRIORITY.get(provider, _UNKNOWN_PROVIDER_PRIORITY)

    return sorted(res, key=priority)


def _confined_output(path: str) -> tuple[str, dict | None]:
    """Valida una ruta de salida contra los workspaces. Devuelve (ruta absoluta, None) o (ruta original, error)."""
    try:
        return str(outguard.confine(path)), None
    except outguard.PathAccessError as exc:
        return path, {"error": f"Ruta de salida rechazada: {exc}"}


@mcp.tool()
async def run_processing(algorithm: str, parameter: dict = {}, load_outputs: bool = True, confirm_geographic: bool = False) -> dict:
    """
    Execute a QGIS processing algorithm (the FIRST choice: hundreds of native, GDAL, GRASS and SAGA algorithms).

    * Requires valid `algorithm` ID (find via `search_geoprocessing_tools`).
    * Requires `parameter` dict (discover exact keys via `get_algorithm_details`).
    * Returns a dictionary with generated layer IDs or output paths.
    * `load_outputs` (default true): the generated files are loaded into the project so the user SEES the result.
    * INTERMEDIATE steps: leave OUTPUT out or set it to 'TEMPORARY_OUTPUT'. The result is a temporary layer in the
      project and the output value is its layer id: pass that id as INPUT of the next step. Only the FINAL product
      gets a file path. Several final vectors go into ONE GeoPackage with `export_layers_to_gpkg`.
    """
    _CODE_CALLS["n"] = 0
    # Las salidas solo se escriben dentro de los workspaces; la carpeta destino se crea porque gdal:* no lo hace.
    try:
        expected = outguard.prepare_outputs(parameter)
    except outguard.PathAccessError as exc:
        raise RuntimeError(f"Ruta de salida rechazada: {exc}") from exc
    await _check_geographic_distance(algorithm, parameter, confirm_geographic)
    await _check_clip_size(algorithm, parameter)
    response = await _send(
        "run_processing", {"algorithm": algorithm, "parameter": parameter}
    )
    outguard.verify_outputs(expected, algorithm)
    if load_outputs:
        loaded = await _load_outputs(response, algorithm)
        if loaded and isinstance(response, dict):
            response["loaded_layers"] = loaded
    return response


# --- Herramientas curadas (sin que el LLM tenga que programar PyQGIS) -----------------------------------------


_SNIPPETS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "snippets")


def _snippet(name: str, **params: Any) -> str:
    """Fragmento PyQGIS FIJO (snippets/<name>.py) con sus parametros antepuestos como `P = {...}`."""
    with open(os.path.join(_SNIPPETS_DIR, f"{name}.py"), encoding="utf-8") as fh:
        return f"P = {params!r}\n" + fh.read()


async def _run_snippet(code: str) -> dict:
    """Ejecuta un fragmento PyQGIS FIJO y revisado (no del LLM) y devuelve su `_result`."""
    res = await _send("execute_code", {"code": code})
    if isinstance(res, dict):
        for key in ("result", "_result", "output"):
            if isinstance(res.get(key), dict):
                return res[key]
    return res if isinstance(res, dict) else {"result": res}


@mcp.tool()
async def zoom_to_layer(layer_id: str) -> dict:
    """Centra el mapa de QGIS en una capa (usa el id de `get_project_context`)."""
    return await _run_snippet(_snippet("zoom_to_layer", layer_id=layer_id))


@mcp.tool()
async def set_raster_style(
    layer_id: str, mode: str = "rgb", bands: list[int] | None = None,
    min_value: float | None = None, max_value: float | None = None, color_ramp: str = "Viridis",
    sample_size: int = 250000,
) -> dict:
    """Aplica simbologia a un raster sin programar: `mode` = 'rgb' (bands=[R,G,B]), 'gray' (bands=[B]) o
    'pseudocolor' (bands=[B], `color_ramp` de QGIS: Viridis, Spectral, RdYlGn...). Sin min/max usa un estiramiento
    del 2 al 98 % de la capa (calculado sobre una muestra de `sample_size` pixeles para no congelar QGIS).
    Ideal para ver composiciones y resultados de indices."""
    if mode not in ("rgb", "gray", "pseudocolor"):
        return {"error": "mode debe ser rgb, gray o pseudocolor"}
    return await _run_snippet(_snippet(
        "set_raster_style", layer_id=layer_id, mode=mode, bands=list(bands or []),
        min_value=min_value, max_value=max_value, color_ramp=color_ramp,
        sample_size=max(1000, int(sample_size))))


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
async def get_raster_info(layer_id: str, sample_size: int = 250000) -> dict:
    """Informacion de un raster cargado (tamano, bandas, CRS, resolucion, NoData y estadisticas por banda)
    sin programar. Usa el id de `get_project_context`. Las estadisticas son APROXIMADAS (muestra de
    `sample_size` pixeles) para no congelar QGIS en rasters grandes."""
    return await _run_snippet(_snippet("get_raster_info", layer_id=layer_id, sample_size=max(1000, int(sample_size))))


@mcp.tool()
async def load_layers(items: list[dict]) -> dict:
    """Carga varias capas de una vez: items = [{"path": "...", "name": "..."}]. Para ver resultados al terminar."""
    loaded, errors = [], []
    for it in items[:30]:
        try:
            res = await _send("load_layer_from_path", {"path": str(it["path"]), "name": str(it.get("name") or os.path.basename(str(it["path"])))})
        except Exception as exc:  # noqa: BLE001
            res = {"error": str(exc)}
        (loaded if isinstance(res, dict) and res.get("layer_id") else errors).append({"path": it.get("path"), **(res if isinstance(res, dict) else {})})
    return {"loaded": loaded, "errors": errors}


@mcp.tool()
async def export_layers_to_gpkg(gpkg_path: str, items: list[dict], overwrite: bool = False) -> dict:
    """Guarda varias capas VECTORIALES como capas de UN SOLO GeoPackage (en vez de un .gpkg por capa).
    items = [{"layer_id": "<id de get_project_context o de run_processing>", "name": "nombre de la capa en el gpkg"}]
    (o {"path": "archivo.shp|gpkg", "name": ...}). Usalo al final: los pasos intermedios van como salida temporal
    y solo los vectores finales se escriben aqui. `overwrite=true` reemplaza el .gpkg si ya existe; si no, anade
    las capas al existente."""
    if not items:
        return {"error": "items vacio"}
    gpkg_path, rejected = _confined_output(gpkg_path)
    if rejected:
        return rejected
    return await _run_snippet(_snippet("export_layers_to_gpkg", gpkg_path=gpkg_path, items=list(items[:60]), overwrite=bool(overwrite)))


@mcp.tool()
async def export_map_image(path: str) -> dict:
    """Guarda en PNG lo que se ve ahora en el lienzo de QGIS (para revisar un resultado o adjuntarlo a un informe)."""
    path, rejected = _confined_output(path)
    if rejected:
        return rejected
    return await _run_snippet(_snippet("export_map_image", path=path))


@mcp.tool()
async def set_vector_labels(
    layer_id: str, field: str = "", expression: bool = False, size: float = 10.0,
    color: str = "#000000", halo: bool = True, enabled: bool = True,
) -> dict:
    """Pone (o quita) etiquetas a una capa vectorial sin programar. `field` = nombre de un campo, o una expresion
    de QGIS si `expression=true` (p. ej. "nombre" || ' ' || round("area_ha", 1)). `halo` dibuja un contorno
    blanco para que se lea sobre cualquier fondo. `enabled=false` apaga las etiquetas."""
    return await _run_snippet(_snippet(
        "set_vector_labels", layer_id=layer_id, field=field, expression=bool(expression), size=float(size),
        color=color, halo=bool(halo), enabled=bool(enabled)))


@mcp.tool()
async def export_qgis_layout(
    path: str, title: str = "", layer_ids: list[str] | None = None, paper: str = "A4",
    orientation: str = "landscape", dpi: int = 150, scale: float | None = None,
    legend: bool = True, scalebar: bool = True,
) -> dict:
    """Crea un mapa impreso (titulo, mapa, leyenda y barra de escala) y lo guarda como PDF o imagen segun la
    extension de `path` (.pdf, .png, .jpg). Sin `layer_ids` usa las capas visibles y el encuadre actual del lienzo;
    con `layer_ids` se encuadra a esas capas. `scale` fija la escala (p. ej. 25000). `paper`: A4, A3, A2..."""
    if orientation not in ("landscape", "portrait"):
        return {"error": "orientation debe ser landscape o portrait"}
    path, rejected = _confined_output(path)
    if rejected:
        return rejected
    return await _run_snippet(_snippet(
        "export_qgis_layout", path=path, title=title, layer_ids=list(layer_ids or []), paper=paper,
        landscape=orientation == "landscape", dpi=int(dpi), scale=scale, legend=bool(legend),
        scalebar=bool(scalebar)))


@mcp.tool()
async def get_project_context() -> list[dict]:
    """
    Return a snapshot of the active QGIS project state.

    * Call this FIRST to understand loaded data (layers, fields, CRS).
    * Returns a list with ID, name, type, CRS, extent and fields for all loaded layers.
    * Vectors add `geometry_type` and `feature_count`; rasters add `size` and `bands`.
    * `is_temporary=true` marks memory layers (intermediate results); see `remove_temporary_layers`.
    """
    return await _send("get_project_context", {})


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
async def get_layer_features(
    layer_id: str,
    limit: int = 10,
    offset: int = 0,
    filter_expression: str = "",
    include_geometry: bool = False,
) -> dict:
    """
    Read rows from a vector layer's attribute table.

    * Requires `layer_id` (obtain from `get_project_context`).
    * Use `limit` (max 100 recommended) and `offset` for pagination.
    * Use QGIS syntax in `filter_expression` to filter features (e.g. "area > 10").
    * Set `include_geometry` to True ONLY if WKT geometry is explicitly needed.
    """
    return await _send(
        "get_layer_features",
        {
            "layer_id": layer_id,
            "limit": limit,
            "offset": offset,
            "filter_expression": filter_expression,
            "include_geometry": include_geometry,
        },
    )


@mcp.tool()
async def load_layer_from_path(path: str, name: str) -> dict:
    """
    Load a local spatial file (vector or raster) into the QGIS canvas.

    * Requires an absolute file `path`.
    * Formats are auto-detected (.shp, .gpkg, .geojson, .tif, etc).
    * Makes data immediately visible to the user.
    """
    return await _send("load_layer_from_path", {"path": path, "name": name})


_PG_NAME = re.compile(r"^[\w$ .\-]{1,63}$")


@mcp.tool()
async def load_postgis_layer(
    connection: str, schema: str, table: str, geom_column: str = "geom", name: str = "", key_column: str = "", sql: str = ""
) -> dict:
    """
    Load a PostGIS table into the QGIS canvas WITHOUT exporting it to a file first.

    * `connection` = name of a PostgreSQL connection SAVED in QGIS (Browser > PostgreSQL); it usually has the same name as
      the one registered in AtlasGeo. Credentials stay in QGIS: never ask for or send a password.
    * `schema`, `table`, `geom_column` (default 'geom'); `key_column` = primary key if the table has none (views).
    * `sql` = optional filter, only the WHERE condition (e.g. "uso = 'bosque'"), no ';'.
    * Needs the AtlasGeo plugin updated in QGIS (reinstall it if QGIS answers 'Unknown command type').
    """
    for label, value in (("connection", connection), ("schema", schema), ("table", table), ("geom_column", geom_column),
                         ("key_column", key_column)):
        if value and not _PG_NAME.match(value):
            return {"status": "error", "message": f"{label} no es un nombre valido: {value!r}"}
    if ";" in sql or len(sql) > 500:
        return {"status": "error", "message": "sql debe ser solo una condicion WHERE (sin ';', maximo 500 caracteres)"}
    return await _send("load_postgis_layer", {
        "connection": connection, "schema": schema, "table": table, "geom_column": geom_column,
        "name": name or f"{schema}.{table}", "key_column": key_column, "sql": sql,
    })


@mcp.tool()
async def save_project(path: str = "") -> dict:
    """
    Save the active QGIS project to disk.

    * Provide an absolute `path` (.qgz or .qgs) to save as a new file.
    * Omit `path` to silently overwrite the existing project file.
    """
    if path:
        path, rejected = _confined_output(path)
        if rejected:
            return {"status": "error", "message": rejected["error"]}
    return await _send("save_project", {"path": path})


@mcp.tool(annotations=ToolAnnotations(destructiveHint=True))
async def remove_layer(ctx: Context, layer_id: str, confirm: bool = False) -> dict:
    """
    Remove a layer from the active project without deleting its source file.

    * Requires `layer_id` (obtain from `get_project_context`).
    * Destructive action to the project state: triggers a user confirmation prompt.
    * If the client cannot show the prompt, the call is REJECTED unless `confirm=true`: ask the user first,
      then repeat the call with `confirm=true`.
    """
    confirmed = await _confirm_destructive(
        ctx,
        f"Remove layer '{layer_id}' from the project? "
        "The file on disk will NOT be deleted, but unsaved changes to the layer will be lost.",
        confirm,
    )
    if not confirmed:
        return {
            "status": "cancelled",
            "message": "Operation not confirmed. Ask the user and repeat the call with confirm=true.",
        }
    return await _send("remove_layer", {"layer_id": layer_id})


@mcp.tool(annotations=ToolAnnotations(destructiveHint=True))
async def remove_temporary_layers(ctx: Context, confirm: bool = False) -> dict:
    """
    Remove from the project ALL temporary layers (memory results of intermediate run_processing steps).

    * Files on disk are never touched; layers saved to a file (`is_temporary=false` in `get_project_context`) stay.
    * Use it after the final product was written, so the project does not pile up buffers/reprojections.
    * Destructive to the project state: asks for confirmation; without a prompt it needs `confirm=true`.
    """
    confirmed = await _confirm_destructive(
        ctx, "Remove ALL temporary (memory) layers from the project? Layers saved to files are kept.", confirm
    )
    if not confirmed:
        return {"status": "cancelled", "message": "Operation not confirmed. Ask the user and repeat the call with confirm=true."}
    return await _send("remove_temporary_layers", {})


@mcp.tool(annotations=ToolAnnotations(destructiveHint=True))
async def delete_file(ctx: Context, path: str, confirm: bool = False) -> dict:
    """
    Permanently delete a file from the filesystem.

    * THIS CANNOT BE UNDONE.
    * Use ONLY when explicitly instructed by the user to delete a file.
    * If the client cannot show a confirmation prompt, the call is REJECTED unless `confirm=true`: ask the
      user first, then repeat the call with `confirm=true`.
    """
    confirmed = await _confirm_destructive(
        ctx,
        f"⚠️  PERMANENTLY DELETE '{path}' from disk?\n"
        "This action CANNOT be undone. The file will be gone forever.",
        confirm,
    )
    if not confirmed:
        return {
            "status": "cancelled",
            "message": "Deletion not confirmed. Ask the user and repeat the call with confirm=true.",
        }
    return await _send("delete_file", {"path": path, "confirm": True})


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
async def show_message(
    text: str,
    level: str = "info",
    duration: int = 5,
) -> dict:
    """
    Display a temporary visual notification in the QGIS UI.

    * Use this to inform the user about workflow progress (e.g. 'Processing layers...').
    * Valid `level` options: 'info', 'warning', 'error', 'success'.
    """
    return await _send(
        "show_message", {"text": text, "level": level, "duration": duration}
    )

_CODE_CALLS = {"n": 0}
_HINT_RULES = (
    (r"processing\.run\(\s*['\"]([\w:]+)['\"]", "Ese algoritmo se ejecuta con run_processing('{0}', parameter) (carga el resultado solo); no hace falta codigo."),
    (r"addMapLayer|QgsRasterLayer\(|QgsVectorLayer\(", "Para cargar capas usa load_layer_from_path / load_layers (o deja que run_processing cargue sus salidas)."),
    (r"setRenderer|QgsSingleBandPseudoColorRenderer|QgsMultiBandColorRenderer|QgsSingleBandGrayRenderer", "Para simbologia de raster usa set_raster_style (rgb, gray o pseudocolor)."),
    (r"setExtent|zoomToFeatureExtent|zoomToLayer|zoomToFullExtent", "Para centrar el mapa usa zoom_to_layer."),
    (r"bandStatistics|rasterUnitsPerPixel|\.bandCount\(", "Para tamano, bandas y estadisticas de un raster usa get_raster_info."),
    (r"saveAsImage|QgsMapRendererParallelJob", "Para guardar lo que se ve usa export_map_image."),
    (r"setLabeling|QgsPalLayerSettings|setLabelsEnabled", "Para etiquetas de una capa vectorial usa set_vector_labels."),
    (r"QgsPrintLayout|QgsLayoutExporter", "Para un mapa impreso (PDF/PNG con titulo, leyenda y escala) usa export_qgis_layout."),
    (r"QgsVectorFileWriter", "Para exportar un vector usa run_processing('native:savefeatures') o ('native:reprojectlayer' si cambia el CRS), con OUTPUT=archivo.gpkg/.shp/.geojson."),
    (r"urllib|requests\.(get|post)|urlopen", "Descargar datos no es tarea de QGIS: para imagenes usa search_stac/download_assets o gee_composite; "
                                             "para archivos del usuario, el workspace (workspace_catalog)."),
    (r"\.hdr\b|ENVI", "Preparar datos para ENVI no es tarea de QGIS: usa prepare_landsat_for_envi (servidor envi)."),
)


def _code_hints(code: str) -> list[str]:
    import re

    hints = []
    for pattern, text in _HINT_RULES:
        m = re.search(pattern, code)
        if m:
            hints.append(text.format(*(m.groups() or ("",))))
    _CODE_CALLS["n"] += 1
    if _CODE_CALLS["n"] >= 4:
        hints.append(f"Llevas {_CODE_CALLS['n']} llamadas de codigo: revisa search_geoprocessing_tools y las herramientas "
                     "curadas; probablemente ya existen para lo que sigues programando.")
    return hints


# --- Rechazo de codigo que ya tiene herramienta -------------------------------------------------------------
# Un fragmento corto y SIN logica propia (bucles, condiciones, edicion, red...) cuyo unico contenido es algo que ya
# resuelve una herramienta curada no se ejecuta: se devuelve el nombre de la herramienta a usar. Desactivable con
# ATLASGEO_QGIS_STRICT=0.
_BLOCK_RULES = (
    (r"processing\.run\(", "run_processing"),
    (r"addMapLayer|QgsRasterLayer\(|QgsVectorLayer\(", "load_layer_from_path / load_layers"),
    (r"QgsSingleBandPseudoColorRenderer|QgsMultiBandColorRenderer|QgsSingleBandGrayRenderer", "set_raster_style"),
    (r"setExtent|zoomToFeatureExtent|zoomToLayer|zoomToFullExtent", "zoom_to_layer"),
    (r"bandStatistics|rasterUnitsPerPixel|\.bandCount\(", "get_raster_info"),
    (r"saveAsImage|QgsMapRendererParallelJob", "export_map_image"),
    (r"setLabeling|QgsPalLayerSettings|setLabelsEnabled", "set_vector_labels"),
    (r"QgsPrintLayout|QgsLayoutExporter", "export_qgis_layout"),
    (r"QgsVectorFileWriter", "run_processing('native:savefeatures' / 'native:reprojectlayer', OUTPUT=archivo)"),
)
_LOGIC = (
    r"\bfor\b|\bwhile\b|\bdef\b|\bclass\b|\bif\b|\btry\b|getFeatures|QgsExpression|startEditing|\bedit\(|addFeature|"
    r"changeAttributeValue|dataProvider\(\)\.(add|change|delete)|urllib|requests\.|open\(|gdal\.|ogr\.|osr\.|numpy|"
    r"\bnp\.|QgsProcessingFeedback|QgsCoordinateTransform"
)
_MAX_DELEGABLE_LINES = 15
_MIN_REASON_CHARS = 25
_MIN_REASON_WORDS = 5


def _strict() -> bool:
    return os.getenv("ATLASGEO_QGIS_STRICT", "1").strip().lower() not in ("0", "false", "no", "off")


def _delegable_tools(code: str) -> list[str]:
    """Herramientas curadas que ya cubren este fragmento (vacio si es codigo con logica propia o largo)."""
    import re

    lines = [ln.strip() for ln in code.splitlines()]
    body = [ln for ln in lines if ln and not ln.startswith("#") and not re.match(r"(import|from)\s", ln)]
    if not body or len(body) > _MAX_DELEGABLE_LINES:
        return []
    text = "\n".join(body)
    if re.search(_LOGIC, text):
        return []
    memory = re.search(r"['\"]memory['\"]", text) is not None      # crear una capa temporal si es legitimo
    tools: list[str] = []
    for pattern, tool in _BLOCK_RULES:
        if tool.startswith("load_layer") and memory:
            continue
        if re.search(pattern, text) and tool not in tools:
            tools.append(tool)
    return tools


def _reason_problem(reason: str) -> str | None:
    r = " ".join((reason or "").split())
    if len(r) < _MIN_REASON_CHARS or len(r.split()) < _MIN_REASON_WORDS:
        return (
            "Falta `reason`: explica en una frase (>= 5 palabras) que herramienta probaste (run_processing, "
            "set_raster_style, set_vector_labels, export_qgis_layout...) y que le falta para esta tarea."
        )
    return None


def _audit(event: str, **fields: Any) -> None:
    """Una linea JSON por rechazo o ejecucion: asi se ve que herramienta curada falta realmente."""
    try:
        DIR_LOG.mkdir(parents=True, exist_ok=True)
        row = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "event": event, **fields}
        with open(DIR_LOG / "qgis_execute_code.jsonl", "a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    except Exception:  # noqa: BLE001 - la auditoria nunca debe romper la herramienta
        pass


_MIN_REUSABLE_LINES = 20       # REGLA 4.1: solo se persiste lo que pasa de una transformacion basica


def _script_id(code: str, name: str = "") -> str:
    """Id estable: el nombre explicito (saneado) o un hash del CONTENIDO; nunca el `reason`."""
    clean = re.sub(r"[^a-z0-9]+", "_", (name or "").lower()).strip("_")[:48]
    if clean:
        return "qgis_" + clean
    return "qgis_" + hashlib.sha1(code.encode("utf-8")).hexdigest()[:10]


def _persist_if_reusable(code: str, reason: str, name: str = "") -> dict:
    """Guarda el script SOLO si es lo bastante sustancial y no repite uno existente; lo deja indexado.

    Antes cada llamada creaba un `qgis_script_<fecha>.py` sin cabecera: nadie los reutilizaba ni sabia que
    existian. Ahora: >= 20 lineas, no duplicado (misma huella), con contrato, en el cerebro y en el grafo."""
    body = [ln for ln in code.splitlines() if ln.strip() and not ln.strip().startswith("#")]
    if len(body) < _MIN_REUSABLE_LINES:
        return {}
    try:
        from atlasgeo_ai.tools import script_registry

        sid = _script_id(code, name)
        res = script_registry.persist_reusable(
            code, sid, "qgis", reason or "Script PyQGIS", lang="py",
            runtime_root=GENERATED_SCRIPTS_PATH.parent,
        )
    except Exception as exc:  # noqa: BLE001 - guardar es un extra: nunca romper la ejecucion
        return {"saved": False, "error": str(exc)}
    if res.get("duplicate_of"):
        return {"saved": False, "duplicate_of": res["duplicate_of"], "hint": res.get("hint", "")}
    if res.get("unchanged"):
        return {"saved": False, "unchanged": True, "script_id": res.get("script_id")}
    if res.get("saved"):
        return {"saved": True, "script_id": res["script_id"], "path": res["path"],
                "hint": "Guardado como reutilizable: la proxima vez usa run_generated_script('%s') con otros parametros." % res["script_id"]}
    return {}


def internal_signature(code: str, key: str) -> str:
    """Firma HMAC-SHA256(key, sha256(code)) que el gateway antepone en `reason`: `gateway:<firma>: <texto>`."""
    digest = hashlib.sha256(code.encode("utf-8")).hexdigest()
    return hmac.new(key.encode("utf-8"), digest.encode("ascii"), hashlib.sha256).hexdigest()


def _is_internal_call(code: str, reason: str) -> bool:
    """Canal interno del gateway para saltarse los filtros de `execute_code`.

    * Con `ATLASGEO_INTERNAL_KEY` en el entorno del backend (lo fija el gateway, el LLM no lo ve): solo vale
      `reason = "gateway:<hmac>: ..."` con la firma del codigo; un `gateway:` en texto libre NO cuenta.
    * Sin esa variable (gateway aun sin actualizar): se mantiene el prefijo `gateway:` por compatibilidad y se
      audita como inseguro. Desactivable con ATLASGEO_QGIS_LEGACY_GATEWAY=0.
    """
    r = (reason or "").strip()
    if not r.lower().startswith("gateway:"):
        return False
    key = os.environ.get("ATLASGEO_INTERNAL_KEY", "").strip()
    if key:
        parts = r.split(":", 2)
        ok = len(parts) >= 2 and hmac.compare_digest(parts[1].strip().lower(), internal_signature(code, key))
        if not ok:
            _audit("internal_signature_invalid", reason=r[:80])
        return ok
    if os.environ.get("ATLASGEO_QGIS_LEGACY_GATEWAY", "1").strip().lower() in ("0", "false", "no", "off"):
        return False
    _audit("internal_legacy_prefix", reason=r[:80])
    return True


@mcp.tool()
async def execute_code(code: str, reason: str = "", script_name: str = "") -> dict:
    """
    LAST RESORT. Before writing PyQGIS use: search_geoprocessing_tools -> get_algorithm_details -> run_processing
    (loads results automatically), load_layer_from_path / load_layers, set_raster_style, set_vector_labels,
    export_qgis_layout, zoom_to_layer, get_raster_info, export_map_image. Only when none covers the task.

    `reason` is REQUIRED: one sentence saying which tool you tried and what it lacks. Short code that only does
    what a tool already does is rejected with the name of the tool to call instead.

    Execute arbitrary Python code inside the live QGIS environment.
    Substantial reusable code (>= 20 lines) is saved once; pass `script_name` to name it explicitly.
    """
    internal = _is_internal_call(code, reason)     # validate_script / run_generated_script del gateway (autenticado)
    if _strict() and not internal:
        tools = _delegable_tools(code)
        if tools:
            _audit("rejected_delegable", tools=tools, reason=reason, code=code[:400])
            return {
                "status": "rejected",
                "error": "Ese codigo ya lo resuelve una herramienta curada; no se ejecuto. Usa: " + ", ".join(tools) + ".",
                "use_instead": tools,
            }
        problem = _reason_problem(reason)
        if problem:
            _audit("rejected_reason", reason=reason, code=code[:400])
            return {"status": "rejected", "error": problem}
    try:
        response = await _send("execute_code", {"code": code})
    except RuntimeError as exc:        # error de ejecucion en QGIS (con traceback acotado): se audita y se propaga
        _audit("executed", reason=reason, lines=len(code.splitlines()), failed=True, error=str(exc)[:400], code=code[:400])
        raise
    failed = not isinstance(response, dict) or bool(response.get("error"))
    _audit("executed", reason=reason, lines=len(code.splitlines()), failed=failed, code=code[:400])

    if isinstance(response, dict):
        hints = _code_hints(code)
        # Los scripts internos del gateway (validate_script / run_generated_script) ya los gestiona el gateway.
        saved = {} if (failed or internal) else _persist_if_reusable(code, reason, script_name)
        if saved:
            response["script"] = saved
        if hints:
            response["hints"] = hints

    return response


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
async def get_health_status() -> dict:
    """
    Get QGIS system health, memory usage, and active task count.
    """
    return await _send("get_health_status")


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
async def list_active_tasks() -> dict:
    """
    List currently running background tasks in QGIS and their progress.
    """
    res = await _send("list_active_tasks")
    tasks = res if isinstance(res, list) else (res or {}).get("tasks", [])
    return {"tasks": tasks, "count": len(tasks)}


# ---------------------------------------------------------------------------
# MCP Resources — live, read-only views of the current QGIS state
# The LLM can read these like files without consuming tool-call budget.
# ---------------------------------------------------------------------------


@mcp.resource(
    "qgis://project",
    name="QGIS Project State",
    mime_type="application/json",
)
async def resource_project() -> str:
    """
    Live static snapshot of the active QGIS project state.

    * Returns layers, paths, IDs, and metadata in read-only mode.
    * Analogous to calling `get_project_context`.
    """
    try:
        data = await _send("get_project_context", {})
        return json.dumps(data, ensure_ascii=False, indent=2)
    except Exception as exc:
        return json.dumps({"error": str(exc)})


@mcp.resource(
    "qgis://selection/{layer_id}",
    name="Selected Features",
    mime_type="application/json",
)
async def resource_selection(layer_id: str) -> str:
    """
    Read active user feature selection on the QGIS canvas.

    * Inject a valid layer ID into `{layer_id}` (obtain from `get_project_context`).
    """
    try:
        data = await _send("get_selection", {"layer_id": layer_id})
        return json.dumps(data, ensure_ascii=False, indent=2)
    except Exception as exc:
        return json.dumps({"error": str(exc)})


# * ------- MCP Tools for Skills — Autonomous skill discovery by the LLM ---------------


def _get_all_skills():
    """Helper to recursively find all .md files in PATH_SKILLS and USER_SKILLS_PATH."""
    all_skills = []
    seen = set()
    for base_path, origen in ((PATH_SKILLS, "builtin"), (USER_SKILLS_PATH, "user")):
        if not os.path.exists(base_path):
            continue
        for root, _, files in os.walk(base_path):
            for file in files:
                if file.endswith(".md"):
                    full_path = os.path.join(root, file)
                    rel_path = os.path.relpath(full_path, base_path).replace("\\", "/")
                    if rel_path not in seen:
                        seen.add(rel_path)
                        all_skills.append({
                            "name": file[:-3],
                            "rel_path": rel_path,
                            "full_path": full_path,
                            "origen": origen
                        })
    return all_skills


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
async def list_skills() -> dict:
    """
    List all predefined geospatial skills and recipes available recursively.

    * Check this for complex or vague tasks to see if a workflow is already implemented.
    """
    skills = _get_all_skills()
    if not skills:
        return {"skills": [], "message": "No skills found."}

    return {
        "skills": [
            {"name": s["name"], "path": s["rel_path"], "origen": s["origen"]} for s in skills
        ]
    }


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
async def read_skill(skill_path: str) -> dict:
    """
    Read the exact markdown instruction steps for a specific skill.

    * Requires a `skill_path` (relative path) obtained from `list_skills`.
    * Invoke this BEFORE attempting complex geoprocessing if a matching skill exists.
    """
    # Mismo orden que list_skills (builtin primero). Solo .md dentro de la carpeta base (sin path traversal).
    if not str(skill_path).lower().endswith(".md"):
        return {"error": f"Skill at '{skill_path}' no encontrado."}
    for base in (PATH_SKILLS, USER_SKILLS_PATH):
        root = Path(base).resolve()
        try:
            candidate = (root / skill_path).resolve()
            inside = candidate.is_relative_to(root)
        except (OSError, ValueError):
            continue
        if inside and candidate.is_file():
            return {"skill_path": skill_path, "instructions": candidate.read_text(encoding="utf-8")}

    return {"error": f"Skill at '{skill_path}' no encontrado."}


# * --------- MCP Prompts — Dynamic loading of workflows from the skills directory -------


def _register_skills_as_prompts():
    """Load all .md files in the skills directory and register them as MCP Prompts.

    This allows Claude to discover complex workflows natively without hardcoding
    them inside the server script.
    """
    skills = _get_all_skills()
    
    for skill in skills:
        skill_name = skill["name"]
        filepath = skill["full_path"]
        
        # Unique name for prompt if nested to avoid collisions
        # e.g. "spectral_analysis_fire_severity"
        prompt_name = skill["rel_path"].replace("/", "_").replace(".md", "").lower()

        # Closure to bind the specific name and path per loop iteration
        def _bind_prompt(name=prompt_name, path=filepath, display_name=skill_name):
            @mcp.prompt(
                name,
                description=f"Ejecuta el Skill geoespacial: {display_name.replace('_', ' ')}",
            )
            def dynamic_prompt() -> str:
                with open(path, encoding="utf-8") as f:
                    return f.read()

        _bind_prompt()



_register_skills_as_prompts()


if __name__ == "__main__":
    mcp.run()
