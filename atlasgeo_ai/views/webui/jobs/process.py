"""Subprocesos de los jobs (salida linea a linea al job) y rutas seguras dentro de los workspaces."""

from __future__ import annotations

import asyncio
import contextlib
import os
import platform
import shutil
import sys
from datetime import datetime
from pathlib import Path

from atlasgeo_ai.core import tempfiles
from atlasgeo_ai.tools import resources
from atlasgeo_ai.tools.config_store import AtlasConfig
from atlasgeo_ai.views.webui.jobs.job import Job

CREATE_NO_WINDOW = 0x08000000 if platform.system() == "Windows" else 0


async def _exec(cmd: list[str], cwd: Path | None, job: "Job", env: dict[str, str] | None = None) -> int:
    """Ejecuta un subproceso volcando su stdout/stderr al job, línea a línea."""
    job.emit("cmd", "> " + " ".join(cmd))
    run_env = None
    if env:
        run_env = {**os.environ, **env}
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        cwd=str(cwd) if cwd else None,
        env=run_env,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
        creationflags=CREATE_NO_WINDOW,
    )
    try:
        while True:
            try:
                chunk = await proc.stdout.readline()
            except ValueError:
                # Linea mas larga que el limite del StreamReader (p. ej. progreso sin
                # saltos de linea): se descarta en vez de abortar el job con el
                # subproceso bloqueado escribiendo a una tuberia llena.
                job.emit("warn", "(línea de salida demasiado larga omitida)")
                continue
            if not chunk:
                break
            text = chunk.decode("utf-8", errors="replace").rstrip()
            if text:
                job.emit("out", text)
        return await proc.wait()
    finally:
        # Cancelacion (Descartar/Matar) o error: no dejar huerfano pip/git/uv.
        if proc.returncode is None:
            with contextlib.suppress(ProcessLookupError, OSError):
                proc.kill()
            with contextlib.suppress(Exception, asyncio.CancelledError):
                await asyncio.wait_for(proc.wait(), timeout=5)


def _py() -> str:
    return sys.executable or "python"


def _within_workspace(path: Path, allow_root: bool = True) -> bool:
    """True si `path` vive dentro de un workspace registrado (seguridad).
    Con allow_root=False la RAIZ del workspace no cuenta (no se borra/renombra entero)."""
    config = AtlasConfig()
    root = Path(path).resolve()
    for w in config.list_workspaces().values():
        w_root = Path(w["path"]).resolve()
        try:
            root.relative_to(w_root)
        except ValueError:
            continue
        if not allow_root and root == w_root:
            continue
        return True
    return False


def _workspace_containing(path: Path) -> str | None:
    """Nombre del workspace registrado que contiene `path` (o None)."""
    config = AtlasConfig()
    root = Path(path).resolve()
    for name, w in config.list_workspaces().items():
        try:
            root.relative_to(Path(w["path"]).resolve())
            return name
        except ValueError:
            continue
    return None


async def _rescan_after(job: "Job", output_path: str) -> None:
    """Re-cataloga el workspace donde quedó un producto nuevo (siempre se trabaja
    dentro de un workspace que rastrea sus archivos)."""
    name = _workspace_containing(Path(output_path))
    if name is None:
        return
    await asyncio.to_thread(resources.rescan_workspace, name)
    job.emit("sys", f"Workspace '{name}' re-catalogado (producto nuevo: {Path(output_path).name})")


def _move_to_trash(target: Path) -> None:
    from atlasgeo_ai.paths import trash_dir

    trash = trash_dir()
    trash.mkdir(parents=True, exist_ok=True)
    dest = trash / target.name
    if dest.exists():
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        dest = trash / f"{target.stem}_{stamp}{target.suffix}"
        n = 1
        while dest.exists():
            dest = trash / f"{target.stem}_{stamp}-{n}{target.suffix}"
            n += 1
    shutil.move(str(target), str(dest))
    tempfiles.touch(dest)    # la papelera caduca contando desde que el archivo entro en ella
