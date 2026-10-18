# ==============================================================================
# SCRIPT_ID: odm_mcp_server
# DESCRIPTION: Servidor MCP cliente HTTP para la API REST de NodeODM/WebODM
#   (fotogrametría: ortomosaico, nube de puntos, malla 3D a partir de fotos
#   aéreas). Usa únicamente la librería estándar (urllib.request) para no
#   añadir una dependencia nueva solo para esto: httpx no es dependencia del
#   proyecto (ver pyproject.toml) y el cliente HTTP que necesita NodeODM es
#   simple (multipart upload + GET de estado/descarga).
# INPUTS: {"images_dir": "str carpeta con fotos", "odm_url": "str URL base de NodeODM (default: env ODM_URL o http://localhost:3000; token: env ODM_TOKEN)"}
# OUTPUTS: {"dict/list[dict]": "task_id, estado o rutas de salida descargadas"}
# DEPENDENCIES: [ninguna externa — solo stdlib: urllib, zipfile, mimetypes]
# EPSG_TARGET: n/a (no procesa geometrías directamente, delega en NodeODM)
# ==============================================================================
"""Servidor MCP cliente de NodeODM/WebODM (fotogrametría).

No requiere ninguna librería pesada opcional: todo el cliente HTTP se
construye con la librería estándar de Python (`urllib.request` para las
peticiones, `zipfile` para descomprimir resultados). Requiere un NodeODM
corriendo y accesible en `odm_url` (por defecto la env ODM_URL, o
http://localhost:3000); si hay ODM_TOKEN se envía como `?token=`. Si no hay
nada escuchando, cada tool devuelve un error de conexión claro en vez de una
excepción cruda.

Las peticiones son bloqueantes, así que cada tool las ejecuta en un hilo
(`asyncio.to_thread`) para no congelar el event loop del servidor MCP; la
subida de fotos y la descarga del zip pasan por archivos temporales en disco
en lugar de cargarse enteras en RAM.

Referencia de la API REST usada: NodeODM docs
https://github.com/OpenDroneMap/NodeODM/blob/master/docs/index.adoc
"""

from __future__ import annotations

import asyncio
import json
import mimetypes
import os
import shutil
import tempfile
import uuid as uuidlib
import zipfile
from typing import Any
from urllib import error as urlerror
from urllib import request as urlrequest
from urllib.parse import quote, urlencode, urlsplit

from mcp.server.fastmcp import FastMCP

from atlasgeo_ai.builtin_mcps import get_logger

log = get_logger("odm-mcp", server_name="odm")

mcp = FastMCP("ODM-Server")

_IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".tif", ".tiff"}
_DEFAULT_TIMEOUT_S = 120
_TRANSFER_TIMEOUT_S = 600
_FALLBACK_URL = "http://localhost:3000"
_MAX_UNZIPPED_BYTES = 50 * 1024 ** 3   # tope de tamaño descomprimido (zip bomb)
_MAX_ZIP_ENTRIES = 200_000


def _base_url(odm_url: str = "") -> str:
    """URL base de NodeODM: argumento explícito > env ODM_URL > localhost:3000."""
    base = (odm_url or os.getenv("ODM_URL") or _FALLBACK_URL).strip().rstrip("/")
    # urllib tambien abre file://, ftp://... : un odm_url hostil leeria archivos locales (LFI/SSRF).
    if urlsplit(base).scheme.lower() not in ("http", "https"):
        raise ValueError(f"odm_url debe empezar por http:// o https:// (recibido: {_short_url(base)!r})")
    return base


def _short_url(value: str) -> str:
    return value if len(value) <= 80 else value[:77] + "..."


def _url(odm_url: str, path: str, **query: Any) -> str:
    """Arma la URL de un endpoint; agrega `token` (env ODM_TOKEN) si está definido."""
    token = os.getenv("ODM_TOKEN", "")
    if token:
        query["token"] = token
    qs = urlencode(query)
    return f"{_base_url(odm_url)}{path}" + (f"?{qs}" if qs else "")


def _safe_url(url: str) -> str:
    """Quita el token de la URL para no escribirlo en logs ni en errores."""
    return url.replace("?token=", "?\x00").replace("&token=", "&\x00").split("\x00")[0].rstrip("?&")


