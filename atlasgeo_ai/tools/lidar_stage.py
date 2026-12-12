# ==============================================================================
# SCRIPT_ID: tools_lidar_stage
# DESCRIPTION: Vista previa de LiDAR. Los resultados de clasificar se escriben DENTRO del workspace, en la carpeta
#   `vista_previa_lidar/` junto a la nube original, con nombre unico (dos nubes con el mismo nombre o dos corridas a la
#   vez nunca se pisan). El usuario decide despues: guardarlo (se mueve junto al original, sin copiar), descargarlo o
#   descartarlo (se borra). Los productos (MDT, DSM...) que se guardan directo no pasan por aqui: `workspace_path`.
# INPUTS: {"path": "str ruta de una nube (original o en vista previa)"}
# OUTPUTS: {"str": "ruta de salida/destino"}
# DEPENDENCIES: [atlasgeo_ai.paths, atlasgeo_ai.gateway.pathguard, tools.config_store]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import json
import shutil
import threading
import time
from pathlib import Path

from atlasgeo_ai.gateway.pathguard import within_workspace
from atlasgeo_ai.paths import LIDAR_PREVIEW_DIRNAME as PREVIEW_DIRNAME
from atlasgeo_ai.paths import free_path
from atlasgeo_ai.tools.config_store import file_lock

META_SUFFIX = ".json"
ZONES_SUFFIX = "_zonas"                 # recortes de MDT/DSM por zona de un resultado
RESERVATION_REUSE_S = 600.0             # una reserva sin resultado se reutiliza unos minutos (WebUI y Job, misma ruta)
_reserve_lock = threading.Lock()


def preview_dir(origin: str | Path) -> Path:
    """Carpeta de vista previa de una nube: `vista_previa_lidar/` junto a ella (dentro de su workspace)."""
    d = Path(origin).parent / PREVIEW_DIRNAME
    d.mkdir(parents=True, exist_ok=True)
    return d


def is_staged(path: str | Path) -> bool:
    """Es un resultado en vista previa: vive en una carpeta `vista_previa_lidar` DENTRO de un workspace registrado
    (fuera de los workspaces no cuenta: el nombre de la carpeta solo no da acceso a nada)."""
    p = Path(path)
    return p.parent.name.lower() == PREVIEW_DIRNAME and within_workspace(p)


def _meta(path: Path) -> Path:
    return path.with_name(path.name + META_SUFFIX)


def source_of(path: str | Path) -> str | None:
    """Nube original de la que proviene un resultado en vista previa (None si no lo es o no tiene metadatos)."""
    p = Path(path)
    if not is_staged(p):
        return None
    try:
        return json.loads(_meta(p).read_text(encoding="utf-8")).get("source")
    except (OSError, ValueError):
        return None


def _reserve(folder: Path, name: str, origin: str) -> Path:
    """Primer nombre libre (`nube_ml.las`, `nube_ml_2.las`...) y lo reserva escribiendo sus metadatos: dos corridas a
    la vez no eligen el mismo aunque todavia no exista el archivo."""
    with _reserve_lock, file_lock(folder / ".reserva"):
        candidate = folder / name
        n = 2
        while candidate.exists() or (_meta(candidate).exists() and not _unused_reservation(candidate, origin)):
            candidate = folder / f"{Path(name).stem}_{n}{Path(name).suffix}"
            n += 1
        _meta(candidate).write_text(json.dumps({"source": origin, "at": time.time()}), encoding="utf-8")
    return candidate


def _unused_reservation(candidate: Path, origin: str) -> bool:
    """Reserva reciente del mismo origen cuyo resultado aun no se escribio: la WebUI pide la ruta (para abrirla al
    terminar) y luego el Job la pide de nuevo; los dos deben recibir la misma."""
    try:
        data = json.loads(_meta(candidate).read_text(encoding="utf-8"))
        return data.get("source") == origin and time.time() - float(data.get("at") or 0) < RESERVATION_REUSE_S
    except (OSError, ValueError, TypeError):
        return False


def stage_path(input_path: str, suffix: str, ext: str | None = None) -> str:
    """Ruta en la vista previa para el resultado de aplicar `suffix` a `input_path` (registra el origen).
    `ext` fuerza otra extension (p. ej. '.tif' para un DTM/CHM generado desde una nube)."""
    src = Path(input_path)
    origin = source_of(src) or str(src)
    name = f"{src.stem}{suffix}{ext or src.suffix or '.las'}"
    return str(_reserve(preview_dir(origin), name, origin))


def workspace_path(input_path: str, suffix: str, ext: str | None = None) -> str:
    """Ruta para guardar un producto DIRECTAMENTE en el workspace (sin pasar por la vista previa): junto a la nube
    de entrada o, si esta está en la vista previa, junto a su original. Nombre único: nunca sobrescribe."""
    src = Path(input_path)
    origin = source_of(src) if is_staged(src) else str(src)
    if not origin or not Path(origin).parent.is_dir():
        raise FileNotFoundError("No se conoce la carpeta del original; usa Descargar.")
    return str(free_path(Path(origin).parent / f"{src.stem}{suffix}{ext or src.suffix or '.las'}"))


def _drop_extras(p: Path) -> None:
    """Metadatos y recortes por zona de un resultado; y la carpeta de vista previa si quedo vacia."""
    _meta(p).unlink(missing_ok=True)
    shutil.rmtree(p.with_name(p.stem + ZONES_SUFFIX), ignore_errors=True)
    purge_orphans(p.parent)
    try:
        (p.parent / ".reserva.lock").unlink(missing_ok=True)
        p.parent.rmdir()                       # falla (y se ignora) si aun hay otras vistas previas
    except OSError:
        pass


def commit(path: str, name: str = "") -> str:
    """Guarda un resultado en vista previa junto a su original (nombre único; nunca sobrescribe). Se MUEVE: esta en
    la misma unidad, asi que no se duplican los GB."""
    p = Path(path)
    if not is_staged(p) or not p.is_file():
        raise FileNotFoundError("No es un resultado en vista previa.")
    origin = source_of(p)
    dest_dir = Path(origin).parent if origin and Path(origin).parent.is_dir() else None
    if dest_dir is None:
        raise FileNotFoundError("No se conoce la carpeta del original; usa Descargar.")
    dest = free_path(dest_dir / f"{Path(name).stem if name else p.stem}{p.suffix}")
    shutil.move(str(p), str(dest))
    _drop_extras(p)
    return str(dest)


def discard(path: str) -> str | None:
    """Borra un resultado de la vista previa y devuelve la nube original (para volver a verla)."""
    p = Path(path)
    if not is_staged(p):
        raise ValueError("Solo se descartan resultados en vista previa.")
    origin = source_of(p)
    p.unlink(missing_ok=True)
    live_path(p).unlink(missing_ok=True)
    _drop_extras(p)
    return origin


def live_path(out: str | Path) -> Path:
    """Instantánea ligera del resultado parcial de un Job de zonas (mismo directorio, se borra al terminar)."""
    p = Path(out)
    return p.with_name(p.stem + ".live.las")


def purge_orphans(folder: str | Path, max_age_s: float = 3600.0) -> int:
    """Borra metadatos sin resultado en `folder` (Jobs cancelados o fallidos). Respeta los recientes: pueden ser de
    un Job en curso que todavia no escribio su salida."""
    now = time.time()
    n = 0
    for meta in Path(folder).glob("*" + META_SUFFIX):
        if meta.with_name(meta.name[: -len(META_SUFFIX)]).exists():
            continue
        try:
            if now - meta.stat().st_mtime > max_age_s:
                meta.unlink()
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
