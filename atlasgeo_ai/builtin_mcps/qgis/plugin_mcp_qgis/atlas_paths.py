"""Rutas compartidas con AtlasGeo AI: token de autenticacion, archivo del puerto y carpeta de tools de QGIS.

El plugin se instala desde el repositorio de QGIS (sin AtlasGeo en su Python): lee las rutas ya resueltas del
manifiesto que publica atlasgeo_ai.paths.publish_layout() en el perfil de AtlasGeo (ATLASGEO_HOME o ~/.atlasgeo).
"""

import contextlib
import json
import os
import secrets
from pathlib import Path

PATHS_MANIFEST = ("gateway", "paths.json")
_AUTH_OFF = ("0", "false", "no", "off")


def profile_paths() -> dict:
    try:
        from atlasgeo_ai.paths import layout

        return layout()
    except ImportError:
        pass
    home = os.environ.get("ATLASGEO_HOME", "").strip()
    manifest = (Path(home).expanduser() if home else Path.home() / ".atlasgeo").joinpath(*PATHS_MANIFEST)
    try:
        return json.loads(manifest.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise RuntimeError(f"No se encontro AtlasGeo AI ({manifest}): instalalo y ejecuta `atlasgeo init`.") from exc


def token_path() -> Path:
    return Path(profile_paths()["qgis"]["token"])


def port_path() -> Path:
    return Path(profile_paths()["qgis"]["port_file"])


def tools_path() -> Path:
    return Path(profile_paths()["tools"]["qgis"])


def auth_enabled() -> bool:
    """QGIS_MCP_AUTH=0 desactiva el handshake (solo depuracion)."""
    return os.environ.get("QGIS_MCP_AUTH", "1").strip().lower() not in _AUTH_OFF


def load_or_create_token() -> str:
    """Token compartido: QGIS_MCP_TOKEN, o el archivo de token del manifiesto (se crea la primera vez, solo-usuario)."""
    env = os.environ.get("QGIS_MCP_TOKEN", "").strip()
    if env:
        return env
    path = token_path()
    try:
        token = path.read_text(encoding="utf-8").strip()
        if token:
            return token
    except OSError:
        pass
    token = secrets.token_urlsafe(32)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(token)
    with contextlib.suppress(OSError):
        os.chmod(path, 0o600)
    return token


def write_port_file(port: int) -> None:
    """Deja el puerto real donde el cliente MCP lo lee (si no hay QGIS_MCP_PORT)."""
    try:
        path = port_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"port": int(port), "pid": os.getpid()}), encoding="utf-8")
    except OSError:
        pass


def remove_port_file() -> None:
    """Borra el archivo de puerto solo si lo escribio ESTA QGIS: con dos QGIS abiertas, cerrar una no debe dejar a la
    otra sin descubrir."""
    path = port_path()
    try:
        owner = json.loads(path.read_text(encoding="utf-8")).get("pid")
    except (OSError, ValueError, AttributeError):
        return
    if owner == os.getpid():
        with contextlib.suppress(OSError):
            path.unlink()
