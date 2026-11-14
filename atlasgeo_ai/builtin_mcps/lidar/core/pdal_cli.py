# ==============================================================================
# SCRIPT_ID: lidar_core_pdal_cli
# DESCRIPTION: Backend PDAL por línea de comandos (`pdal pipeline`). Permite usar PDAL
#   real (SMRF/PMF/CSF, streaming) sin el paquete pip 'pdal': basta el ejecutable que
#   ya traen QGIS/OSGeo4W, conda o el PATH. Se descubre solo.
# INPUTS: {"spec": "dict pipeline PDAL"}
# OUTPUTS: {"metadata": "dict con el metadata del pipeline (filters.stats, etc.)"}
# DEPENDENCIES: [pdal (ejecutable)]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import contextvars
import json
import os
import shutil
import subprocess
import tempfile
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

# Valor «sin dato» único de todos los GeoTIFF que escribe el módulo LiDAR.
NODATA = -9999.0

# Tiempo máximo (s) de un pipeline de PDAL; configurable por env ATLASGEO_PDAL_TIMEOUT o por argumento.
DEFAULT_TIMEOUT_S = 3600


def pdal_timeout(timeout: float | None = None) -> float:
    """Timeout efectivo: argumento explícito > env ATLASGEO_PDAL_TIMEOUT > 3600 s."""
    if timeout is not None and timeout > 0:
        return float(timeout)
    try:
        v = float(os.getenv("ATLASGEO_PDAL_TIMEOUT", ""))
        if v > 0:
            return v
    except ValueError:
        pass
    return float(DEFAULT_TIMEOUT_S)


def las_header_problem(path: str) -> str | None:
    """Revisa SOLO la cabecera binaria de un LAS/LAZ y devuelve el problema (texto) o None si es plausible.

    laspy se CUELGA (bucle de minutos/horas sin poder cancelarse) al abrir un archivo cuya cabecera declara un numero
    absurdo de VLR, y puede intentar reservar RAM para un conteo de puntos inventado: ambos ocurren con archivos
    truncados, descargas a medias o un archivo que no es LAS. Esta comprobacion es barata y se hace ANTES de laspy."""
    import struct

    try:
        size = os.path.getsize(path)
        with open(path, "rb") as fh:
            head = fh.read(375)
    except OSError as exc:
        return f"no se puede leer el archivo: {exc}"
    if size == 0:
        return "el archivo está vacío (0 bytes)"
    if len(head) < 227 or head[:4] != b"LASF":
        return "no es un archivo LAS/LAZ válido (cabecera ausente o corrupta)"
    header_size, offset_pts, n_vlr = struct.unpack_from("<HII", head, 94)
    fmt = head[104]
    rec_len = struct.unpack_from("<H", head, 105)[0]
    count = struct.unpack_from("<I", head, 107)[0]
    if not 227 <= header_size <= 375 or header_size > size:
        return "cabecera LAS corrupta (tamaño de cabecera inválido)"
    if offset_pts < header_size or offset_pts > size:
        return "cabecera LAS corrupta o archivo truncado (el inicio de los puntos cae fuera del archivo)"
    if n_vlr * 54 > offset_pts - header_size:
        return "cabecera LAS corrupta (número de VLR imposible)"
    if head[25] >= 4 and header_size >= 375 and len(head) >= 255:        # LAS 1.4: conteo de 64 bits
        count = struct.unpack_from("<Q", head, 247)[0] or count
    if not fmt & 0x80 and rec_len and count * rec_len > size - offset_pts:   # sin comprimir: los puntos deben caber
        return f"archivo truncado o corrupto: declara {count:,} puntos pero no caben en {size:,} bytes"
    return None


def open_las(path: str, *args: Any, **kwargs: Any):
    """`laspy.open` con la comprobacion de cabecera previa (ValueError claro en vez de colgarse)."""
    import laspy

    if not args and "mode" not in kwargs:
        problem = las_header_problem(str(path))
        if problem:
            raise ValueError(f"'{path}': {problem}")
    return laspy.open(path, *args, **kwargs)


def read_las(path: str):
    """`laspy.read` con la comprobacion de cabecera previa."""
    import laspy

    problem = las_header_problem(str(path))
    if problem:
        raise ValueError(f"'{path}': {problem}")
    return laspy.read(path)


