# ==============================================================================
# SCRIPT_ID: views_webui_routes_common
# DESCRIPTION: Helpers compartidos por los routers de la WebUI: el JobRunner unico,
#   resolucion de rutas y comprobacion de que una ruta vive en un workspace.
# INPUTS: {"path": "str"}
# OUTPUTS: {"Path|bool": "ruta absoluta / permitido"}
# DEPENDENCIES: [atlasgeo_ai.tools.console]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import asyncio
import secrets
import time
from pathlib import Path
from typing import Any

from atlasgeo_ai.gateway.pathguard import _abs, within_workspace  # noqa: F401  (criterio unico, reexportado)
from atlasgeo_ai.tools import console

runner = console.JobRunner()


_within = within_workspace   # alias historico (server.py, routes/lidar.py)


VECTOR_EXTS = (".shp", ".geojson", ".json", ".gpkg", ".kml", ".kmz", ".zip")
DAEMON_TIMEOUT_S = 8.0
DAEMON_GRACE_S = 4.0


async def daemon_command(command: dict[str, Any], timeout: float = DAEMON_TIMEOUT_S) -> dict[str, Any] | None:
    """Respuesta del daemon del gateway (None si no esta en ejecucion o no respondio)."""
    from atlasgeo_ai.gateway import daemon

    try:
        resp = await asyncio.wait_for(daemon.send_control_command(daemon.daemon_port(), command, timeout=timeout),
                                      timeout + DAEMON_GRACE_S)
    except Exception:  # noqa: BLE001 - sin daemon (nadie abrio un cliente LLM) o sin permiso
        return None
    if isinstance(resp, dict):
        resp.pop("auth", None)
    return resp


def workspace_roots(*, only_active: bool = True) -> dict[str, Path]:
    """Workspaces con los que se puede trabajar desde la WebUI: por defecto SOLO los activos."""
    from atlasgeo_ai.tools.config_store import AtlasConfig

    cfg = AtlasConfig()
    active = set(cfg.get_active_workspaces())
    out: dict[str, Path] = {}
    for name, w in cfg.list_workspaces().items():
        if only_active and name not in active:
            continue
        try:
            out[name] = Path(w["path"]).resolve()
        except (OSError, KeyError):
            continue
    return out


def clean_path(value: object) -> str:
    """Ruta recibida en un JSON: siempre str (un numero/lista/dict no debe provocar un 500), sin espacios ni comillas."""
    if value is None or isinstance(value, bool) or not isinstance(value, (str, int, float)):
        return ""
    out = str(value).strip().strip('"')
    return "" if "\x00" in out else out   # un NUL en la ruta rompe resolve()/stat() con ValueError


def clamp_int(value: object, default: int, lo: int, hi: int) -> int:
    """Entero acotado a [lo, hi]; `default` si no es convertible (un tope numerico recibido por la API)."""
    try:
        n = int(value)  # type: ignore[call-overload]
    except (TypeError, ValueError, OverflowError):
        return default
    return max(lo, min(hi, n))


# ---------------------------------------------------------------------------
# Rutas elegidas en los selectores nativos y secretos de un solo uso (parse-conn).
# ---------------------------------------------------------------------------
_TTL = 600.0
_PICKED: dict[str, float] = {}
_SECRETS: dict[str, tuple[float, str]] = {}


def _pick_key(path: str | Path) -> str:
    try:
        return str(Path(str(path)).resolve()).lower()
    except (OSError, RuntimeError):
        return str(path).lower()


def _prune(now: float) -> None:
    for k in [k for k, t in _PICKED.items() if now - t > _TTL]:
        _PICKED.pop(k, None)
    for k in [k for k, (t, _) in _SECRETS.items() if now - t > _TTL]:
        _SECRETS.pop(k, None)


def remember_picked(paths: list[str]) -> None:
    """Los selectores nativos (/api/pick-files) registran lo que el usuario eligio: es la unica
    forma (ademas de un workspace) de que /api/parse-conn lea un archivo."""
    now = time.monotonic()
    _prune(now)
    for p in paths:
        _PICKED[_pick_key(p)] = now


def consume_picked(path: str | Path) -> bool:
    """True una sola vez por seleccion nativa (un solo uso)."""
    _prune(time.monotonic())
    return _PICKED.pop(_pick_key(path), None) is not None


def stash_secret(value: str) -> str:
    """Guarda un secreto del lado servidor y devuelve una referencia opaca de un solo uso."""
    now = time.monotonic()
    _prune(now)
    ref = secrets.token_urlsafe(16)
    _SECRETS[ref] = (now, value)
    return ref


def take_secret(ref: str) -> str | None:
    _prune(time.monotonic())
    item = _SECRETS.pop(str(ref), None)
    return item[1] if item else None
