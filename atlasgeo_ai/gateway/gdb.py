# ==============================================================================
# SCRIPT_ID: gateway_gdb
# DESCRIPTION: Soporte de Geodatabase (File Geodatabase de ESRI, una CARPETA .gdb) como base espacial LOCAL de solo
#   lectura. Una .gdb no es SQLite: no se puede consultar con SQL/SpatiaLite, ni cruzar con otras bases, ni migrar
#   con las rutas existentes. En vez de duplicar todo eso, AtlasGeo mantiene una COPIA GeoPackage en el perfil
#   (~/.atlasgeo/gdb_cache/) leida con pyogrio (GDAL, controlador OpenFileGDB): las tools de bases espaciales
#   (spatial_db_*, ATTACH entre bases, db_migrate a PostGIS/.gpkg) la usan sin cambios. La copia se rehace sola si la
#   .gdb cambia y NUNCA se escribe: es una vista de la .gdb, no una base nueva.
# INPUTS: {"path": "str ruta a la carpeta .gdb"}
# OUTPUTS: {"gpkg": "str ruta de la copia GeoPackage", "layers": "list capas y filas"}
# DEPENDENCIES: [pyogrio]
# EPSG_TARGET: el de cada capa
# ==============================================================================
from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any, Callable

CHUNK_ROWS = 50_000
_GEOM_PROMOTE = {"Polygon": "MultiPolygon", "LineString": "MultiLineString"}


def is_gdb(path: Any) -> bool:
    """¿Es una carpeta .gdb? (no comprueba su contenido: eso lo hace `validate_gdb`)."""
    try:
        p = Path(str(path))
        return p.suffix.lower() == ".gdb" and p.is_dir()
    except (OSError, ValueError):
        return False


def validate_gdb(path: str | Path) -> str:
    """Comprueba que la carpeta sea una File Geodatabase real (marcador `gdb` o tablas .gdbtable). Devuelve la ruta."""
    p = Path(path)
    if not p.is_dir() or p.suffix.lower() != ".gdb":
        raise ValueError(f"Geodatabase no encontrada: {p} (debe ser la CARPETA que termina en .gdb)")
    try:
        names = os.listdir(p)
    except OSError as exc:
        raise ValueError(f"no se pudo leer la Geodatabase {p}: {exc}") from exc
    if "gdb" not in names and not any(n.lower().endswith(".gdbtable") for n in names):
        raise ValueError(f"{p.name} no parece una File Geodatabase de ESRI (faltan las tablas .gdbtable).")
    return str(p)


def cache_dir() -> Path:
    from atlasgeo_ai.paths import user_home

    return user_home() / "gdb_cache"


def mirror_path(gdb_path: str | Path) -> Path:
    p = Path(gdb_path).resolve()
    stem = re.sub(r"[^A-Za-z0-9_.-]+", "_", p.stem).strip("_") or "gdb"
    return cache_dir() / f"{stem}-{hashlib.sha1(str(p).lower().encode('utf-8')).hexdigest()[:8]}.gpkg"


def is_mirror(db_path: Any) -> bool:
    """¿Es una copia de Geodatabase? Esas bases son SOLO LECTURA: escribir desincronizaria la copia de la .gdb."""
    try:
        return Path(str(db_path)).resolve().parent == cache_dir().resolve()
    except (OSError, ValueError):
        return False


def _signature(gdb_path: Path) -> str:
    """Huella barata de la .gdb: nº de archivos, bytes y fecha de modificacion mas reciente."""
    n = size = latest = 0
    for f in gdb_path.iterdir():
        try:
            st = f.stat()
        except OSError:
            continue
        n += 1
        size += st.st_size
        latest = max(latest, st.st_mtime_ns)
    return f"{n}:{size}:{latest}"


def _sidecar(mirror: Path) -> Path:
    return mirror.with_suffix(".gpkg.json")


