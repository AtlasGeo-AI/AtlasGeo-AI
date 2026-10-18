# ==============================================================================
# SCRIPT_ID: cli_mcp_manager
# DESCRIPTION: Helpers de clonado y reemplazo atomico de carpetas, compartidos
#   con tools.resources (instalacion de skills): git_clone, swap_dir, is_http_url.
# INPUTS: {"url": "str http(s)", "dest": "Path"}
# OUTPUTS: {"dict": "reporte de cada operacion"}
# DEPENDENCIES: [subprocess, shutil, cli.config_store]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

import contextlib
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

GIT_TIMEOUT = 120
_HTTP_URL_RE = re.compile(r"^https?://[^\s\x00-\x1f]+$", re.IGNORECASE)


def is_http_url(url: str) -> bool:
    """True solo para URLs http(s) sin espacios ni caracteres de control."""
    return bool(_HTTP_URL_RE.match(url or ""))


def git_clone(url: str, dest: Path) -> tuple[int, str]:
    """``git clone --depth 1`` no interactivo y con timeout (fuente única de clonado).

    Valida el esquema http(s) (rechaza ``file://``, ``ext::``, rutas y opciones),
    usa ``--`` para que la URL nunca se interprete como opción y
    ``GIT_TERMINAL_PROMPT=0`` para que no se cuelgue pidiendo credenciales.
    """
    if not is_http_url(url):
        return 2, f"URL no permitida (solo http/https): {url[:80]}"
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    try:
        proc = subprocess.run(
            ["git", "clone", "--depth", "1", "--", url, str(dest)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=GIT_TIMEOUT,
            env=env,
        )
    except subprocess.TimeoutExpired:
        return 124, f"git clone excedió {GIT_TIMEOUT}s"
    except OSError as exc:
        return 127, f"no se pudo ejecutar git: {exc}"
    return proc.returncode, (proc.stdout + proc.stderr).strip()


def swap_dir(new: Path, dest: Path) -> None:
    """Reemplaza ``dest`` por ``new`` de forma (casi) atómica.

    ``new`` debe estar en el mismo volumen (carpeta hermana). Renombra ``dest`` a
    ``<dest>.atlasgeo_bak``, mueve ``new`` a ``dest`` y solo entonces borra el backup;
    si algo falla restaura el original, así nunca queda la skill/MCP sin instalar.
    Lanza OSError si no pudo reemplazar (p. ej. carpeta en uso en Windows).
    """
    bak = dest.with_name(dest.name + ".atlasgeo_bak")
    if bak.exists():
        _rmtree_robust(bak, attempts=3)
    had_old = dest.exists()
    if had_old:
        os.replace(dest, bak)
    try:
        os.replace(new, dest)
    except OSError:
        if had_old and not dest.exists():
            with contextlib.suppress(OSError):
                os.replace(bak, dest)
        raise
    if had_old:
        _rmtree_robust(bak, attempts=3)


def _rmtree_robust(path: Path, attempts: int = 3) -> bool:
    """Borra la carpeta reintentando y forzando read-only; True si ya no existe.

    NO usa ignore_errors (que traga en silencio los archivos bloqueados): con
    onerror se limpia el atributo read-only y se reintenta cada archivo, para
    que remanentes como .git/objects/pack no queden huérfanos.
    """
    import os
    import stat

    def _onerror(func, p, exc_info):
        try:
            os.chmod(p, stat.S_IWRITE)
            func(p)
        except OSError:
            pass

    for _ in range(attempts):
        if not path.exists():
            return True
        shutil.rmtree(path, onerror=_onerror)
        if not path.exists():
            return True
        time.sleep(0.3)
    return not path.exists()
