# ==============================================================================
# SCRIPT_ID: metashape_mcp_server
# DESCRIPTION: Servidor MCP de Agisoft Metashape (fotogrametria). No importa
#   Metashape: lanza `worker.py` como SUBPROCESO con el interprete que el usuario
#   indique (METASHAPE_PYTHON_PATH = python con el modulo Metashape, o
#   METASHAPE_EXE = metashape.exe para modo headless `-r`). El pipeline corre en
#   segundo plano; el servidor solo lanza, consulta progreso y cancela. Sin
#   Metashape configurado el servidor no se registra (ver gateway/config.py) y
#   cada tool devuelve instrucciones claras.
# INPUTS: {"photos_dir": "str carpeta con fotos", "output_dir": "str carpeta de salida"}
# OUTPUTS: {"dict": "job_id / estado con progreso / productos (dem, ortomosaico, nube LAS, reporte)"}
# DEPENDENCIES: [Metashape Pro (Agisoft) en un interprete aparte]
# EPSG_TARGET: dynamic (crs_epsg opcional)
# ==============================================================================
"""Servidor MCP de Metashape.

NO verificado contra una instalación real de Metashape en este repositorio: el worker
usa la API documentada de Agisoft (1.x/2.x) y se prueba con un módulo `Metashape`
simulado. La primera vez, ejecuta `metashape_check` para confirmar versión y licencia.
"""

from __future__ import annotations

import asyncio
import json
import os
import signal
import subprocess
import sys
import time
import uuid
from pathlib import Path
from typing import Any

from mcp.server.fastmcp import FastMCP

from atlasgeo_ai.builtin_mcps import get_logger

log = get_logger("metashape-mcp", server_name="metashape")

mcp = FastMCP("Metashape-Server")

WORKER = Path(__file__).with_name("worker.py")
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".dng"}
QUALITIES = ("low", "medium", "high")
PRODUCTS = ("dem", "orthomosaic", "point_cloud", "report")
_STALL_SECONDS = 600
_PROCS: dict[str, subprocess.Popen] = {}
_SETUP_HELP = (
    "Metashape no está configurado. Define en .env METASHAPE_PYTHON_PATH (python con el módulo "
    "Metashape instalado) o METASHAPE_EXE (ruta a metashape.exe, modo headless) y ejecuta atlasgeo_reload."
)


def _index_path() -> Path:
    from atlasgeo_ai.paths import logs_dir

    return logs_dir() / "metashape_jobs.json"


def _load_index() -> dict[str, str]:
    try:
        data = json.loads(_index_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):  # ValueError cubre JSONDecodeError y UnicodeDecodeError
        return {}
    # Un indice corrupto (lista, null...) no debe tumbar list_jobs/get_job_status.
    return {str(k): str(v) for k, v in data.items()} if isinstance(data, dict) else {}


def _save_index(idx: dict[str, str]) -> None:
    p = _index_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(idx, indent=2), encoding="utf-8")


def _runner(*extra: str) -> list[str] | None:
    py = os.getenv("METASHAPE_PYTHON_PATH", "").strip()
    exe = os.getenv("METASHAPE_EXE", "").strip()
    if py:
        return [py, str(WORKER), *extra]
    if exe:
        return [exe, "-r", str(WORKER), *extra]
    return None


def _creationflags() -> int:
    return subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0


def _check_impl() -> dict[str, Any]:
    cmd = _runner("--check")
    if cmd is None:
        return {"available": False, "runner": "none", "error": _SETUP_HELP}
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=90,
            creationflags=_creationflags(),
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {
            "available": False,
            "runner": cmd[0],
            "error": f"{type(exc).__name__}: {exc}",
        }
    for line in reversed((proc.stdout or "").strip().splitlines()):
        try:
            info = json.loads(line)
            return {**info, "runner": cmd[0]}
        except json.JSONDecodeError:
            continue
    return {
        "available": False,
        "runner": cmd[0],
        "error": (proc.stderr or proc.stdout or "sin salida")[-400:],
    }


def _list_photos_impl(photos_dir: str) -> dict[str, Any]:
    d = Path(photos_dir)
    if not d.is_dir():
        return {"error": f"No existe la carpeta: {photos_dir}"}
    files = [p for p in d.iterdir() if p.suffix.lower() in IMAGE_EXTS and p.is_file()]
    total = 0
    for p in files:
        try:
            total += p.stat().st_size
        except OSError:  # foto borrada entre iterdir() y stat()
            pass
    res: dict[str, Any] = {
        "photos_dir": photos_dir,
        "count": len(files),
        "total_mb": round(total / 1024 / 1024, 1),
        "extensions": sorted({p.suffix.lower() for p in files}),
    }
    if len(files) < 3:
        res["warning"] = (
            "Se necesitan al menos 3 fotos con solape (recomendado >= 20) para reconstruir."
        )
    return res