def _write_multipart(out, fields: dict[str, str], file_paths: list[str], file_field: str = "images") -> str:
    """Escribe un multipart/form-data en `out` (archivo) por bloques; devuelve el boundary.

    Las fotos se copian en streaming: miles de imágenes no caben en RAM.
    """
    boundary = uuidlib.uuid4().hex

    def _clean(text: str) -> str:
        # Un nombre con comillas o CR/LF rompería la cabecera multipart (inyección de campos).
        return "".join("_" if c in '"\r\n\x00' else c for c in str(text))

    def _w(s: str) -> None:
        out.write(s.encode("utf-8"))

    for name, value in fields.items():
        _w(f"--{boundary}\r\n")
        _w(f'Content-Disposition: form-data; name="{_clean(name)}"\r\n\r\n')
        _w(f"{value}\r\n")

    for path in file_paths:
        filename = _clean(os.path.basename(path))
        ctype = mimetypes.guess_type(filename)[0] or "application/octet-stream"
        _w(f"--{boundary}\r\n")
        _w(f'Content-Disposition: form-data; name="{_clean(file_field)}"; filename="{filename}"\r\n')
        _w(f"Content-Type: {ctype}\r\n\r\n")
        with open(path, "rb") as fh:
            shutil.copyfileobj(fh, out, 1024 * 1024)
        _w("\r\n")

    _w(f"--{boundary}--\r\n")
    return boundary


def _conn_error(odm_url: str, exc: urlerror.URLError) -> dict[str, Any]:
    return {
        "error": f"No se pudo conectar a NodeODM en '{_base_url(odm_url)}': {exc.reason}. "
                 "¿Está corriendo el servidor? (la URL se toma de odm_url o de la env ODM_URL)"
    }


def _request_json(
    url: str,
    method: str = "GET",
    data: Any = None,
    headers: dict[str, str] | None = None,
    timeout: float = _DEFAULT_TIMEOUT_S,
    odm_url: str = "",
) -> Any:
    """Ejecuta una petición HTTP y parsea la respuesta como JSON (bloqueante: usar to_thread).

    Devuelve {"error": "..."} en caso de fallo de red/HTTP en vez de lanzar.
    """
    req = urlrequest.Request(url, data=data, method=method, headers=headers or {})
    shown = _safe_url(url)
    try:
        with urlrequest.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
            return json.loads(raw) if raw else {}
    except urlerror.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace") if hasattr(exc, "read") else ""
        log.error(f"[odm] HTTPError {exc.code} en {shown}: {body}")
        return {"error": f"NodeODM respondió {exc.code} para {shown}: {body or exc.reason}"}
    except urlerror.URLError as exc:
        log.error(f"[odm] no se pudo conectar a {shown}: {exc}")
        return _conn_error(odm_url, exc)
    except Exception as exc:  # noqa: BLE001
        log.error(f"[odm] error inesperado en {shown}: {exc}")
        return {"error": f"Error inesperado llamando a NodeODM: {exc}"}


def _upload_task(url: str, fields: dict[str, str], files: list[str], odm_url: str) -> dict[str, Any]:
    """Arma el multipart en un temporal en disco y lo sube con Content-Length (sin cargarlo en RAM)."""
    with tempfile.TemporaryFile() as tmp:
        boundary = _write_multipart(tmp, fields, files)
        size = tmp.tell()
        tmp.seek(0)
        return _request_json(
            url,
            method="POST",
            data=tmp,
            timeout=_TRANSFER_TIMEOUT_S,
            odm_url=odm_url,
            headers={
                "Content-Type": f"multipart/form-data; boundary={boundary}",
                "Content-Length": str(size),
            },
        )


