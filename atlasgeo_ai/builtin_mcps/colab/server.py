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

from atlasgeo_ai.builtin_mcps.colab.engine import auth, outputs, runtimes, session, settings
from atlasgeo_ai.builtin_mcps.colab.engine.errors import ColabError
from atlasgeo_ai.builtin_mcps.server_kit import AtlasGeoFastMCP

log = logging.getLogger(__name__)

mcp = AtlasGeoFastMCP("colab", "Colab-Server")

IDLE_CHECK_S = 60
DOWNLOAD_SUBDIR = ("outputs", "colab")


async def _call(fn: Callable[..., Any], *args: Any, **kwargs: Any) -> dict[str, Any]:
    """Ejecuta el motor fuera del bucle; un ColabError vuelve como {"error": ...} (mensaje accionable)."""
    try:
        return await asyncio.to_thread(fn, *args, **kwargs)
    except ColabError as exc:
        return {"error": str(exc)}


def _workspace_root(workspace: str) -> Path:
    from atlasgeo_ai.gateway.pathguard import workspace_roots

    root = workspace_roots().get(str(workspace or "").strip())
    if root is None:
        raise ColabError("Hace falta un workspace: elige uno con workspace_select (o pasa `workspace`).")
    return root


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
async def colab_connect(accelerator: str = "CPU") -> dict[str, Any]:
    """Enciende (o reutiliza) la maquina de Colab del usuario. `accelerator`: CPU (por defecto); GPU (T4...) o TPU
    (V5E1) solo si el usuario lo permitio. colab_run_code conecta CPU solo si no hay maquina: usa esta tool cuando
    necesites otra. La maquina se comparte con el usuario y se apaga sola tras la inactividad configurada."""
    return await _call(session.shared().connect, accelerator, source="llm")


def _run(code: str, timeout_s: int) -> dict[str, Any]:
    record = session.shared().run(code, source="llm", idle_timeout=timeout_s or None)
    folder = session.execution_folder(record["id"]) or settings.executions_dir() / record["id"]
    out = {"execution_id": record["id"], "status": record["status"], **outputs.llm_summary(record["outputs"], folder)}
    for key in ("notice", "message"):
        if record.get(key):
            out[key] = record[key]
    return out


@mcp.tool()
async def colab_run_code(code: str, timeout_s: int = 0) -> dict[str, Any]:
    """Ejecuta Python en la maquina de Colab del usuario (kernel compartido: las variables siguen vivas entre
    llamadas). Para trabajo pesado: analisis espacial (geopandas, rasterio, pysal/esda), estadistica, entrenamiento
    de modelos (scikit-learn, xgboost, torch, tensorflow) y Earth Engine en Python (`ee` ya inicializado con el
    proyecto del usuario si GEE esta configurado). La carpeta de trabajo es /content/atlasgeo: sube entradas con
    colab_upload y baja productos con colab_download. Graficos, tablas y mapas (folium, geemap.Map, ipyleaflet) se ven en
    la pestaña Colab de la WebUI (los widgets sin callbacks de Python); aqui vuelven el texto, el error y las rutas de esas figuras. Usa `print` para lo que necesites leer.
    `timeout_s`: segundos maximos SIN mensajes del kernel (0 = sin limite; no corta una ejecucion que sigue
    imprimiendo). Si no hay maquina, conecta una CPU."""
    return await _call(_run, code, timeout_s)


@mcp.tool()
async def colab_files(path: str = "") -> dict[str, Any]:
    """Lista la carpeta de trabajo de la maquina de Colab (/content/atlasgeo) o una subcarpeta (`path` relativa)."""
    return await _call(lambda: {"path": path or ".", "items": session.shared().contents().list(path)})


def _upload(path: str, remote: str) -> dict[str, Any]:
    from atlasgeo_ai.gateway.pathguard import within_workspace
    from atlasgeo_ai.paths import biblioteca_dir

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
    root = _workspace_root(workspace)
    dest = root.joinpath(*DOWNLOAD_SUBDIR, Path(remote.replace("\\", "/")).name)
    return session.shared().contents().download(remote, dest)


@mcp.tool()
async def colab_download(remote: str, workspace: str = "") -> dict[str, Any]:
    """Baja un producto de la carpeta de trabajo de Colab a `<workspace>/outputs/colab/` (nunca sobrescribe: si el
    nombre existe agrega _2, _3...). Para carpetas, comprimelas antes en Colab (shutil.make_archive). Hasta 1 GB."""
    return await _call(_download, remote, workspace)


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
    maquina que no se bajaron). Usala al terminar una tarea larga si el usuario no la sigue usando."""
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
    mcp.run()
