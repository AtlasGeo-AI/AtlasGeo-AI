"""Cliente del daemon compartido del gateway: puerto, token del lock y comandos de control (status, reload, tools...).

Lo usan la CLI, la WebUI y las tools que piden algo al daemon desde otro proceso. Separado de `daemon` (que contiene
el servidor) para que quien solo habla con el daemon no lo importe entero ni forme ciclos de import.
"""

from __future__ import annotations

import asyncio
import json
import os
from typing import Any

from atlasgeo_ai.gateway import transport as _transport
from atlasgeo_ai.paths import gateway_lock_path

DEFAULT_PORT = 8791
ENV_PORT = "ATLASGEO_GATEWAY_DAEMON_PORT"
RELOAD_TIMEOUT_S = 180.0      # arrancar o reiniciar backends puede tardar (ArcGIS Pro, QGIS sin ventana...)


def daemon_port() -> int:
    """Puerto del daemon; un valor mal escrito en el env cae al default."""
    raw = os.getenv(ENV_PORT, "").strip()
    try:
        port = int(raw) if raw else DEFAULT_PORT
    except ValueError:
        return DEFAULT_PORT
    return port if 0 < port < 65536 else DEFAULT_PORT


def _pid_alive(pid: Any) -> bool:
    """True si el proceso `pid` existe. En Windows NO usa os.kill(pid, 0)
    (allí termina el proceso): consulta el handle con ctypes."""
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return False
    if os.name == "nt":
        import ctypes

        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return ctypes.GetLastError() == 5  # acceso denegado => existe
        try:
            code = ctypes.c_ulong()
            if kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return code.value == 259  # STILL_ACTIVE
            return True
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def read_lock_file(*, validate_pid: bool = True) -> dict[str, Any] | None:
    """Contenido de daemon.json, o None si no existe, está corrupto o su pid ya
    no está vivo (lock obsoleto de un daemon que murió sin limpiar)."""
    try:
        data = json.loads(gateway_lock_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    if validate_pid and not _pid_alive(data.get("pid")):
        return None
    return data


def daemon_token() -> str:
    """Token de la instalación según daemon.json ('' si no hay daemon vivo)."""
    lock = read_lock_file()
    token = lock.get("token") if lock else ""
    return token if isinstance(token, str) else ""


async def probe_daemon(port: int, token: str | None = None) -> bool:
    """Handshake real contra el daemon (lee el token del lock si no se da)."""
    return await _transport.probe_daemon(port, daemon_token() if token is None else token)


async def send_control_command(
    port: int, command: dict[str, Any], token: str | None = None, timeout: float = 5.0
) -> dict[str, Any] | None:
    """Comando de control autenticado (status/stop); None si no hay daemon."""
    return await _transport.send_control_command(
        port, command, timeout=timeout, token=daemon_token() if token is None else token
    )


def request(command: dict[str, Any], timeout: float = 5.0) -> dict[str, Any] | None:
    """`send_control_command` sincronico (CLI y codigo sin event loop). None si no hay daemon o no responde."""
    try:
        return asyncio.run(send_control_command(daemon_port(), command, timeout=timeout))
    except Exception:  # noqa: BLE001 - sin daemon, puerto cerrado o respuesta ilegible
        return None


def request_reload(timeout: float = RELOAD_TIMEOUT_S) -> dict[str, Any] | None:
    """Recarga en caliente del daemon (MCPs nuevos, quitados o cambiados y el .env) sin cortar las ventanas."""
    return request({"cmd": "reload"}, timeout=timeout)