def _start_impl(
    photos_dir: str,
    output_dir: str,
    name: str = "proyecto",
    quality: str = "medium",
    products: list[str] | None = None,
    crs_epsg: int | None = None,
    overwrite: bool = False,
) -> dict[str, Any]:
    cmd_base = _runner()
    if cmd_base is None:
        return {"error": _SETUP_HELP}
    if quality not in QUALITIES:
        return {"error": f"quality debe ser una de {QUALITIES}"}
    bad = [p for p in (products or []) if p not in PRODUCTS]
    if bad:
        return {"error": f"products inválidos {bad}; válidos: {list(PRODUCTS)}"}
    info = _list_photos_impl(photos_dir)
    if "error" in info:
        return info
    if info["count"] < 3:
        return {"error": info["warning"]}
    if not str(output_dir or "").strip():
        return {"error": "output_dir es obligatorio (una cadena vacia escribiria en el directorio de trabajo)."}
    safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in name) or "proyecto"
    out = Path(output_dir).resolve()
    if Path(photos_dir).resolve() in out.parents or out == Path(photos_dir).resolve():
        return {
            "error": "output_dir no puede estar dentro de photos_dir (no se modifican las fotos originales)."
        }
    if (out / f"{safe}.psx").exists() and not overwrite:
        return {
            "error": f"Ya existe {safe}.psx en {out}. Usa otro name u overwrite=true."
        }

    job_id = uuid.uuid4().hex[:8]
    job_dir = out / "_atlasgeo_jobs" / job_id
    job_dir.mkdir(parents=True, exist_ok=True)
    spec = {
        "photos_dir": str(Path(photos_dir).resolve()),
        "output_dir": str(out),
        "job_dir": str(job_dir),
        "name": safe,
        "quality": quality,
        "products": products or list(PRODUCTS),
        "crs_epsg": crs_epsg,
    }
    spec_path = job_dir / "spec.json"
    spec_path.write_text(json.dumps(spec, indent=2), encoding="utf-8")
    (job_dir / "progress.json").write_text(
        json.dumps(
            {
                "state": "running",
                "stage": "Iniciando",
                "percent": 0.0,
                "message": "",
                "products": {},
                "error": None,
                "updated_at": time.time(),
            }
        ),
        encoding="utf-8",
    )
    cmd = _runner(str(spec_path))
    logf = (job_dir / "worker.log").open("a", encoding="utf-8")
    try:
        proc = subprocess.Popen(
            cmd,
            stdout=logf,
            stderr=subprocess.STDOUT,
            cwd=str(job_dir),
            creationflags=_creationflags(),
        )
    except OSError as exc:  # interprete/exe inexistente o sin permisos: el job no debe quedar "running"
        logf.close()
        (job_dir / "progress.json").write_text(
            json.dumps({"state": "error", "stage": "", "percent": 0.0, "products": {}, "message": "no arranco",
                        "error": f"no se pudo lanzar Metashape ({cmd[0]}): {exc}", "updated_at": time.time()}),
            encoding="utf-8",
        )
        return {"error": f"No se pudo lanzar Metashape con '{cmd[0]}': {exc}. Revisa METASHAPE_PYTHON_PATH/METASHAPE_EXE."}
    logf.close()  # el hijo ya heredo el descriptor; no se filtra el manejador en el servidor
    _PROCS[job_id] = proc
    (job_dir / "pid").write_text(str(proc.pid), encoding="utf-8")
    idx = _load_index()
    idx[job_id] = str(job_dir)
    _save_index(idx)
    log.info(
        f"[metashape] job {job_id}: {info['count']} fotos, calidad {quality}, salida {out}"
    )
    return {
        "job_id": job_id,
        "photos": info["count"],
        "output_dir": str(out),
        "quality": quality,
        "next_step": "consulta el avance con get_job_status(job_id); puede tardar de minutos a horas.",
    }


