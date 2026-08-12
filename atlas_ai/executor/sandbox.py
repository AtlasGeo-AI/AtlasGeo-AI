# ==============================================================================
# SCRIPT_ID: gateway_sandbox
# DESCRIPTION: Sandbox de validación de scripts (Fase 2). Ejecuta código Python
#   en un directorio temporal aislado mediante un subproceso (asyncio), captura
#   stdout/stderr con timeout (mata el árbol de procesos al expirar), usa un
#   entorno limpio sin variables sensibles, lista los archivos producidos y
#   limpia el directorio al final (REGLA 2.3).
# INPUTS: {"code": "str", "script_id": "str", "args": "list[str]", "timeout": "float", "env_extra": "dict"}
# OUTPUTS: {"SandboxResult": "exit_code, stdout, stderr, error, produced_files, ..."}
# DEPENDENCIES: [asyncio]
# ==============================================================================

from __future__ import annotations

import asyncio
import contextlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from atlas_ai.gateway.config import BASE_DIR

# Variables de entorno que nunca deben llegar al subproceso del sandbox.
_SENSITIVE_ENV_RE = re.compile(
    r"(TOKEN|KEY|SECRET|PASSWORD|PASSWD|API_?KEY|AUTH|CREDENTIAL)", re.IGNORECASE
)

# Bloques obligatorios de la cabecera de contrato (REGLA 2.2).
CONTRACT_FIELDS = ("SCRIPT_ID", "DESCRIPTION", "INPUTS", "OUTPUTS", "DEPENDENCIES", "EPSG_TARGET")


@dataclass
class SandboxResult:
    """Resultado de una ejecución en el sandbox (feedback para el LLM)."""

    script_id: str
    success: bool
    exit_code: int | None = None
    stdout: str = ""
    stderr: str = ""
    error: str | None = None
    timed_out: bool = False
    duration: float = 0.0
    command: list[str] = field(default_factory=list)
    workdir: str = ""
    produced_files: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "script_id": self.script_id,
            "success": self.success,
            "exit_code": self.exit_code,
            "stdout": self.stdout,
            "stderr": self.stderr,
            "error": self.error,
            "timed_out": self.timed_out,
            "duration_seconds": round(self.duration, 3),
            "command": self.command,
            "workdir": self.workdir,
            "produced_files": self.produced_files,
        }


