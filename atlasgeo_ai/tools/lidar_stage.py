# ==============================================================================
# SCRIPT_ID: tools_lidar_stage
# DESCRIPTION: Área de vista previa (staging) de LiDAR. Los resultados de clasificar
#   se escriben primero en una carpeta TEMPORAL del sistema (no en el perfil) para verlos en el visor de la
#   WebUI SIN tocar el workspace; el usuario decide después: guardarlos en el
#   workspace del original (nunca sobrescribe), descargarlos o descartarlos. Los productos (MDT, DSM...)
#   no pasan por aquí: `workspace_path` da su ruta directa en el workspace, con nombre único.
# INPUTS: {"path": "str ruta de una nube (original o en staging)"}
# OUTPUTS: {"str": "ruta de salida/destino"}
# DEPENDENCIES: [atlasgeo_ai.paths]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import json
import shutil
import time
from pathlib import Path

from atlasgeo_ai.paths import lidar_staging_dir


def staging_dir() -> Path:
    d = lidar_staging_dir()
    d.mkdir(parents=True, exist_ok=True)
    return d


def is_staged(path: str | Path) -> bool:
    try:
        Path(path).resolve().relative_to(lidar_staging_dir().resolve())
        return True
    except (ValueError, OSError):
        return False


def _meta(path: Path) -> Path:
    return path.with_name(path.name + ".json")


def source_of(path: str | Path) -> str | None:
    """Nube original de la que proviene un resultado en staging (None si no es staging / sin metadatos)."""
    p = Path(path)
    if not is_staged(p):
        return None
    try:
        return json.loads(_meta(p).read_text(encoding="utf-8")).get("source")
    except (OSError, ValueError):
        return None


def stage_path(input_path: str, suffix: str, ext: str | None = None) -> str:
    """Ruta en staging para el resultado de aplicar `suffix` a `input_path` (registra el origen).
    `ext` fuerza otra extensión (p. ej. '.tif' para un DTM/CHM generado desde una nube)."""
    src = Path(input_path)
    origin = source_of(src) or str(src)
    out = staging_dir() / f"{src.stem}{suffix}{ext or src.suffix or '.las'}"
    _meta(out).write_text(json.dumps({"source": origin}), encoding="utf-8")
    return str(out)


def _unique(dest_dir: Path, stem: str, ext: str) -> Path:
    dest = dest_dir / f"{stem}{ext}"
    n = 2
    while dest.exists():
        dest = dest_dir / f"{stem}_{n}{ext}"
        n += 1
    return dest


def workspace_path(input_path: str, suffix: str, ext: str | None = None) -> str:
    """Ruta para guardar un producto DIRECTAMENTE en el workspace (sin pasar por la vista previa): junto a la nube
    de entrada o, si esta está en la vista previa, junto a su original. Nombre único: nunca sobrescribe."""
    src = Path(input_path)
    origin = source_of(src) if is_staged(src) else str(src)
    if not origin or not Path(origin).parent.is_dir():
        raise FileNotFoundError("No se conoce la carpeta del original; usa Descargar.")
    return str(_unique(Path(origin).parent, f"{src.stem}{suffix}", ext or src.suffix or ".las"))


def commit(path: str, name: str = "") -> str:
    """Copia un resultado en staging a la carpeta del original (nombre único; nunca sobrescribe)."""
    p = Path(path)
    if not is_staged(p) or not p.is_file():
        raise FileNotFoundError("No es un resultado en vista previa.")
    origin = source_of(p)
    dest_dir = Path(origin).parent if origin and Path(origin).parent.is_dir() else None
    if dest_dir is None:
        raise FileNotFoundError("No se conoce la carpeta del original; usa Descargar.")
    dest = _unique(dest_dir, Path(name).stem if name else p.stem, p.suffix)
    shutil.copy2(p, dest)
    return str(dest)


def discard(path: str) -> str | None:
    """Borra un resultado de staging y devuelve la nube original (para volver a verla)."""
    p = Path(path)
    if not is_staged(p):
        raise ValueError("Solo se descartan resultados en vista previa.")
    origin = source_of(p)
    p.unlink(missing_ok=True)
    _meta(p).unlink(missing_ok=True)
    shutil.rmtree(p.with_name(p.stem + "_zonas"), ignore_errors=True)        # recortes de MDT/DSM por zona, si los hubo
    purge_orphans()
    return origin


def live_path(out: str | Path) -> Path:
    """Instantánea ligera del resultado parcial de un Job de zonas (mismo directorio, se borra al terminar)."""
    p = Path(out)
    return p.with_name(p.stem + ".live.las")


def purge_orphans(max_age_s: float = 3600.0) -> int:
    """Borra metadatos `.json` sin nube (Jobs cancelados o fallidos). Respeta los recientes: pueden ser de un Job en curso."""
    now = time.time()
    n = 0
    for meta in staging_dir().glob("*.json"):
        if meta.with_name(meta.name[:-5]).exists():
            continue
        try:
            if now - meta.stat().st_mtime > max_age_s:
                meta.unlink()
                n += 1
        except OSError:
            pass
    return n


def purge_stale(max_age_s: float = 3600.0) -> int:
    """Borra de la vista previa todo lo que lleva más de `max_age_s` sin tocarse (nubes, MDT, .tmp, carpetas de zonas).
    Se llama al arrancar la WebUI: lo no guardado por el usuario no debe acumularse. Respeta lo reciente (Jobs en curso)."""
    now = time.time()
    n = 0
    for item in staging_dir().iterdir():
        try:
            if now - item.stat().st_mtime <= max_age_s:
                continue
            if item.is_dir():
                shutil.rmtree(item, ignore_errors=True)
            else:
                item.unlink()
            n += 1
        except OSError:
            pass
    return n
