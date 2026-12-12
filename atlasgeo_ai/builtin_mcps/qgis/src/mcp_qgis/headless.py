"""QGIS SIN VENTANA: procesar con QGIS cerrado (solo procesamiento; sin ventana no hay mapa donde cargar capas).

``connection.send`` lo usa para los comandos de ``COMMANDS`` cuando QGIS no esta abierto (modo ``auto``) o siempre
(modo ``headless``). Cada pedido lanza el Python de QGIS sin interfaz (``python-qgis.bat`` de la instalacion de
QGIS/OSGeo4W) con ``headless_worker.py``, que responde con el mismo formato que el plugin. Un proceso por pedido:
tarda unos segundos en arrancar, pero no deja nada abierto ni comparte estado entre llamadas.

Variables: ``QGIS_MCP_MODE`` (``auto`` por defecto | ``live`` solo con la ventana | ``headless`` siempre sin ella)
y ``QGIS_PYTHON`` (ruta a ``python-qgis.bat`` si no esta en una instalacion estandar).
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import subprocess
from pathlib import Path
from typing import Any

from atlasgeo_ai.builtin_mcps import osgeo_install
from src.setting.config import QGIS_TOOLS_PATH

logger = logging.getLogger(__name__)

# Comando que ejecuta PyQGIS (en el plugin y sin ventana): el de la tool `run_qgis_code`; los fragmentos fijos
# (modelos, guardas de run_processing) tambien van por el.
CODE_COMMAND = "run_qgis_code"
# Comandos que funcionan sin la ventana (procesar).
COMMANDS = frozenset({"search_geoprocessing_tools", "get_algorithm_details", "run_processing", CODE_COMMAND,
                      "refresh_atlasgeo_tools"})
TOOLS_ENV = "ATLASGEO_QGIS_TOOLS_DIR"   # carpeta del grupo AtlasGeo-AI que lee headless_worker.py
MODES = ("auto", "live", "headless")
MARKER = "@@ATLASGEO_QGIS@@"            # el mismo que escribe headless_worker.py
MODE_TAG = "headless"                   # `mode` de las respuestas sin ventana (headless_worker.py lo pone)
_WORKER = Path(__file__).resolve().parent / "headless_worker.py"
_LAUNCHERS = ("python-qgis.bat", "python-qgis-ltr.bat")
_TRACEBACK_CHARS = 1500


class HeadlessUnavailable(RuntimeError):
    """No hay un Python de QGIS para procesar sin la ventana."""


def mode() -> str:
    value = os.getenv("QGIS_MCP_MODE", "auto").strip().lower()
    return value if value in MODES else "auto"


def handles(command: str) -> bool:
    return command in COMMANDS and mode() != "live"


def python_qgis() -> str | None:
    """`python-qgis.bat`: el de QGIS_PYTHON o el de la instalacion de QGIS/OSGeo4W."""
    configured = os.getenv("QGIS_PYTHON", "").strip().strip('"')
    if configured:
        return configured if Path(configured).is_file() else None
    for folder in osgeo_install.bin_dirs():
        for name in _LAUNCHERS:
            if (Path(folder) / name).is_file():
                return str(Path(folder) / name)
    return None


KILL_TIMEOUT_S = 10
WAIT_AFTER_KILL_S = 5


async def _kill(proc: asyncio.subprocess.Process) -> None:
    """Corta el proceso y sus hijos (el .bat lanza python, que a su vez puede lanzar GDAL/GRASS) y espera su fin.
    Segura durante una cancelacion: nunca tapa la excepcion original."""
    if proc.returncode is None and os.name == "nt" and proc.pid:
        try:
            await asyncio.to_thread(subprocess.run, ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                                    capture_output=True, check=False, timeout=KILL_TIMEOUT_S)
        except Exception:  # noqa: BLE001 - se intenta proc.kill() despues
            pass
    with contextlib.suppress(ProcessLookupError, OSError):
        proc.kill()
    with contextlib.suppress(BaseException):
        await asyncio.wait_for(proc.wait(), timeout=WAIT_AFTER_KILL_S)


def _parse(stdout: str) -> dict[str, Any]:
    line = next((ln for ln in reversed(stdout.splitlines()) if ln.startswith(MARKER)), None)
    if line is None:
        raise RuntimeError("QGIS sin ventana no devolvio respuesta. Salida: " + stdout.strip()[-_TRACEBACK_CHARS:])
    return json.loads(line[len(MARKER):])


async def run(command: str, params: dict | None, timeout: float) -> Any:
    """Ejecuta `command` en QGIS sin ventana y devuelve el resultado como `connection.send` (o lanza RuntimeError)."""
    launcher = python_qgis()
    if launcher is None:
        raise HeadlessUnavailable("QGIS no esta abierto y no se encontro su Python para procesar sin la ventana "
                                  "(python-qgis.bat). Abre QGIS o indica la ruta en QGIS_PYTHON.")
    job = json.dumps({"command": command, "params": params or {}}, ensure_ascii=False).encode("utf-8")
    argv = ["cmd", "/c", launcher, str(_WORKER)] if launcher.lower().endswith(".bat") else [launcher, str(_WORKER)]
    proc = await asyncio.create_subprocess_exec(
        *argv, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        env={**os.environ, TOOLS_ENV: str(QGIS_TOOLS_PATH)}, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    try:
        stdout, _ = await asyncio.wait_for(proc.communicate(job), timeout=timeout)
    except asyncio.TimeoutError:
        await _kill(proc)
        raise TimeoutError(f"{command}: QGIS sin ventana no termino en {timeout:.0f}s.") from None
    except BaseException:      # llamada cancelada: python-qgis y sus hijos GDAL/GRASS no quedan vivos
        await _kill(proc)
        raise
    logger.info("%s: ejecutado en QGIS sin ventana", command)
    response = _parse(stdout.decode("utf-8", "replace"))
    if response.get("status") == "error":
        raise RuntimeError(response.get("message", "Command failed"))
    inner = response.get("result", {})
    if isinstance(inner, dict) and inner.get("error"):
        msg = str(inner["error"])
        if inner.get("traceback"):
            msg += "\n" + str(inner["traceback"])[-_TRACEBACK_CHARS:]
        raise RuntimeError(msg)
    return inner