class Sandbox:
    """Entorno aislado para probar scripts antes de persistirlos.

    Cada llamada a ``run_python`` crea un directorio nuevo y único
    (``<base>/<script_id>_<timestamp>``), ejecuta el código en un subproceso
    con timeout y devuelve el feedback (Pilar 1) sin tocar el repositorio.
    """

    MAX_OUTPUT_CHARS = 200_000
    MAX_PRODUCED_FILES = 200

    def __init__(
        self,
        logger: Any,
        base_dir: Path | None = None,
        python_cmd: str | None = None,
        default_timeout: float = 60.0,
        max_timeout: float = 300.0,
    ) -> None:
        self.logger = logger
        self.base_dir = base_dir or Path(
            os.getenv("SANDBOX_PATH", str(Path(tempfile.gettempdir()) / "atlasai_sandbox"))
        )
        self.python_cmd = python_cmd or os.getenv("SANDBOX_PYTHON") or sys.executable
        self.default_timeout = default_timeout
        self.max_timeout = max_timeout

    # ------------------------------------------------------------- Creación

    def create_session_dir(self, script_id: str) -> Path:
        """Crea un directorio de trabajo aislado y único para una ejecución."""
        safe_id = re.sub(r"[^\w\-]", "_", script_id)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        session_dir = self.base_dir / f"{safe_id}_{stamp}"
        session_dir.mkdir(parents=True, exist_ok=True)
        return session_dir

    def clean_session_dir(self, session_dir: Path) -> None:
        """Elimina el directorio del sandbox (REGLA 2.3: sin temporales)."""
        if session_dir is None:
            return
        with contextlib.suppress(OSError):
            shutil.rmtree(session_dir, ignore_errors=True)

    # ------------------------------------------------------------ Ejecución

    async def run_python(
        self,
        code: str,
        *,
        script_id: str,
        args: list[str] | None = None,
        timeout: float | None = None,
        env_extra: dict[str, str] | None = None,
        workdir: Path | None = None,
    ) -> SandboxResult:
        """Ejecuta el código Python en aislamiento y captura su feedback."""
        timeout = min(timeout or self.default_timeout, self.max_timeout)
        session_dir = workdir or self.create_session_dir(script_id)

        script_path = session_dir / "main.py"
        script_path.write_text(code, encoding="utf-8")

        command = [self.python_cmd, str(script_path), *(args or [])]
        env = self._isolated_env(env_extra)
        creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0

        self.logger.info(
            f"[sandbox] '{script_id}' -> {' '.join(command)} (timeout={timeout}s)"
        )
        started = time.monotonic()
        try:
            proc = await asyncio.create_subprocess_exec(
                *command,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=str(session_dir),
                env=env,
                creationflags=creationflags,
            )
        except Exception as exc:  # noqa: BLE001
            self.logger.error(f"[sandbox] '{script_id}' no se pudo lanzar: {exc}")
            return SandboxResult(
                script_id=script_id,
                success=False,
                error=f"fallo al lanzar subproceso: {exc}",
                command=command,
                workdir=str(session_dir),
            )

        timed_out = False
        try:
            stdout_b, stderr_b = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        except asyncio.TimeoutError:
            timed_out = True
            self._kill_process_tree(proc)
            with contextlib.suppress(Exception):
                await proc.wait()
            stdout_b, stderr_b = b"", b""
            self.logger.warning(f"[sandbox] '{script_id}' excedió {timeout}s; matado")
        except Exception as exc:  # noqa: BLE001
            self._kill_process_tree(proc)
            stdout_b, stderr_b = b"", b""
            self.logger.error(f"[sandbox] '{script_id}' error de ejecución: {exc}")

        duration = time.monotonic() - started
        stdout = self._decode(stdout_b)
        stderr = self._decode(stderr_b)

        return SandboxResult(
            script_id=script_id,
            success=proc.returncode == 0 and not timed_out,
            exit_code=proc.returncode,
            stdout=stdout,
            stderr=stderr,
            error=(
                f"timeout tras {timeout}s" if timed_out
                else (stderr.strip() or None) if proc.returncode != 0 else None
            ),
            timed_out=timed_out,
            duration=duration,
            command=command,
            workdir=str(session_dir),
            produced_files=self._list_produced(session_dir, exclude={script_path.name}),
        )

    # ---------------------------------------------------------------- Utils

    def _isolated_env(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        """Entorno del subproceso: sin variables sensibles, UTF-8, PYTHONPATH del repo."""
        env = {
            k: v for k, v in os.environ.items() if not _SENSITIVE_ENV_RE.search(k)
        }
        env.update(
            {
                "PYTHONIOENCODING": "utf-8",
                "PYTHONUNBUFFERED": "1",
                "PYTHONWARNINGS": "ignore",
                "PYTHONPATH": str(BASE_DIR),
            }
        )
        if extra:
            env.update({k: str(v) for k, v in extra.items()})
        return env

    def _decode(self, data: bytes) -> str:
        return data.decode("utf-8", errors="replace")[: self.MAX_OUTPUT_CHARS]

    def _kill_process_tree(self, proc: asyncio.subprocess.Process) -> None:
        """Mata el proceso y su árbol (Windows: taskkill /T; resto: kill)."""
        pid = proc.pid
        if pid is None:
            return
        with contextlib.suppress(Exception):
            if os.name == "nt":
                subprocess.run(
                    ["taskkill", "/F", "/T", "/PID", str(pid)],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=10,
                )
            else:
                proc.kill()

    def _list_produced(self, session_dir: Path, exclude: set[str] | None = None) -> list[dict[str, Any]]:
        """Archivos creados por el script dentro del sandbox (relpath + tamaño)."""
        exclude = exclude or set()
        files: list[dict[str, Any]] = []
        for path in sorted(session_dir.rglob("*")):
            if path.is_file() and path.name not in exclude:
                files.append(
                    {
                        "path": str(path.relative_to(session_dir)),
                        "size_bytes": path.stat().st_size,
                    }
                )
                if len(files) >= self.MAX_PRODUCED_FILES:
                    break
        return files


def check_contract_header(code: str) -> list[str]:
    """Valida la cabecera de contrato (REGLA 2.2). Devuelve los campos ausentes."""
    missing = []
    for field_name in CONTRACT_FIELDS:
        if not re.search(rf"^\s*#\s*{re.escape(field_name)}\s*:", code, re.MULTILINE):
            missing.append(field_name)
    return missing
