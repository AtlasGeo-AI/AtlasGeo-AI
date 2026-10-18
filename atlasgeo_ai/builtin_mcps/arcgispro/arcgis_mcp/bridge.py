"""Puente asincrono entre Layer A (``server.py``, sin arcpy) y Layer B
(``worker.py``, con arcpy).

Lanza un subprocess NUEVO por cada job con ``asyncio.create_subprocess_exec``
usando el interprete declarado en ``ARCPY_PYTHON_PATH``, le escribe un unico
job JSON por stdin, cierra stdin y espera un unico resultado JSON por stdout
(con timeout). Un worker por job: mas simple que mantener un proceso arcpy
persistente y sin fugas de estado entre llamadas (ver worker.py para el
razonamiento completo del diseno).
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

DEFAULT_TIMEOUT_SECONDS = 300.0
_ARCGISPRO_DIR = Path(__file__).resolve().parent.parent  # .../arcgispro (padre de arcgis_mcp/)


class BridgeConfigError(RuntimeError):
    """ARCPY_PYTHON_PATH no esta definido o no apunta a un interprete real."""


class WorkerTimeoutError(RuntimeError):
    """El worker de arcpy no respondio dentro del tiempo limite."""


class WorkerProtocolError(RuntimeError):
    """El worker termino sin producir un frame JSON valido por stdout."""


class WorkerFailure(RuntimeError):
    """El worker respondio con un envelope ``{"ok": false, ...}`` controlado."""

    def __init__(self, error: dict[str, Any]) -> None:
        self.error = error
        super().__init__(error.get("message", "Fallo desconocido en el worker de arcpy."))


def arcpy_python_path(env_var: str = "ARCPY_PYTHON_PATH") -> str:
    """Resuelve y valida el interprete de ArcGIS Pro. Falla rapido y con un
    mensaje claro (no un traceback critico) si la variable no esta definida
    o no apunta a un archivo existente."""
    raw = os.getenv(env_var, "").strip()
    if not raw:
        raise BridgeConfigError(
            f"{env_var} no esta definido. Debe apuntar al python.exe de la "
            "instalacion de ArcGIS Pro, por ejemplo: "
            r"C:\Program Files\ArcGIS\Pro\bin\Python\envs\arcgispro-py3\python.exe"
        )
    if not os.path.isfile(raw):
        raise BridgeConfigError(f"{env_var} no apunta a un archivo existente: {raw!r}")
    return raw


def _worker_env() -> dict[str, str]:
    env = dict(os.environ)
    existing = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = str(_ARCGISPRO_DIR) + (os.pathsep + existing if existing else "")
    # El protocolo es JSON UTF-8: sin esto Python usa la codificacion ANSI de la consola de Windows.
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    return env


async def _terminate(proc: "asyncio.subprocess.Process") -> None:
    """Mata el worker y su arbol (arcpy lanza hijos). Seguro de llamar durante una cancelacion."""
    if proc.returncode is None and sys.platform.startswith("win") and proc.pid:
        try:
            subprocess.run(
                ["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                capture_output=True, timeout=10, check=False,
            )
        except Exception:  # noqa: BLE001 - se intenta proc.kill() despues
            pass
    try:
        proc.kill()
    except (ProcessLookupError, OSError):
        pass
    try:
        await asyncio.wait_for(proc.wait(), timeout=5)
    except BaseException:  # noqa: BLE001 - best-effort: nunca debe tapar la excepcion original
        pass


def _last_json_line(text: str) -> str | None:
    for line in reversed(text.strip().splitlines()):
        line = line.strip()
        if line:
            return line
    return None


async def run_job(
    action: str,
    params: dict[str, Any] | None = None,
    *,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    interpreter: str | None = None,
    worker_module: str = "arcgis_mcp.worker",
) -> Any:
    """Ejecuta una accion en el worker de arcpy y devuelve ``result``.

    Lanza :class:`BridgeConfigError`, :class:`WorkerTimeoutError`,
    :class:`WorkerProtocolError` o :class:`WorkerFailure` segun el tipo de
    fallo; ``server.py`` las traduce a un envelope de error para el LLM.
    """
    python_exe = interpreter or arcpy_python_path()
    job = {"action": action, "params": params or {}}
    payload = json.dumps(job, ensure_ascii=False).encode("utf-8")

    proc = await asyncio.create_subprocess_exec(
        python_exe,
        "-m",
        worker_module,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        cwd=str(_ARCGISPRO_DIR),
        env=_worker_env(),
    )

    try:
        stdout_data, stderr_data = await asyncio.wait_for(
            proc.communicate(payload), timeout=timeout
        )
    except asyncio.TimeoutError as exc:
        await _terminate(proc)
        raise WorkerTimeoutError(
            f"El worker de arcpy no respondio en {timeout}s (accion={action!r})."
        ) from exc
    except BaseException:
        # CancelledError (el cliente MCP cancelo la llamada), KeyboardInterrupt...: no dejar arcpy huerfano.
        await _terminate(proc)
        raise

    stdout_text = stdout_data.decode("utf-8", "replace")
    stderr_text = stderr_data.decode("utf-8", "replace")

    last_line = _last_json_line(stdout_text)
    if last_line is None:
        raise WorkerProtocolError(
            "El worker de arcpy no devolvio un frame JSON por stdout "
            f"(exit={proc.returncode}). stdout={stdout_text[:2000]!r} stderr={stderr_text[:2000]!r}"
        )

    try:
        envelope = json.loads(last_line)
    except json.JSONDecodeError as exc:
        raise WorkerProtocolError(
            f"La ultima linea de stdout del worker no es JSON valido: {last_line[:500]!r}"
        ) from exc

    if not isinstance(envelope, dict):
        raise WorkerProtocolError(
            f"El worker devolvio JSON que no es un objeto: {last_line[:500]!r}"
        )

    if not envelope.get("ok"):
        raise WorkerFailure(envelope.get("error") or {"message": "Fallo desconocido."})

    return envelope.get("result")
