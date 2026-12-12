"""Barrido de los archivos temporales que AtlasGeo deja en la maquina.

Cada modulo crea sus temporales con un prefijo ``atlasgeo`` en la carpeta temporal del sistema y los borra al
terminar; lo que queda cuando un proceso se mata o algo falla a medias, y la papelera de la WebUI, se barre aqui por
antiguedad (``MAX_AGE_S``). Se llama al arrancar el daemon del gateway y la WebUI, y con ``atlasgeo limpiar``.
"""

from __future__ import annotations

import logging
import os
import shutil
import tempfile
import time
from pathlib import Path

from atlasgeo_ai.paths import trash_dir

MAX_AGE_S = 24 * 3600
TEMP_PREFIX = "atlasgeo"
# Carpetas fijas que agrupan muchos temporales: se barren por dentro (la carpeta en si se conserva).
# `atlasgeo_lidar_staging` y `atlasgeo_envi` ya no se usan (la vista previa de LiDAR y los productos de ENVI van al
# workspace): se siguen barriendo para limpiar lo que dejaron las versiones anteriores.
CONTAINERS = ("atlasgeo_sandbox", "atlasgeo_qgis_sin_ventana", "atlasgeo_lidar_staging", "atlasgeo_envi")
ENV_SANDBOX_PATH = "SANDBOX_PATH"

_log = logging.getLogger(__name__)


def temp_root() -> Path:
    """Carpeta temporal del sistema, donde viven los temporales de AtlasGeo."""
    return Path(tempfile.gettempdir())


def touch(path: Path) -> None:
    """Marca `path` como recien usado (p. ej. al moverlo a la papelera: `move` conserva la fecha original)."""
    try:
        os.utime(path)
    except OSError:
        pass


def _stamp(item: Path) -> float:
    """Ultima vez que se creo o toco: `copytree`/`copy2` copian la fecha de modificacion del ORIGEN, asi que una
    carpeta recien copiada parecia vieja. La fecha de creacion (Windows) o de cambio de metadatos (POSIX) es la real."""
    st = item.stat()
    return max(st.st_mtime, st.st_ctime)


def _newest_mtime(item: Path) -> float:
    """Fecha mas reciente del elemento y de su contenido inmediato: una carpeta con archivos recien escritos sigue
    en uso aunque la carpeta sea vieja."""
    newest = _stamp(item)
    if item.is_dir():
        for child in item.iterdir():
            try:
                newest = max(newest, _stamp(child))
            except OSError:
                continue
    return newest


def _remove(item: Path) -> bool:
    try:
        if item.is_dir() and not item.is_symlink():
            shutil.rmtree(item)
        else:
            item.unlink()
        return True
    except OSError:
        return False     # en uso (Windows) o sin permiso: se reintenta en el siguiente barrido


def _sweep_entries(entries: list[Path], cutoff: float, *, deep: bool) -> tuple[int, int]:
    removed = freed = 0
    for item in entries:
        try:
            stamp = _newest_mtime(item) if deep else _stamp(item)
        except OSError:
            continue
        if stamp > cutoff:
            continue
        size = _size(item)
        if _remove(item):
            removed += 1
            freed += size
    return removed, freed


def _size(item: Path) -> int:
    try:
        if item.is_file():
            return item.stat().st_size
        return sum(p.stat().st_size for p in item.rglob("*") if p.is_file())
    except OSError:
        return 0


def _children(folder: Path) -> list[Path]:
    try:
        return list(folder.iterdir()) if folder.is_dir() else []
    except OSError:
        return []


def sweep(max_age_s: float = MAX_AGE_S) -> dict[str, int]:
    """Borra los temporales de AtlasGeo y lo que hay en la papelera con mas de `max_age_s` sin tocarse.

    Nunca lanza: lo que esta en uso se deja para el siguiente barrido. Devuelve cuantos elementos se borraron y
    cuantos bytes se liberaron."""
    cutoff = time.time() - max_age_s
    root = temp_root()
    containers = [root / name for name in CONTAINERS]
    sandbox = os.getenv(ENV_SANDBOX_PATH, "").strip()
    if sandbox:
        containers.append(Path(sandbox))
    loose = [p for p in _children(root)
             if p.name.lower().startswith(TEMP_PREFIX) and p not in containers]
    inside = [child for folder in containers for child in _children(folder)]
    temp_removed, temp_freed = _sweep_entries(loose + inside, cutoff, deep=True)
    trash_removed, trash_freed = _sweep_entries(_children(trash_dir()), cutoff, deep=False)
    report = {"temporales": temp_removed, "papelera": trash_removed, "bytes": temp_freed + trash_freed}
    if temp_removed or trash_removed:
        _log.info("Limpieza: %s temporales y %s elementos de la papelera (%.1f MB)",
                  temp_removed, trash_removed, report["bytes"] / 1e6)
    return report


def sweep_quietly(max_age_s: float = MAX_AGE_S) -> None:
    """`sweep` para el arranque: un fallo inesperado solo se registra."""
    try:
        sweep(max_age_s)
    except Exception:  # noqa: BLE001 - la limpieza nunca debe impedir que arranque AtlasGeo
        _log.warning("No se pudo barrer los temporales", exc_info=True)
