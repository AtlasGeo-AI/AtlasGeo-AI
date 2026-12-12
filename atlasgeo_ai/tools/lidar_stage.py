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

from atlasgeo_ai.paths import free_path, lidar_staging_dir

STALE_WHILE_OPEN_S = 24 * 3600.0   # barrido de la vista previa con la WebUI abierta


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
    # Con la WebUI abierta dias seguidos, las vistas previas no guardadas (GB) se acumulaban: cada staging nuevo barre
    # lo que lleva mas de un dia sin tocarse (al arrancar la WebUI el barrido es de una hora).
    purge_stale(STALE_WHILE_OPEN_S)
    out = staging_dir() / f"{src.stem}{suffix}{ext or src.suffix or '.las'}"
    _meta(out).write_text(json.dumps({"source": origin}), encoding="utf-8")
    return str(out)


def workspace_path(input_path: str, suffix: str, ext: str | None = None) -> str:
    """Ruta para guardar un producto DIRECTAMENTE en el workspace (sin pasar por la vista previa): junto a la nube
    de entrada o, si esta está en la vista previa, junto a su original. Nombre único: nunca sobrescribe."""
    src = Path(input_path)
    origin = source_of(src) if is_staged(src) else str(src)
    if not origin or not Path(origin).parent.is_dir():
        raise FileNotFoundError("No se conoce la carpeta del original; usa Descargar.")
    return str(free_path(Path(origin).parent / f"{src.stem}{suffix}{ext or src.suffix or '.las'}"))


def commit(path: str, name: str = "") -> str:
    """Copia un resultado en staging a la carpeta del original (nombre único; nunca sobrescribe)."""
    p = Path(path)
    if not is_staged(p) or not p.is_file():
        raise FileNotFoundError("No es un resultado en vista previa.")
    origin = source_of(p)
    dest_dir = Path(origin).parent if origin and Path(origin).parent.is_dir() else None
    if dest_dir is None:
        raise FileNotFoundError("No se conoce la carpeta del original; usa Descargar.")
    dest = free_path(dest_dir / f"{Path(name).stem if name else p.stem}{p.suffix}")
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


# ------------------------------------------------------------------------------
# Espacio en disco: se comprueba ANTES de procesar (una nube clasificada puede ocupar tanto como la original)
# ------------------------------------------------------------------------------

SPACE_MARGIN = 1.15                     # margen sobre lo estimado (cabeceras, archivo .tmp mientras se escribe)


def _gb(n: float) -> str:
    return f"{n / 2**30:.1f} GB"


def ensure_space(folder: str | Path, need_bytes: float, what: str = "el resultado") -> None:
    """OSError si en la unidad de `folder` no caben `need_bytes` (con margen). La carpeta debe existir."""
    need = need_bytes * SPACE_MARGIN
    free = shutil.disk_usage(str(folder)).free
    if free < need:
        raise OSError(f"Sin espacio en disco para {what}: hacen falta ~{_gb(need)} en {Path(folder).anchor or folder} "
                      f"y quedan {_gb(free)}. Libera espacio o procesa menos zonas.")


def zone_bytes_estimate(input_path: str, zones: list[dict], thin_cell: float | None = None, keep_top: bool = False,
                        buffer_m: float = 0.0) -> int:
    """Bytes aproximados de los puntos de las zonas (densidad media de la nube x área de las zonas; si se adelgaza,
    como mucho 1 punto por celda, 2 con `keep_top`). Con `buffer_m` incluye el margen de cada zona."""
    try:
        import laspy
    except ImportError:                 # extra `lidar` no instalado: la propia tool devuelve el error accionable
        return 0

    with laspy.open(input_path) as f:
        h = f.header
        n, rec = int(h.point_count), int(h.point_format.size)
        x0, y0, x1, y1 = float(h.mins[0]), float(h.mins[1]), float(h.maxs[0]), float(h.maxs[1])
    area = max((x1 - x0) * (y1 - y0), 1.0)
    pts = 0.0
    for z in zones:
        try:
            a, b, c, d = (float(v) for v in z["bbox"])
        except (KeyError, TypeError, ValueError):
            continue
        w = min(c + buffer_m, x1) - max(a - buffer_m, x0)
        hgt = min(d + buffer_m, y1) - max(b - buffer_m, y0)
        if w <= 0 or hgt <= 0:
            continue
        full = n * (w * hgt) / area
        pts += min(full, (w * hgt) / thin_cell ** 2 * (2 if keep_top else 1)) if thin_cell else full
    return int(min(pts, n) * rec)