def same_file(a: str, b: str) -> bool:
    """¿Apuntan las dos rutas al MISMO archivo? (abspath + normcase + realpath; samefile si ambos existen)."""
    try:
        if os.path.exists(a) and os.path.exists(b):
            return os.path.samefile(a, b)
    except OSError:
        pass
    norm = lambda p: os.path.normcase(os.path.realpath(os.path.abspath(str(p))))  # noqa: E731
    return norm(a) == norm(b)


# Cancelación cooperativa: el Job fija aquí «¿lo detuvo el usuario?». Los hilos (asyncio.to_thread) heredan el
# contexto, así que run_pipeline y los bucles pesados lo ven sin pasar parámetros.
cancel_check: contextvars.ContextVar[Callable[[], bool] | None] = contextvars.ContextVar("lidar_cancel_check", default=None)


class PipelineCancelled(Exception):
    """El usuario detuvo el Job mientras PDAL (o un cálculo pesado) corría."""


def check_cancel() -> None:
    fn = cancel_check.get()
    if fn is not None and fn():
        raise PipelineCancelled("detenido por el usuario")


def _kill_tree(proc: subprocess.Popen) -> None:
    """Mata pdal y sus hijos (taskkill /T en Windows): si no, sigue consumiendo RAM/CPU tras cancelar."""
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True, timeout=20)
        else:
            proc.kill()
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        proc.kill()
    except OSError:
        pass
    try:
        proc.wait(timeout=10)
    except subprocess.SubprocessError:
        pass

_CANDIDATE_DIRS = (
    r"C:\OSGeo4W\bin",
    r"C:\OSGeo4W64\bin",
)
_EXE_CACHE: dict[tuple[str, str], str] = {}


def _exe_from_env(value: str | None, name: str) -> str | None:
    """`ATLASGEO_PDAL_EXE`/`PDAL_EXE` puede apuntar al ejecutable o a la carpeta que lo contiene."""
    if not value:
        return None
    p = Path(value.strip().strip('"'))
    if p.is_file():
        return str(p)
    if p.is_dir() and (p / name).is_file():
        return str(p / name)
    return None


def _candidate_dirs() -> list[str]:
    """Carpetas donde suele vivir pdal: OSGeo4W/QGIS (glob + variables de entorno) y conda."""
    dirs: list[str] = list(_CANDIDATE_DIRS)
    for root in (os.getenv("OSGEO4W_ROOT"), os.getenv("QGIS_PREFIX_PATH")):
        if root:
            r = Path(root)
            dirs += [str(r / "bin"), str(r.parent / "bin") if r.name.lower() == "qgis" else str(r)]
    bases = [os.getenv("ProgramFiles"), os.getenv("ProgramFiles(x86)"), "C:\\", os.getenv("SystemDrive", "C:") + "\\"]
    for base in dict.fromkeys(b for b in bases if b):
        bp = Path(base)
        if not bp.is_dir():
            continue
        for pat in ("QGIS*", "OSGeo4W*"):
            try:
                for p in bp.glob(pat):
                    dirs += [str(p / "bin"), str(p / "apps" / "qgis" / "bin")]
            except OSError:
                continue
    for prefix in (os.getenv("CONDA_PREFIX"), str(Path.home() / "miniconda3"), str(Path.home() / "anaconda3"),
                   str(Path.home() / "miniforge3"), str(Path.home() / "mambaforge")):
        if prefix:
            dirs += [str(Path(prefix) / "Library" / "bin"), str(Path(prefix) / "bin")]
    return list(dict.fromkeys(dirs))


def find_pdal_exe(refresh: bool = False) -> str | None:
    """Ruta al ejecutable `pdal`: env ATLASGEO_PDAL_EXE (alias PDAL_EXE) > PATH > OSGeo4W/QGIS > conda.

    El hallazgo positivo se cachea (la búsqueda recorre varios directorios); `refresh=True` lo ignora. Los alias de
    entorno son coherentes: ATLASGEO_PDAL_EXE manda y, si no es válido, se prueba PDAL_EXE."""
    name = "pdal.exe" if os.name == "nt" else "pdal"
    key = (os.getenv("ATLASGEO_PDAL_EXE") or "", os.getenv("PDAL_EXE") or "")
    if not refresh:
        hit = _EXE_CACHE.get(key)
        if hit and Path(hit).is_file():
            return hit
    found = _exe_from_env(key[0], name) or _exe_from_env(key[1], name) or shutil.which("pdal")
    if not found:
        for d in _candidate_dirs():
            candidate = Path(d) / name
            if candidate.is_file():
                found = str(candidate)
                break
    if found:
        _EXE_CACHE[key] = found
    return found


