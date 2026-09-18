# ==============================================================================
# SCRIPT_ID: odm_mcp_server
# DESCRIPTION: Servidor MCP cliente HTTP para la API REST de NodeODM/WebODM
#   (fotogrametría: ortomosaico, nube de puntos, malla 3D a partir de fotos
#   aéreas). Usa únicamente la librería estándar (urllib.request) para no
#   añadir una dependencia nueva solo para esto: httpx no es dependencia del
#   proyecto (ver pyproject.toml) y el cliente HTTP que necesita NodeODM es
#   simple (multipart upload + GET de estado/descarga).
# INPUTS: {"images_dir": "str carpeta con fotos", "odm_url": "str URL base de NodeODM (default http://localhost:3000)"}
# OUTPUTS: {"dict/list[dict]": "task_id, estado o rutas de salida descargadas"}
# DEPENDENCIES: [ninguna externa — solo stdlib: urllib, zipfile, mimetypes]
# EPSG_TARGET: n/a (no procesa geometrías directamente, delega en NodeODM)
# ==============================================================================
"""Servidor MCP cliente de NodeODM/WebODM (fotogrametría).

No requiere ninguna librería pesada opcional: todo el cliente HTTP se
construye con la librería estándar de Python (`urllib.request` para las
peticiones, `zipfile` para descomprimir resultados). Requiere un NodeODM
corriendo y accesible en `odm_url` (por defecto http://localhost:3000); si no
hay nada escuchando ahí, cada tool devuelve un error de conexión claro en vez
de una excepción cruda.

Referencia de la API REST usada: NodeODM docs
https://github.com/OpenDroneMap/NodeODM/blob/master/docs/index.adoc
"""

from __future__ import annotations

import io
import json
import mimetypes
import os
import uuid as uuidlib
import zipfile
from typing import Any
from urllib import error as urlerror
from urllib import request as urlrequest

from mcp.server.fastmcp import FastMCP

from atlas_ai.builtin_mcps import get_logger

log = get_logger("odm-mcp", server_name="odm")

mcp = FastMCP("ODM-Server")

_IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".tif", ".tiff"}
_DEFAULT_TIMEOUT_S = 120


def _multipart_body(
    fields: dict[str, str], file_paths: list[str], file_field: str = "images"
) -> tuple[bytes, str]:
    """Construye a mano un cuerpo multipart/form-data (sin dependencias externas)."""
    boundary = uuidlib.uuid4().hex
    buf = io.BytesIO()

    def _w(s: str) -> None:
        buf.write(s.encode("utf-8"))

    for name, value in fields.items():
        _w(f"--{boundary}\r\n")
        _w(f'Content-Disposition: form-data; name="{name}"\r\n\r\n')
        _w(f"{value}\r\n")

    for path in file_paths:
        filename = os.path.basename(path)
        ctype = mimetypes.guess_type(filename)[0] or "application/octet-stream"
        _w(f"--{boundary}\r\n")
        _w(f'Content-Disposition: form-data; name="{file_field}"; filename="{filename}"\r\n')
        _w(f"Content-Type: {ctype}\r\n\r\n")
        with open(path, "rb") as fh:
            buf.write(fh.read())
        _w("\r\n")

    _w(f"--{boundary}--\r\n")
    return buf.getvalue(), boundary


def _request_json(
    url: str, method: str = "GET", data: bytes | None = None, headers: dict[str, str] | None = None
) -> dict[str, Any]:
    """Ejecuta una petición HTTP y parsea la respuesta como JSON.

    Devuelve {"error": "..."} en caso de fallo de red/HTTP en vez de lanzar.
    """
    req = urlrequest.Request(url, data=data, method=method, headers=headers or {})
    try:
        with urlrequest.urlopen(req, timeout=_DEFAULT_TIMEOUT_S) as resp:
            raw = resp.read().decode("utf-8")
            return json.loads(raw) if raw else {}
    except urlerror.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace") if hasattr(exc, "read") else ""
        log.error(f"[odm] HTTPError {exc.code} en {url}: {body}")
        return {"error": f"NodeODM respondió {exc.code} para {url}: {body or exc.reason}"}
    except urlerror.URLError as exc:
        log.error(f"[odm] no se pudo conectar a {url}: {exc}")
        return {"error": f"No se pudo conectar a NodeODM en '{url}': {exc.reason}. ¿Está corriendo el servidor?"}
    except Exception as exc:  # noqa: BLE001
        log.error(f"[odm] error inesperado en {url}: {exc}")
        return {"error": f"Error inesperado llamando a NodeODM: {exc}"}