@mcp.tool()
async def start_reconstruction(
    images_dir: str, odm_url: str = "", options: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Sube todas las imágenes de una carpeta a NodeODM y lanza una reconstrucción.

    `images_dir` debe contener las fotos aéreas (.jpg/.jpeg/.png/.tif/.tiff).
    `options` son parámetros opcionales del pipeline ODM (ej.
    {"dsm": True, "orthophoto-resolution": 5}) que se traducen al formato
    NodeODM [{"name": k, "value": v}, ...]. Devuelve el `task_id` (uuid) para
    usar en `get_task_status`/`download_outputs`. `odm_url` vacío usa la env
    ODM_URL (o http://localhost:3000); ODM_TOKEN se envía si está definido.
    """
    if not os.path.isdir(images_dir):
        return {"error": f"El directorio no existe: {images_dir}"}

    files = sorted(
        os.path.join(images_dir, f)
        for f in os.listdir(images_dir)
        if os.path.splitext(f)[1].lower() in _IMAGE_EXTS and os.path.isfile(os.path.join(images_dir, f))
    )
    if not files:
        return {"error": f"No se encontraron imágenes ({sorted(_IMAGE_EXTS)}) en {images_dir}"}

    fields = {"name": os.path.basename(os.path.normpath(images_dir)) or "atlasgeo-odm-task"}
    if options:
        fields["options"] = json.dumps([{"name": k, "value": v} for k, v in options.items()])

    try:
        result = await asyncio.to_thread(_upload_task, _url(odm_url, "/task/new"), fields, files, odm_url)
    except OSError as exc:  # foto ilegible/borrada a mitad de la subida, disco temporal lleno...
        log.error(f"[odm] no se pudo preparar la subida: {exc}")
        return {"error": f"No se pudieron leer/preparar las fotos para subir: {exc}"}
    if "error" in result:
        return result

    task_id = result.get("uuid")
    log.info(f"[odm] tarea creada en {_base_url(odm_url)}: {task_id} ({len(files)} imágenes)")
    return {"task_id": task_id, "images_uploaded": len(files), "raw_response": result}


@mcp.tool()
async def get_task_status(task_id: str, odm_url: str = "") -> dict[str, Any]:
    """Consulta el estado/progreso de una tarea de reconstrucción ODM (GET /task/{id}/info)."""
    url = _url(odm_url, f"/task/{quote(task_id, safe='')}/info")
    return await asyncio.to_thread(_request_json, url, odm_url=odm_url)


def _post_form(odm_url: str, path: str, fields: dict[str, str]) -> dict[str, Any]:
    """POST application/x-www-form-urlencoded a NodeODM (cancel/remove/restart)."""
    return _request_json(
        _url(odm_url, path),
        method="POST",
        data=urlencode(fields).encode("utf-8"),
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        odm_url=odm_url,
    )


@mcp.tool()
async def cancel_task(task_id: str, odm_url: str = "") -> dict[str, Any]:
    """Cancela una tarea ODM en curso (POST /task/cancel). Los resultados parciales se conservan
    en el servidor hasta que la elimines con remove_task."""
    res = await asyncio.to_thread(_post_form, odm_url, "/task/cancel", {"uuid": task_id})
    if "error" not in res:
        log.info(f"[odm] tarea {task_id} cancelada")
    return res


@mcp.tool()
async def remove_task(task_id: str, odm_url: str = "") -> dict[str, Any]:
    """Elimina una tarea ODM y sus archivos del servidor NodeODM (POST /task/remove).
    Descarga antes los resultados con download_outputs: es irreversible."""
    res = await asyncio.to_thread(_post_form, odm_url, "/task/remove", {"uuid": task_id})
    if "error" not in res:
        log.info(f"[odm] tarea {task_id} eliminada")
    return res


def _get_text(url: str, odm_url: str) -> dict[str, Any]:
    req = urlrequest.Request(url, method="GET")
    try:
        with urlrequest.urlopen(req, timeout=_DEFAULT_TIMEOUT_S) as resp:
            return {"text": resp.read().decode("utf-8", errors="replace")}
    except urlerror.HTTPError as exc:
        return {"error": f"NodeODM respondió {exc.code} para {_safe_url(url)}"}
    except urlerror.URLError as exc:
        return _conn_error(odm_url, exc)
    except Exception as exc:  # noqa: BLE001 - timeout de lectura, conexion cortada a mitad...
        log.error(f"[odm] error leyendo {_safe_url(url)}: {exc}")
        return {"error": f"Error inesperado llamando a NodeODM: {exc}"}


@mcp.tool()
async def get_task_output(task_id: str, line: int = 0, odm_url: str = "") -> dict[str, Any]:
    """Devuelve el log de consola de una tarea desde la línea `line` (GET /task/{id}/output).
    Úsalo para diagnosticar por qué falló (p. ej. pocas fotos con solape)."""
    url = _url(odm_url, f"/task/{quote(task_id, safe='')}/output", line=int(line))
    res = await asyncio.to_thread(_get_text, url, odm_url)
    if "error" in res:
        return res
    lines = res["text"].splitlines()
    return {"task_id": task_id, "from_line": int(line), "lines": lines[-200:], "total_returned": len(lines)}


@mcp.tool()
async def list_tasks(odm_url: str = "") -> list[dict[str, Any]]:
    """Lista los ids de las tareas (proyectos) activos/registrados en el NodeODM (GET /task/list)."""
    data = await asyncio.to_thread(_request_json, _url(odm_url, "/task/list"), odm_url=odm_url)
    if isinstance(data, dict):
        return [data]
    return data if isinstance(data, list) else [data]


def _download_zip(url: str, odm_url: str, output_dir: str) -> dict[str, Any]:
    """Descarga el zip a un temporal en disco (sin cargarlo en RAM) y lo extrae."""
    req = urlrequest.Request(url, method="GET")
    shown = _safe_url(url)
    with tempfile.TemporaryFile() as tmp:
        try:
            with urlrequest.urlopen(req, timeout=_TRANSFER_TIMEOUT_S) as resp:
                shutil.copyfileobj(resp, tmp, 1024 * 1024)
        except urlerror.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace") if hasattr(exc, "read") else ""
            log.error(f"[odm] HTTPError {exc.code} descargando {shown}: {body}")
            return {"error": f"NodeODM respondió {exc.code} descargando resultados: {body or exc.reason}"}
        except urlerror.URLError as exc:
            log.error(f"[odm] no se pudo conectar a {shown}: {exc}")
            return _conn_error(odm_url, exc)
        except Exception as exc:  # noqa: BLE001
            log.error(f"[odm] error inesperado descargando {shown}: {exc}")
            return {"error": f"Error inesperado descargando resultados: {exc}"}

        tmp.seek(0)
        try:
            os.makedirs(output_dir, exist_ok=True)
            with zipfile.ZipFile(tmp) as zf:
                infos = zf.infolist()
                if len(infos) > _MAX_ZIP_ENTRIES or sum(i.file_size for i in infos) > _MAX_UNZIPPED_BYTES:
                    return {"error": "El ZIP de NodeODM excede el tamaño o nº de archivos permitido; "
                                     "no se extrajo (posible zip bomb)."}
                names = zf.namelist()
                zf.extractall(output_dir)  # zipfile neutraliza rutas con '..' y absolutas
        except zipfile.BadZipFile as exc:
            return {"error": f"La respuesta de NodeODM no es un ZIP válido (¿la tarea no terminó?): {exc}"}
        except (OSError, RuntimeError) as exc:  # output_dir invalido, disco lleno, zip cifrado
            return {"error": f"No se pudo extraer el ZIP en '{output_dir}': {exc}"}
    return {"names": names}


@mcp.tool()
async def download_outputs(task_id: str, output_dir: str, odm_url: str = "") -> dict[str, Any]:
    """Descarga y descomprime todos los resultados de una tarea ODM completada.

    Llama a GET /task/{id}/download/all.zip (ortomosaico, nube de puntos,
    malla 3D, reportes) y extrae el contenido en `output_dir`. La tarea debe
    estar en estado COMPLETED en NodeODM; si no, la descarga fallará con un
    error HTTP que se reporta tal cual.
    """
    url = _url(odm_url, f"/task/{quote(task_id, safe='')}/download/all.zip")
    res = await asyncio.to_thread(_download_zip, url, odm_url, output_dir)
    if "error" in res:
        return res
    names = res["names"]
    log.info(f"[odm] descargados {len(names)} archivos de la tarea {task_id} en {output_dir}")
    return {"task_id": task_id, "output_dir": output_dir, "files_extracted": len(names), "files": names}


if __name__ == "__main__":
    mcp.run(transport="stdio")