def _geo_env(exe: str) -> dict[str, str]:
    """PROJ/GDAL propios del PDAL elegido (PostgreSQL fija PROJ_LIB global y lo rompería)."""
    env = dict(os.environ)
    root = Path(exe).resolve().parent.parent
    proj = root / "share" / "proj"
    if proj.is_dir():
        env["PROJ_LIB"] = str(proj)
        env["PROJ_DATA"] = str(proj)
    for gdal in (root / "apps" / "gdal" / "share" / "gdal", root / "share" / "gdal"):
        if gdal.is_dir():
            env["GDAL_DATA"] = str(gdal)
            break
    env["PATH"] = str(Path(exe).resolve().parent) + os.pathsep + env.get("PATH", "")
    return env


def pdal_version(exe: str) -> str:
    try:
        out = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=30, env=_geo_env(exe))
        for line in out.stdout.splitlines():
            if line.lower().startswith("pdal"):
                return line.split("(")[0].strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return "pdal"


def run_pipeline(exe: str, spec: dict[str, Any], timeout: float | None = None) -> dict[str, Any]:
    """Ejecuta un pipeline y devuelve su metadata. Lanza RuntimeError con el stderr de PDAL si falla y
    PipelineCancelled (matando el proceso) si el Job se detiene. Corre con prioridad baja para no congelar el equipo.
    `timeout` (s): argumento > env ATLASGEO_PDAL_TIMEOUT > 3600."""
    timeout = pdal_timeout(timeout)
    with tempfile.TemporaryDirectory(prefix="atlasgeo_pdal_") as tmp:
        pipe = Path(tmp) / "pipeline.json"
        meta = Path(tmp) / "metadata.json"
        pipe.write_text(json.dumps(spec), encoding="utf-8")
        flags = getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0) if os.name == "nt" else 0
        with open(Path(tmp) / "out.txt", "w+", encoding="utf-8", errors="replace") as fout,                 open(Path(tmp) / "err.txt", "w+", encoding="utf-8", errors="replace") as ferr:
            proc = subprocess.Popen([exe, "pipeline", str(pipe), f"--metadata={meta}"], stdout=fout, stderr=ferr,
                                    env=_geo_env(exe), creationflags=flags)
            t0 = time.time()
            try:
                while proc.poll() is None:
                    check_cancel()
                    if time.time() - t0 > timeout:
                        raise RuntimeError(f"PDAL superó el tiempo máximo ({timeout:g} s) y se detuvo (ajusta ATLASGEO_PDAL_TIMEOUT)")
                    time.sleep(0.3)
            except BaseException:
                _kill_tree(proc)
                raise
            fout.seek(0); ferr.seek(0)
            out, err = fout.read(), ferr.read()
        if proc.returncode != 0:
            raise RuntimeError((err or out or f"pdal terminó con código {proc.returncode}").strip()[-800:])
        if meta.is_file():
            try:
                return json.loads(meta.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                pass
    return {}


def class_counts(metadata: dict[str, Any]) -> dict[int, int]:
    """Cuenta de puntos por clase a partir del metadata de un `filters.stats` (enumerate=Classification)."""
    def walk(node: Any):
        if isinstance(node, dict):
            if "statistic" in node:
                yield from node["statistic"] if isinstance(node["statistic"], list) else [node["statistic"]]
            for v in node.values():
                yield from walk(v)
        elif isinstance(node, list):
            for v in node:
                yield from walk(v)

    for stat in walk(metadata):
        if isinstance(stat, dict) and stat.get("name") == "Classification" and "counts" in stat:
            counts: dict[int, int] = {}
            for item in stat["counts"]:
                value, _, count = str(item).partition("/")
                try:
                    counts[int(float(value))] = int(count)
                except ValueError:
                    continue
            return counts
    return {}