@mcp.tool()
async def start_reconstruction(
    images_dir: str, odm_url: str = "http://localhost:3000", options: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Sube todas las imágenes de una carpeta a NodeODM y lanza una reconstrucción.

    `images_dir` debe contener las fotos aéreas (.jpg/.jpeg/.png/.tif/.tiff).
    `options` son parámetros opcionales del pipeline ODM (ej.
    {"dsm": True, "orthophoto-resolution": 5}) que se traducen al formato
    NodeODM [{"name": k, "value": v}, ...]. Devuelve el `task_id` (uuid) para
    usar en `get_task_status`/`download_outputs`. Requiere un NodeODM
    corriendo y accesible en `odm_url` — no se puede verificar sin una
    instancia real; este cliente solo arma la petición REST correcta.
    """
    if not os.path.isdir(images_dir):
        return {"error": f"El directorio no existe: {images_dir}"}

    files = sorted(
        os.path.join(images_dir, f)
        for f in os.listdir(images_dir)
        if os.path.splitext(f)[1].lower() in _IMAGE_EXTS
    )
    if not files:
        return {"error": f"No se encontraron imágenes ({sorted(_IMAGE_EXTS)}) en {images_dir}"}

    fields = {"name": os.path.basename(os.path.normpath(images_dir)) or "atlasai-odm-task"}
    if options:
        fields["options"] = json.dumps([{"name": k, "value": v} for k, v in options.items()])

    body, boundary = _multipart_body(fields, files)
    url = f"{odm_url.rstrip('/')}/task/new"
    result = _request_json(
        url,
        method="POST",
        data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
    )
    if "error" in result:
        return result

    task_id = result.get("uuid")
    log.info(f"[odm] tarea creada en {odm_url}: {task_id} ({len(files)} imágenes)")
    return {"task_id": task_id, "images_uploaded": len(files), "raw_response": result}


@mcp.tool()
async def get_task_status(task_id: str, odm_url: str = "http://localhost:3000") -> dict[str, Any]:
    """Consulta el estado/progreso de una tarea de reconstrucción ODM (GET /task/{id}/info)."""
    url = f"{odm_url.rstrip('/')}/task/{task_id}/info"
    return _request_json(url, method="GET")


def _post_form(odm_url: str, path: str, fields: dict[str, str]) -> dict[str, Any]:
    """POST application/x-www-form-urlencoded a NodeODM (cancel/remove/restart)."""
    from urllib.parse import urlencode

    return _request_json(
        f"{odm_url.rstrip('/')}{path}",
        method="POST",
        data=urlencode(fields).encode("utf-8"),
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )


@mcp.tool()
async def cancel_task(task_id: str, odm_url: str = "http://localhost:3000") -> dict[str, Any]:
    """Cancela una tarea ODM en curso (POST /task/cancel). Los resultados parciales se conservan
    en el servidor hasta que la elimines con remove_task."""
    res = _post_form(odm_url, "/task/cancel", {"uuid": task_id})
    if "error" not in res:
        log.info(f"[odm] tarea {task_id} cancelada")
    return res


@mcp.tool()
async def remove_task(task_id: str, odm_url: str = "http://localhost:3000") -> dict[str, Any]:
    """Elimina una tarea ODM y sus archivos del servidor NodeODM (POST /task/remove).
    Descarga antes los resultados con download_outputs: es irreversible."""
    res = _post_form(odm_url, "/task/remove", {"uuid": task_id})
    if "error" not in res:
        log.info(f"[odm] tarea {task_id} eliminada")
    return res


@mcp.tool()
async def get_task_output(task_id: str, line: int = 0, odm_url: str = "http://localhost:3000") -> dict[str, Any]:
    """Devuelve el log de consola de una tarea desde la línea `line` (GET /task/{id}/output).
    Úsalo para diagnosticar por qué falló (p. ej. pocas fotos con solape)."""
    url = f"{odm_url.rstrip('/')}/task/{task_id}/output?line={int(line)}"
    req = urlrequest.Request(url, method="GET")
    try:
        with urlrequest.urlopen(req, timeout=_DEFAULT_TIMEOUT_S) as resp:
            text = resp.read().decode("utf-8", errors="replace")
    except urlerror.HTTPError as exc:
        return {"error": f"NodeODM respondió {exc.code} para {url}"}
    except urlerror.URLError as exc:
        return {"error": f"No se pudo conectar a NodeODM en '{odm_url}': {exc.reason}. ¿Está corriendo el servidor?"}
    lines = text.splitlines()
    return {"task_id": task_id, "from_line": int(line), "lines": lines[-200:], "total_returned": len(lines)}


@mcp.tool()
async def list_tasks(odm_url: str = "http://localhost:3000") -> list[dict[str, Any]]:
    """Lista los ids de las tareas (proyectos) activos/registrados en el NodeODM (GET /task/list)."""
    url = f"{odm_url.rstrip('/')}/task/list"
    req = urlrequest.Request(url, method="GET")
    try:
        with urlrequest.urlopen(req, timeout=_DEFAULT_TIMEOUT_S) as resp:
            raw = resp.read().decode("utf-8")
            data = json.loads(raw) if raw else []
            return data if isinstance(data, list) else [data]
    except urlerror.URLError as exc:
        log.error(f"[odm] no se pudo conectar a {url}: {exc}")
        return [{"error": f"No se pudo conectar a NodeODM en '{odm_url}': {exc.reason}. ¿Está corriendo el servidor?"}]
    except Exception as exc:  # noqa: BLE001
        log.error(f"[odm] error inesperado en {url}: {exc}")
        return [{"error": f"Error inesperado llamando a NodeODM: {exc}"}]


@mcp.tool()
async def download_outputs(
    task_id: str, output_dir: str, odm_url: str = "http://localhost:3000"
) -> dict[str, Any]:
    """Descarga y descomprime todos los resultados de una tarea ODM completada.

    Llama a GET /task/{id}/download/all.zip (ortomosaico, nube de puntos,
    malla 3D, reportes) y extrae el contenido en `output_dir`. La tarea debe
    estar en estado COMPLETED en NodeODM; si no, la descarga fallará con un
    error HTTP que se reporta tal cual.
    """
    url = f"{odm_url.rstrip('/')}/task/{task_id}/download/all.zip"
    req = urlrequest.Request(url, method="GET")
    try:
        with urlrequest.urlopen(req, timeout=600) as resp:
            zip_bytes = resp.read()
    except urlerror.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace") if hasattr(exc, "read") else ""
        log.error(f"[odm] HTTPError {exc.code} descargando {url}: {body}")
        return {"error": f"NodeODM respondió {exc.code} descargando resultados: {body or exc.reason}"}
    except urlerror.URLError as exc:
        log.error(f"[odm] no se pudo conectar a {url}: {exc}")
        return {"error": f"No se pudo conectar a NodeODM en '{odm_url}': {exc.reason}. ¿Está corriendo el servidor?"}
    except Exception as exc:  # noqa: BLE001
        log.error(f"[odm] error inesperado descargando {url}: {exc}")
        return {"error": f"Error inesperado descargando resultados: {exc}"}

    try:
        os.makedirs(output_dir, exist_ok=True)
        with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
            names = zf.namelist()
            zf.extractall(output_dir)
    except zipfile.BadZipFile as exc:
        return {"error": f"La respuesta de NodeODM no es un ZIP válido (¿la tarea no terminó?): {exc}"}

    log.info(f"[odm] descargados {len(names)} archivos de la tarea {task_id} en {output_dir}")
    return {"task_id": task_id, "output_dir": output_dir, "files_extracted": len(names), "files": names}


if __name__ == "__main__":
    mcp.run(transport="stdio")
