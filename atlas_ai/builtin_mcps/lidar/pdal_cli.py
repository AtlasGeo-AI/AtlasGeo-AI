# ==============================================================================
# SCRIPT_ID: lidar_pdal_cli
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
    r"C:\Program Files\QGIS 3.40.0\bin",
    r"C:\Program Files\QGIS 3.34.0\bin",
)


def find_pdal_exe() -> str | None:
    """Ruta al ejecutable `pdal`: env ATLAS_PDAL_EXE > PATH > OSGeo4W/QGIS > conda."""
    env = os.getenv("ATLAS_PDAL_EXE") or os.getenv("PDAL_EXE")
    if env and Path(env).is_file():
        return env
    found = shutil.which("pdal")
    if found:
        return found
    name = "pdal.exe" if os.name == "nt" else "pdal"
    dirs = list(_CANDIDATE_DIRS)
    for base in (os.getenv("ProgramFiles"), os.getenv("ProgramFiles(x86)")):
        if base and Path(base).is_dir():
            dirs += [str(p / "bin") for p in Path(base).glob("QGIS*")]
    for prefix in (os.getenv("CONDA_PREFIX"), str(Path.home() / "miniconda3"), str(Path.home() / "anaconda3")):
        if prefix:
            dirs += [str(Path(prefix) / "Library" / "bin"), str(Path(prefix) / "bin")]
    for d in dirs:
        candidate = Path(d) / name
        if candidate.is_file():
            return str(candidate)
    return None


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


def run_pipeline(exe: str, spec: dict[str, Any], timeout: int = 3600) -> dict[str, Any]:
    """Ejecuta un pipeline y devuelve su metadata. Lanza RuntimeError con el stderr de PDAL si falla y
    PipelineCancelled (matando el proceso) si el Job se detiene. Corre con prioridad baja para no congelar el equipo."""
    with tempfile.TemporaryDirectory(prefix="atlas_pdal_") as tmp:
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
                        raise RuntimeError(f"PDAL superó el tiempo máximo ({timeout} s) y se detuvo")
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
