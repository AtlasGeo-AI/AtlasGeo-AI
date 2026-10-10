# ==============================================================================
# SCRIPT_ID: gateway_sandbox
# DESCRIPTION: Sandbox de validación de scripts (Fase 2). Ejecuta código Python
#   en un directorio temporal aislado mediante un subproceso (asyncio), captura
#   stdout/stderr con timeout (mata el árbol de procesos al expirar), usa un
#   entorno limpio sin variables sensibles, lista los archivos producidos y
#   limpia el directorio al final (REGLA 2.3). Fase 5.1: además aplica límites
#   de recursos (CPU/memoria) al subproceso vía ``ResourceLimits`` — POSIX con
#   ``resource.setrlimit`` en un ``preexec_fn``, Windows con un Job Object
#   (ctypes), best-effort en ambos casos (nunca rompe el sandbox si falla).
# INPUTS: {"code": "str", "script_id": "str", "args": "list[str]", "timeout": "float", "env_extra": "dict", "limits": "ResourceLimits | None"}
# OUTPUTS: {"SandboxResult": "exit_code, stdout, stderr, error, produced_files, ..."}
# DEPENDENCIES: [asyncio, ctypes (Windows), resource (POSIX)]
# ==============================================================================

from __future__ import annotations

import asyncio
import contextlib
import ctypes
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

# `resource` solo existe en POSIX (Linux/macOS). Import perezoso/condicional
# para no romper el import del módulo en Windows.
if os.name != "nt":
    import resource  # type: ignore[import-not-found]
else:  # pragma: no cover - trivial en Windows
    resource = None  # type: ignore[assignment]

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


@dataclass
class ResourceLimits:
    """Límites de recursos aplicados al subproceso del Sandbox (Fase 5.1).

    Best-effort en ambas plataformas: si el mecanismo nativo de límites no
    está disponible o falla al aplicarse, el sandbox degrada a "sin límite"
    con un warning en el logger — nunca lanza una excepción no controlada.
    """

    cpu_seconds: float = 60.0
    memory_mb: int = 512
    max_output_bytes: int = 500_000


def _posix_preexec_fn(cpu_seconds: float, memory_mb: int):
    """Construye el ``preexec_fn`` (solo POSIX) que aplica ``setrlimit`` en el hijo.

    Se ejecuta en el proceso hijo justo después del ``fork`` y antes del
    ``exec``. No hay forma segura de loguear desde ahí (stdio del hijo aún no
    está listo), así que cualquier fallo se ignora en silencio y el límite
    correspondiente simplemente no se aplica (best-effort, nunca debe
    impedir que el script se ejecute).
    """

    def _apply() -> None:
        try:
            cpu = max(1, int(cpu_seconds))
            resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu))
        except (ValueError, OSError):   # limite no soportado por el SO: el script corre sin ese tope
            pass
        try:
            mem_bytes = max(1, memory_mb) * 1024 * 1024
            resource.setrlimit(resource.RLIMIT_AS, (mem_bytes, mem_bytes))
        except (ValueError, OSError):
            pass

    return _apply


if os.name == "nt":  # pragma: no cover - específico de Windows
    from ctypes import wintypes

    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    class _JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_int64),
            ("PerJobUserTimeLimit", ctypes.c_int64),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        ]

    class _IO_COUNTERS(ctypes.Structure):
        _fields_ = [
            ("ReadOperationCount", ctypes.c_uint64),
            ("WriteOperationCount", ctypes.c_uint64),
            ("OtherOperationCount", ctypes.c_uint64),
            ("ReadTransferCount", ctypes.c_uint64),
            ("WriteTransferCount", ctypes.c_uint64),
            ("OtherTransferCount", ctypes.c_uint64),
        ]

    class _JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", _JOBOBJECT_BASIC_LIMIT_INFORMATION),
            ("IoInfo", _IO_COUNTERS),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    _JobObjectExtendedLimitInformation = 9
    _JOB_OBJECT_LIMIT_PROCESS_TIME = 0x00000002
    _JOB_OBJECT_LIMIT_PROCESS_MEMORY = 0x00000100
    _JOB_OBJECT_LIMIT_JOB_MEMORY = 0x00000200
    _PROCESS_ALL_ACCESS = 0x1F0FFF

    def _create_windows_job(cpu_seconds: float, memory_mb: int, logger: Any) -> int | None:
        """Crea un Job Object con límite de memoria y (best-effort) de CPU.

        Devuelve el handle (int) o ``None`` si no se pudo crear/configurar —
        en ese caso el llamador debe seguir sin límites, nunca abortar.
        """
        try:
            h_job = _kernel32.CreateJobObjectW(None, None)
            if not h_job:
                raise ctypes.WinError(ctypes.get_last_error())

            info = _JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
            mem_bytes = max(1, memory_mb) * 1024 * 1024
            info.BasicLimitInformation.LimitFlags = (
                _JOB_OBJECT_LIMIT_PROCESS_MEMORY | _JOB_OBJECT_LIMIT_JOB_MEMORY
            )
            info.ProcessMemoryLimit = ctypes.c_size_t(mem_bytes)
            info.JobMemoryLimit = ctypes.c_size_t(mem_bytes)
            if cpu_seconds and cpu_seconds > 0:
                # PerProcessUserTimeLimit está en unidades de 100 ns. Si se
                # excede, Windows termina el proceso automáticamente aunque
                # no haya un puerto de finalización (completion port) asociado.
                info.BasicLimitInformation.LimitFlags |= _JOB_OBJECT_LIMIT_PROCESS_TIME
                info.BasicLimitInformation.PerProcessUserTimeLimit = int(cpu_seconds * 10_000_000)

            ok = _kernel32.SetInformationJobObject(
                h_job,
                _JobObjectExtendedLimitInformation,
                ctypes.byref(info),
                ctypes.sizeof(info),
            )
            if not ok:
                raise ctypes.WinError(ctypes.get_last_error())
            return h_job
        except Exception as exc:  # noqa: BLE001 - degradar a "sin límite", nunca romper
            logger.warning(
                f"[sandbox] no se pudo crear/configurar el Job Object de Windows "
                f"(sin límite de memoria/CPU para este proceso): {exc}"
            )
            return None

    def _assign_windows_job(h_job: int, pid: int, logger: Any) -> None:
        """Asigna el proceso ``pid`` al Job Object ``h_job`` (best-effort)."""
        h_process = None
        try:
            h_process = _kernel32.OpenProcess(_PROCESS_ALL_ACCESS, False, pid)
            if not h_process:
                raise ctypes.WinError(ctypes.get_last_error())
            ok = _kernel32.AssignProcessToJobObject(h_job, h_process)
            if not ok:
                raise ctypes.WinError(ctypes.get_last_error())
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"[sandbox] no se pudo asignar el proceso al Job Object: {exc}")
        finally:
            if h_process:
                with contextlib.suppress(Exception):
                    _kernel32.CloseHandle(h_process)

    def _close_windows_handle(handle: int | None) -> None:
        if handle:
            with contextlib.suppress(Exception):
                _kernel32.CloseHandle(handle)

