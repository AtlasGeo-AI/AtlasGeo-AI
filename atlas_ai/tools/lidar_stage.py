# ==============================================================================
# SCRIPT_ID: tools_lidar_stage
# DESCRIPTION: Área de vista previa (staging) de LiDAR. Los resultados de clasificar
#   se escriben primero en ~/.atlasai/lidar/staging/ para verlos en el visor de la
#   WebUI SIN tocar el workspace; el usuario decide después: guardarlos en el
#   workspace del original (nunca sobrescribe), descargarlos o descartarlos.
# INPUTS: {"path": "str ruta de una nube (original o en staging)"}
# OUTPUTS: {"str": "ruta de salida/destino"}
# DEPENDENCIES: [atlas_ai.paths]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import json
import shutil
from pathlib import Path

from atlas_ai.paths import lidar_staging_dir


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


def stage_path(input_path: str, suffix: str) -> str:
    """Ruta en staging para el resultado de aplicar `suffix` a `input_path` (registra el origen)."""
    src = Path(input_path)
    origin = source_of(src) or str(src)
    out = staging_dir() / f"{src.stem}{suffix}{src.suffix or '.las'}"
    _meta(out).write_text(json.dumps({"source": origin}), encoding="utf-8")
    return str(out)


def commit(path: str, name: str = "") -> str:
    """Copia un resultado en staging a la carpeta del original (nombre único; nunca sobrescribe)."""
    p = Path(path)
    if not is_staged(p) or not p.is_file():
        raise FileNotFoundError("No es un resultado en vista previa.")
    origin = source_of(p)
    dest_dir = Path(origin).parent if origin and Path(origin).parent.is_dir() else None
    if dest_dir is None:
        raise FileNotFoundError("No se conoce la carpeta del original; usa Descargar.")
    stem = Path(name).stem if name else p.stem
    dest = dest_dir / f"{stem}{p.suffix}"
    n = 2
    while dest.exists():
        dest = dest_dir / f"{stem}_{n}{p.suffix}"
        n += 1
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
    return origin