def is_fresh(gdb_path: str | Path) -> bool:
    mirror = mirror_path(gdb_path)
    try:
        meta = json.loads(_sidecar(mirror).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return mirror.is_file() and meta.get("sig") == _signature(Path(gdb_path))


def _target_geom(gt: str | None) -> str | None:
    """Tipo de la capa en el GeoPackage: poligonos/lineas pasan a Multi* (una capa mezcla simples y multi)."""
    if not gt:
        return None
    base, _, dims = gt.partition(" ")
    return _GEOM_PROMOTE.get(base, base) + (f" {dims}" if dims else "")


def build_mirror(gdb_path: str | Path, progress: Callable[[str], None] | None = None) -> dict[str, Any]:
    """Copia cada capa y tabla de la .gdb a un GeoPackage (por lotes: una capa grande no cabe entera en memoria)."""
    import pyogrio

    say = progress or (lambda _m: None)
    src = Path(validate_gdb(gdb_path))
    out = mirror_path(src)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.stem + ".tmp.gpkg")
    for stale in (tmp, _sidecar(out)):
        try:
            stale.unlink()
        except FileNotFoundError:
            pass
    try:
        layers = [(str(n), g) for n, g in pyogrio.list_layers(str(src)).tolist()]
    except Exception as exc:  # noqa: BLE001 - GDAL lanza varios tipos segun el fallo
        raise ValueError(f"no se pudo leer la Geodatabase {src.name}: {exc}") from exc
    if not layers:
        raise ValueError(f"la Geodatabase {src.name} no tiene capas ni tablas.")

    report: list[dict[str, Any]] = []
    for name, _g in layers:
        info = pyogrio.read_info(str(src), layer=name)
        total = int(info.get("features") or 0)
        gtype = _target_geom(info.get("geometry_type"))
        say(f"  copiando «{name}» ({total} filas)…")
        try:
            done, first = 0, True
            while first or done < total:
                df = pyogrio.read_dataframe(str(src), layer=name, skip_features=done, max_features=CHUNK_ROWS)
                kw: dict[str, Any] = {"driver": "GPKG", "layer": name, "append": not first}
                if gtype:
                    kw.update(geometry_type=gtype, promote_to_multi=gtype.startswith("Multi") or None)
                pyogrio.write_dataframe(df, str(tmp), **{k: v for k, v in kw.items() if v is not None})
                done += len(df)
                first = False
                if not len(df):
                    break
            report.append({"layer": name, "rows": done, "geometry": gtype, "crs": str(info.get("crs") or "")})
        except Exception as exc:  # noqa: BLE001 - una capa mala no tumba las demas
            report.append({"layer": name, "error": f"{type(exc).__name__}: {exc}"})
    if not any("error" not in r for r in report):
        raise ValueError("no se pudo copiar ninguna capa: " + "; ".join(r.get("error", "") for r in report))
    os.replace(tmp, out)
    _sidecar(out).write_text(
        json.dumps({"source": str(src), "sig": _signature(src), "layers": report}, ensure_ascii=False), encoding="utf-8")
    return {"gpkg": str(out), "layers": report}


def ensure_mirror(gdb_path: str | Path) -> str:
    """Ruta de la copia GeoPackage; la (re)crea si no existe o si la .gdb cambio."""
    if not is_fresh(gdb_path):
        build_mirror(gdb_path)
    return str(mirror_path(gdb_path))


def drop_mirror(gdb_path: str | Path) -> bool:
    """Borra la copia (al quitar la Geodatabase del registro). Nunca toca la .gdb."""
    out = mirror_path(gdb_path)
    gone = False
    for f in (out, _sidecar(out)):
        try:
            f.unlink()
            gone = True
        except FileNotFoundError:
            pass
        except OSError:
            pass
    return gone


__all__ = ["is_gdb", "validate_gdb", "cache_dir", "mirror_path", "is_mirror", "is_fresh", "build_mirror",
           "ensure_mirror", "drop_mirror"]