else:  # pragma: no cover - específico de POSIX

    def _create_windows_job(cpu_seconds: float, memory_mb: int, logger: Any) -> None:
        return None

    def _assign_windows_job(h_job: Any, pid: int, logger: Any) -> None:
        return None

    def _close_windows_handle(handle: Any) -> None:
        return None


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
        limits: ResourceLimits | None = None,
    ) -> SandboxResult:
        """Ejecuta el código Python en aislamiento y captura su feedback.

        ``limits`` (Fase 5.1, opcional) aplica topes de CPU/memoria al
        subproceso: en POSIX vía ``resource.setrlimit`` (RLIMIT_CPU/RLIMIT_AS)
        dentro de un ``preexec_fn``; en Windows vía un Job Object (ctypes).
        Si no se indica, se usan los valores por defecto de ``ResourceLimits``.
        """
        timeout = min(timeout or self.default_timeout, self.max_timeout)
        limits = limits or ResourceLimits()
        session_dir = workdir or self.create_session_dir(script_id)

        script_path = session_dir / "main.py"
        script_path.write_text(code, encoding="utf-8")

        command = [self.python_cmd, str(script_path), *(args or [])]
        env = self._isolated_env(env_extra)
        creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0

        # preexec_fn solo es válido en POSIX; en Windows lanza ValueError.
        subprocess_kwargs: dict[str, Any] = {}
        if os.name != "nt":
            subprocess_kwargs["preexec_fn"] = _posix_preexec_fn(limits.cpu_seconds, limits.memory_mb)

        self.logger.info(
            f"[sandbox] '{script_id}' -> {' '.join(command)} "
            f"(timeout={timeout}s, cpu={limits.cpu_seconds}s, mem={limits.memory_mb}MB)"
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
                **subprocess_kwargs,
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

        # Windows: sin preexec_fn disponible, se usa un Job Object best-effort
        # para acotar memoria (y, si aplica, CPU) del subproceso ya lanzado.
        job_handle = None
        if os.name == "nt":
            job_handle = _create_windows_job(limits.cpu_seconds, limits.memory_mb, self.logger)
            if job_handle and proc.pid:
                _assign_windows_job(job_handle, proc.pid, self.logger)

        timed_out = False
        try:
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
        finally:
            _close_windows_handle(job_handle)

        duration = time.monotonic() - started
        stdout = self._decode(stdout_b, max_chars=limits.max_output_bytes)
        stderr = self._decode(stderr_b, max_chars=limits.max_output_bytes)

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

    def _decode(self, data: bytes, max_chars: int | None = None) -> str:
        limit = self.MAX_OUTPUT_CHARS if max_chars is None else min(max_chars, self.MAX_OUTPUT_CHARS)
        return data.decode("utf-8", errors="replace")[:limit]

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


def parse_contract_header(code: str) -> dict[str, str]:
    """Extrae los valores de la cabecera de contrato (REGLA 2.2) como texto.

    Soporta valores en una línea (``# DESCRIPTION: ...``) y continuaciones
    comentadas (``#   más texto``) hasta el siguiente campo o línea no comentada.
    Campos ausentes no aparecen en el resultado.
    """
    found: dict[str, str] = {}
    current: str | None = None
    field_re = re.compile(r"^\s*#\s*([A-Z_]+)\s*:\s*(.*)$")
    for line in code.splitlines():
        if not line.lstrip().startswith("#"):
            if current is not None or found:
                break
            continue
        m = field_re.match(line)
        if m and m.group(1) in CONTRACT_FIELDS:
            current = m.group(1)
            found[current] = m.group(2).strip()
        elif current is not None:
            cont = line.lstrip().lstrip("#").strip()
            if not cont or set(cont) <= {"="}:
                current = None
            else:
                found[current] = f"{found[current]} {cont}".strip()
    return found


def check_contract_header(code: str) -> list[str]:
    """Valida la cabecera de contrato (REGLA 2.2). Devuelve los campos ausentes."""
    missing = []
    for field_name in CONTRACT_FIELDS:
        if not re.search(rf"^\s*#\s*{re.escape(field_name)}\s*:", code, re.MULTILINE):
            missing.append(field_name)
    return missing