def _status_impl(job_id: str) -> dict[str, Any]:
    job_dir = _load_index().get(job_id)
    if not job_dir:
        return {"error": f"job '{job_id}' desconocido (ver list_jobs)"}
    jd = Path(job_dir)
    try:
        data = json.loads((jd / "progress.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"job_id": job_id, "state": "unknown", "error": "sin progress.json"}
    if not isinstance(data, dict):
        return {"job_id": job_id, "state": "unknown", "error": "progress.json corrupto"}
    proc = _PROCS.get(job_id)
    if data.get("state") == "running":
        exited = proc is not None and proc.poll() is not None
        stale = time.time() - float(data.get("updated_at", 0)) > _STALL_SECONDS
        if exited:
            data.update(
                state="error",
                error=data.get("error")
                or f"el proceso terminó (rc={proc.returncode}) sin cerrar el job",
                message="ver worker.log",
            )
        elif proc is None and stale:
            data.update(
                state="stalled",
                message=f"sin actualizar hace >{_STALL_SECONDS // 60} min (¿se cerró Metashape?)",
            )
    return {
        "job_id": job_id,
        **{
            k: data.get(k)
            for k in ("state", "stage", "percent", "message", "products", "error")
        },
        "job_dir": str(jd),
    }


def _cancel_impl(job_id: str) -> dict[str, Any]:
    job_dir = _load_index().get(job_id)
    if not job_dir:
        return {"error": f"job '{job_id}' desconocido"}
    jd = Path(job_dir)
    try:
        data = json.loads((jd / "progress.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    proc = _PROCS.get(job_id)
    pid = proc.pid if proc else None
    if pid is None:
        try:
            pid = int((jd / "pid").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pid = None
    # Un job ya terminado/cancelado no se mata: su PID pudo reciclarse para otro proceso del usuario.
    if data.get("state") != "running" or (proc is not None and proc.poll() is not None):
        pid = None
    if pid is not None and pid <= 0:
        pid = None
    if pid is not None:
        try:
            if os.name == "nt":
                subprocess.run(
                    ["taskkill", "/PID", str(pid), "/T", "/F"],
                    capture_output=True,
                    creationflags=_creationflags(),
                )
            else:
                os.kill(pid, signal.SIGTERM)
        except OSError as exc:
            log.warning(f"[metashape] no se pudo terminar {pid}: {exc}")
    if data.get("state") == "running":
        data.update(
            state="cancelled",
            message="cancelado por el usuario",
            updated_at=time.time(),
        )
        (jd / "progress.json").write_text(json.dumps(data), encoding="utf-8")
    return {"job_id": job_id, "state": "cancelled"}


@mcp.tool()
async def metashape_check() -> dict[str, Any]:
    """Comprueba que Metashape es utilizable: versión, licencia y qué intérprete se usa.
    Ejecútala primero. Requiere METASHAPE_PYTHON_PATH o METASHAPE_EXE en .env."""
    return await asyncio.to_thread(_check_impl)


@mcp.tool()
async def list_photos(photos_dir: str) -> dict[str, Any]:
    """Cuenta y resume las fotos de una carpeta (formatos, tamaño total) antes de procesarlas."""
    return await asyncio.to_thread(_list_photos_impl, photos_dir)


@mcp.tool()
async def process_photos(
    photos_dir: str,
    output_dir: str,
    name: str = "proyecto",
    quality: str = "medium",
    products: list[str] | None = None,
    crs_epsg: int | None = None,
    overwrite: bool = False,
) -> dict[str, Any]:
    """Lanza en segundo plano el pipeline completo de Metashape: alinear fotos, nube densa, DEM,
    ortomosaico y exportación. Devuelve un job_id (usa get_job_status). `quality`: low|medium|high.
    `products`: dem, orthomosaic, point_cloud, report (default todos). `crs_epsg` opcional
    (p. ej. 32718). Las fotos originales nunca se modifican; la salida va a `output_dir`.
    """
    return await asyncio.to_thread(
        _start_impl,
        photos_dir,
        output_dir,
        name,
        quality,
        products,
        crs_epsg,
        overwrite,
    )


@mcp.tool()
async def get_job_status(job_id: str) -> dict[str, Any]:
    """Estado de un job: state (running|done|error|cancelled|stalled), etapa, % y, al terminar,
    las rutas de los productos generados (DEM, ortomosaico, nube LAS, reporte, proyecto .psx).
    """
    return await asyncio.to_thread(_status_impl, job_id)


@mcp.tool()
async def list_jobs() -> list[dict[str, Any]]:
    """Lista los jobs de Metashape conocidos con su estado actual."""
    return await asyncio.to_thread(lambda: [_status_impl(j) for j in _load_index()])


@mcp.tool()
async def cancel_job(job_id: str) -> dict[str, Any]:
    """Cancela un job en curso (termina el proceso de Metashape)."""
    return await asyncio.to_thread(_cancel_impl, job_id)


if __name__ == "__main__":
    mcp.run(transport="stdio")
