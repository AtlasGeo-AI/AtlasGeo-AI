"""Modo headless: un Metashape sin ventana por pedido (`metashape.exe -r run_in_metashape.py <pedido>`).

Mientras corre el script de `-r`, Metashape no muestra su ventana; ademas se lanza con SW_HIDE y sin consola.
El puente en vivo no arranca en estos procesos (ATLASGEO_METASHAPE_HEADLESS=1)."""

from __future__ import annotations

import contextlib
import logging
import os
import shutil
import subprocess
import uuid
from pathlib import Path
from typing import Any

from atlasgeo_ai.builtin_mcps.metashape.atlasgeo_metashape import protocol
from atlasgeo_ai.builtin_mcps.metashape.atlasgeo_metashape.jsonio import read_json, write_json
from atlasgeo_ai.builtin_mcps.metashape.core import install
from atlasgeo_ai.paths import metashape_runtime_dir, publish_layout
from atlasgeo_ai.tools.process_control import forget_pid, register_pid

log = logging.getLogger(__name__)

ENTRY = Path(__file__).resolve().parents[1] / "run_in_metashape.py"
OWN_PIDS: set[int] = set()   # procesos headless vivos de AtlasGeo (no cuentan como "otro Metashape abierto")


def runner() -> tuple[list[str] | None, str | None]:
    """Comando base para ejecutar ENTRY, o (None, mensaje) si no hay Metashape utilizable."""
    py = install.module_python()
    if py is not None:
        return [str(py), str(ENTRY)], None
    exe = install.find_exe()
    if exe is not None:
        return [str(exe), "-r", str(ENTRY)], None
    return None, install.SETUP_HELP


def _startupinfo() -> Any:
    if os.name != "nt":
        return None
    si = subprocess.STARTUPINFO()
    si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    si.wShowWindow = 0   # SW_HIDE
    return si


def popen(cmd: list[str], **kw: Any) -> subprocess.Popen:
    env = {**os.environ, protocol.ENV_HEADLESS: "1", protocol.ENV_PATHS_MANIFEST: str(publish_layout())}
    proc = subprocess.Popen(cmd, env=env, stdin=subprocess.DEVNULL, startupinfo=_startupinfo(),
                            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0, **kw)
    OWN_PIDS.add(proc.pid)
    try:  # 'Matar programa' de la WebUI solo termina PIDs que AtlasGeo registro (nunca tu Metashape)
        register_pid("metashape", proc.pid, Path(cmd[0]).name)
    except Exception:  # noqa: BLE001 - el registro es una ayuda, no debe impedir el trabajo
        log.warning("no se pudo registrar el PID %s de Metashape", proc.pid, exc_info=True)
    return proc


def run(payload: dict[str, Any], timeout: float) -> dict[str, Any]:
    """Ejecuta una operacion y espera su respuesta {"ok", "result"|"error"}."""
    base, err = runner()
    if base is None:
        return {"ok": False, "error": err}
    work = metashape_runtime_dir() / "requests" / uuid.uuid4().hex[:12]
    req_path, out_path = work / "request.json", work / "response.json"
    write_json(req_path, {**payload, "response": str(out_path)})
    try:
        proc = popen([*base, str(req_path)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, cwd=str(work))
    except OSError as exc:
        shutil.rmtree(work, ignore_errors=True)
        return {"ok": False, "error": f"No se pudo lanzar Metashape ({base[0]}): {exc}"}
    try:
        stdout, _ = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        kill(proc.pid)
        proc.communicate()
        res = {"ok": False, "error": f"Metashape excedio el timeout de {timeout:.0f}s (sube `timeout` o usa un job)."}
    else:
        data = read_json(out_path)
        tail = (stdout or b"").decode("utf-8", "replace")[-600:]
        res = data if isinstance(data, dict) else {"ok": False, "error": f"Metashape termino sin respuesta "
                                                                     f"(rc={proc.returncode}): {tail}"}
    finally:
        # Cualquier salida (tambien una excepcion o una cancelacion) cierra Metashape y limpia su pedido.
        if proc.poll() is None:
            kill(proc.pid)
        OWN_PIDS.discard(proc.pid)
        with contextlib.suppress(Exception):
            forget_pid("metashape", proc.pid)
        shutil.rmtree(work, ignore_errors=True)
    return res


def start(payload: dict[str, Any], job_dir: Path) -> subprocess.Popen | str:
    """Lanza un job en segundo plano (no espera). Devuelve el proceso o un mensaje de error."""
    base, err = runner()
    if base is None:
        return err or install.SETUP_HELP
    req_path = job_dir / "request.json"
    write_json(req_path, {**payload, "job_dir": str(job_dir), "response": str(job_dir / "response.json")})
    log_f = (job_dir / "worker.log").open("a", encoding="utf-8")
    try:
        return popen([*base, str(req_path)], stdout=log_f, stderr=subprocess.STDOUT, cwd=str(job_dir))
    except OSError as exc:
        return f"No se pudo lanzar Metashape con '{base[0]}': {exc}. Revisa METASHAPE_EXE/METASHAPE_PYTHON_PATH."
    finally:
        log_f.close()   # el hijo ya heredo el descriptor


KILL_TIMEOUT_S = 15


def kill(pid: int) -> None:
    with contextlib.suppress(OSError, subprocess.SubprocessError):
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, check=False,
                           creationflags=subprocess.CREATE_NO_WINDOW, timeout=KILL_TIMEOUT_S)
        else:
            os.kill(pid, 15)
    OWN_PIDS.discard(pid)
