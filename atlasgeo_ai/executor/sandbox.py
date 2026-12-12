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
#
#   IMPORTANTE - ALCANCE REAL: esto NO es aislamiento de IO ni de red. El script
#   corre como el mismo usuario del SO: puede leer/escribir cualquier archivo que
#   ese usuario pueda y abrir conexiones de red. Lo que SI hace: directorio de
#   trabajo propio y temporal, entorno por lista blanca (sin credenciales ni
#   HOME real ni PYTHONPATH del repo), timeout con matado del arbol de procesos,
#   topes de CPU/memoria/salida y limpieza. Para aislamiento real habria que usar
#   un contenedor/VM. La inspeccion AST previa es solo una barrera de mejor esfuerzo.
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
import signal
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

# `resource` solo existe en POSIX (Linux/macOS). Import perezoso/condicional
# para no romper el import del módulo en Windows.
if os.name != "nt":
    import resource  # type: ignore[import-not-found]
else:  # pragma: no cover - trivial en Windows
    resource = None  # type: ignore[assignment]

# Lista BLANCA de variables heredadas por el subproceso del sandbox (todo lo demás
# se descarta: tokens, claves, rutas del usuario...). Mayúsculas; en Windows el
# entorno no distingue mayúsculas/minúsculas.
_ENV_ALLOWLIST = frozenset({
    "PATH", "PATHEXT", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "OS",
    "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE", "PROCESSOR_IDENTIFIER",
    "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMW6432", "PROGRAMDATA",
    "COMMONPROGRAMFILES", "COMMONPROGRAMFILES(X86)", "COMMONPROGRAMW6432",
    "LANG", "LANGUAGE", "LC_ALL", "LC_CTYPE", "TZ",
    # Datos de librerías geoespaciales / certificados (no contienen secretos).
    "PROJ_LIB", "PROJ_DATA", "GDAL_DATA", "GDAL_DRIVER_PATH",
    "PDAL_DRIVER_PATH", "GEOTIFF_CSV", "SSL_CERT_FILE", "SSL_CERT_DIR",
    "REQUESTS_CA_BUNDLE", "CONDA_PREFIX", "VIRTUAL_ENV",
})

# Claves que el LLM NO puede fijar vía ``env_extra`` (cambian cómo arranca el
# intérprete o dónde busca ejecutables/librerías) y prefijos equivalentes.
_ENV_BLOCKLIST = frozenset({
    "PATH", "PATHEXT", "PYTHONPATH", "PYTHONHOME", "PYTHONSTARTUP", "PYTHONUSERBASE",
    "PYTHONINSPECT", "PYTHONBREAKPOINT", "PYTHONEXECUTABLE", "PYTHONSAFEPATH",
    "PYTHONNOUSERSITE", "PYTHONDONTWRITEBYTECODE", "PYTHONIOENCODING", "PYTHONUNBUFFERED",
    "PYTHONWARNINGS", "COMSPEC", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "HOME",
    "USERPROFILE", "APPDATA", "LOCALAPPDATA", "HOMEDRIVE", "HOMEPATH", "TEMP", "TMP",
    "TMPDIR", "SHELL", "IFS", "BASH_ENV", "ENV", "NODE_OPTIONS",
})
_ENV_BLOCK_PREFIXES = ("PYTHON", "LD_", "DYLD_", "ATLASGEO_", "SANDBOX_")
# Hilos de las librerias de algebra lineal del subproceso (ver build_safe_env).
_BLAS_THREAD_VARS = ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS")
_ENV_KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")


def validate_env_extra(extra: dict[str, Any] | None) -> tuple[dict[str, str], list[str]]:
    """Separa ``extra`` en (válidas, rechazadas) según la lista negra de claves."""
    ok: dict[str, str] = {}
    bad: list[str] = []
    if not extra:
        return ok, bad
    if not isinstance(extra, dict):
        return ok, ["<env no es un objeto>"]
    for k, v in extra.items():
        key = str(k)
        up = key.upper()
        if (
            not _ENV_KEY_RE.match(key)
            or up in _ENV_BLOCKLIST
            or up.startswith(_ENV_BLOCK_PREFIXES)
        ):
            bad.append(key)
        else:
            ok[key] = str(v)
    return ok, bad


def build_safe_env(
    *,
    home: Path | None = None,
    extra: dict[str, str] | None = None,
) -> dict[str, str]:
    """Entorno mínimo por lista blanca para ejecutar código no confiable.

    HOME/USERPROFILE/APPDATA/LOCALAPPDATA/TEMP/TMP apuntan a ``home`` (carpeta
    temporal propia) para que el proceso no encuentre la configuración real del
    usuario (contraseñas de PostGIS, tokens...). ``extra`` se aplica tal cual:
    el llamador es responsable de validarlo (ver ``validate_env_extra``).
    """
    env = {k: v for k, v in os.environ.items() if k.upper() in _ENV_ALLOWLIST}
    env.update(
        {
            "PYTHONIOENCODING": "utf-8",
            "PYTHONUNBUFFERED": "1",
            "PYTHONWARNINGS": "ignore",
        }
    )
    # OpenBLAS/OpenMP reservan un bufer por hilo de CPU al importar numpy y scipy (~490 MB con 8 hilos), lo que
    # agota el tope de memoria del sandbox antes de leer un dato. Con pocos hilos quedan ~120-180 MB.
    hilos = str(max(1, _env_int("ATLASGEO_SANDBOX_THREADS", 2)))
    env.update({var: hilos for var in _BLAS_THREAD_VARS})
    if home is not None:
        h = str(home)
        env.update(
            {
                "HOME": h, "USERPROFILE": h, "APPDATA": h, "LOCALAPPDATA": h,
                "XDG_CONFIG_HOME": h, "XDG_DATA_HOME": h, "XDG_CACHE_HOME": h,
                "TEMP": h, "TMP": h, "TMPDIR": h,
            }
        )
    if extra:
        env.update({k: str(v) for k, v in extra.items()})
    return env


def _env_int(name: str, default: int) -> int:
    try:
        return max(1, int(os.environ.get(name, "")))
    except ValueError:
        return default


def _env_float(name: str, default: float) -> float:
    try:
        v = float(os.environ.get(name, ""))
        return v if v > 0 else default
    except ValueError:
        return default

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

    cpu_seconds: float = field(default_factory=lambda: _env_float("ATLASGEO_SANDBOX_CPU_SECONDS", 60.0))
    memory_mb: int = field(default_factory=lambda: _env_int("ATLASGEO_SANDBOX_MEM_MB", 512))
    max_output_bytes: int = field(default_factory=lambda: _env_int("ATLASGEO_SANDBOX_MAX_OUTPUT_BYTES", 500_000))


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
    _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
    _CREATE_SUSPENDED = 0x00000004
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
            # KILL_ON_JOB_CLOSE: al cerrar el handle (fin normal, timeout o caída del
            # gateway) Windows mata TODO el árbol de procesos del script.
            info.BasicLimitInformation.LimitFlags = (
                _JOB_OBJECT_LIMIT_PROCESS_MEMORY
                | _JOB_OBJECT_LIMIT_JOB_MEMORY
                | _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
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
                "[sandbox] no se pudo crear/configurar el Job Object de Windows (sin límite de memoria/CPU para este proceso): %s", exc
            )
            return None

    def _assign_windows_job(h_job: int, pid: int, logger: Any, resume: bool = False) -> bool:
        """Asigna el proceso ``pid`` al Job Object ``h_job`` (best-effort).

        Con ``resume=True`` el proceso se creó con CREATE_SUSPENDED: tras asignarlo
        se reanuda con ``NtResumeProcess`` (así ningún hijo escapa del job antes de
        entrar). Devuelve False si el proceso quedó suspendido y no pudo reanudarse.
        """
        h_process = None
        resumed = not resume
        try:
            h_process = _kernel32.OpenProcess(_PROCESS_ALL_ACCESS, False, pid)
            if not h_process:
                raise ctypes.WinError(ctypes.get_last_error())
            ok = _kernel32.AssignProcessToJobObject(h_job, h_process)
            if not ok:
                raise ctypes.WinError(ctypes.get_last_error())
        except Exception as exc:  # noqa: BLE001
            logger.warning("[sandbox] no se pudo asignar el proceso al Job Object: %s", exc)
        finally:
            if resume and h_process:
                try:
                    resumed = ctypes.WinDLL("ntdll").NtResumeProcess(h_process) == 0
                except Exception as exc:  # noqa: BLE001
                    logger.warning("[sandbox] no se pudo reanudar el proceso suspendido: %s", exc)
                    resumed = False
            if h_process:
                with contextlib.suppress(Exception):
                    _kernel32.CloseHandle(h_process)
        return resumed

    def _close_windows_handle(handle: int | None) -> None:
        if handle:
            with contextlib.suppress(Exception):
                _kernel32.CloseHandle(handle)

else:  # pragma: no cover - específico de POSIX

    def _create_windows_job(cpu_seconds: float, memory_mb: int, logger: Any) -> None:
        return None

    def _assign_windows_job(h_job: Any, pid: int, logger: Any, resume: bool = False) -> bool:
        return True

    _CREATE_SUSPENDED = 0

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
        default_timeout: float | None = None,
        max_timeout: float | None = None,
    ) -> None:
        self.logger = logger
        self.base_dir = base_dir or Path(
            os.getenv("SANDBOX_PATH", str(Path(tempfile.gettempdir()) / "atlasgeo_sandbox"))
        )
        self.python_cmd = python_cmd or os.getenv("SANDBOX_PYTHON") or sys.executable
        # Límites configurables por entorno: ATLASGEO_SANDBOX_TIMEOUT / ATLASGEO_SANDBOX_MAX_TIMEOUT (s).
        self.default_timeout = (
            default_timeout if default_timeout is not None else _env_float("ATLASGEO_SANDBOX_TIMEOUT", 60.0)
        )
        self.max_timeout = (
            max_timeout if max_timeout is not None else _env_float("ATLASGEO_SANDBOX_MAX_TIMEOUT", 300.0)
        )

    # ------------------------------------------------------------- Creación

    def create_session_dir(self, script_id: str) -> Path:
        """Crea un directorio de trabajo aislado y único para una ejecución."""
        # Acotado: un script_id enorme (del LLM) rompia mkdir con OSError (ruta demasiado larga).
        safe_id = re.sub(r"[^\w\-]", "_", str(script_id or ""))[:60] or "script"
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
        """Ejecuta el código Python en un subproceso y captura su feedback (ver `run_code`)."""
        return await self.run_code(code, language="py", script_id=script_id, args=args, timeout=timeout,
                                   env_extra=env_extra, workdir=workdir, limits=limits)

    async def run_code(
        self,
        code: str,
        *,
        language: str,
        script_id: str,
        args: list[str] | None = None,
        timeout: float | None = None,
        env_extra: dict[str, str] | None = None,
        workdir: Path | None = None,
        limits: ResourceLimits | None = None,
    ) -> SandboxResult:
        """Ejecuta código Python (`py`) o JavaScript con Node (`js`) en un subproceso y captura su feedback.

        NO es aislamiento de IO/red (ver cabecera del módulo). ``limits`` aplica
        topes de CPU/memoria: POSIX con ``resource.setrlimit`` en ``preexec_fn`` y
        ``start_new_session`` (el timeout mata el grupo con ``killpg``); Windows con
        un Job Object KILL_ON_JOB_CLOSE al que se asigna el proceso creado
        SUSPENDIDO y reanudado después (ningún hijo escapa del job).
        ``env_extra`` (viene del LLM) se valida contra una lista negra de claves
        (PATH, PYTHONPATH, PYTHONHOME...): si hay alguna, no se ejecuta nada.
        En timeout se CONSERVA la salida parcial capturada hasta ese momento.
        """
        timeout = self._effective_timeout(timeout)
        limits = limits or ResourceLimits()
        owns_dir = workdir is None          # carpeta propia: si la llamada se cancela, la borra el sandbox
        session_dir = workdir or self.create_session_dir(script_id)

        extra_ok, extra_bad = validate_env_extra(env_extra)
        if extra_bad:
            return SandboxResult(
                script_id=script_id,
                success=False,
                error=(
                    "variables de entorno no permitidas en 'env': "
                    + ", ".join(sorted(extra_bad))
                    + " (PATH/PYTHON*/LD_*/HOME... las fija el sandbox)"
                ),
                workdir=str(session_dir),
            )

        interpreter = self.python_cmd if language == "py" else shutil.which("node") if language == "js" else None
        if interpreter is None:
            return SandboxResult(
                script_id=script_id,
                success=False,
                error=("lenguaje no soportado: usa 'py' o 'js'" if language not in ("py", "js")
                       else "no se encontro Node.js en el PATH (necesario para scripts JavaScript)"),
                workdir=str(session_dir),
            )
        script_path = session_dir / f"main.{language}"
        try:
            script_path.write_text(code, encoding="utf-8")
        except (UnicodeEncodeError, TypeError, ValueError, OSError) as exc:
            # Codigo con surrogates sueltos / no-str: antes escapaba como excepcion no controlada.
            return SandboxResult(
                script_id=script_id,
                success=False,
                error=f"no se pudo escribir el script en el sandbox: {exc}",
                workdir=str(session_dir),
            )

        # args viene del LLM: todo se convierte a str (un entero rompia el spawn) y una no-lista se descarta.
        safe_args = [str(a) for a in args] if isinstance(args, (list, tuple)) else []
        command = [interpreter, str(script_path), *safe_args]
        home_dir = Path(tempfile.mkdtemp(prefix="atlasgeo_sbx_home_"))
        env = self._isolated_env(extra_ok, home=home_dir)

        # preexec_fn / start_new_session solo son válidos en POSIX.
        subprocess_kwargs: dict[str, Any] = {}
        creationflags = 0
        job_handle = None
        if os.name == "nt":
            creationflags = subprocess.CREATE_NO_WINDOW
            # El job se crea ANTES del spawn: el proceso nace suspendido, entra al
            # job y solo entonces corre (cierra la ventana de carrera).
            job_handle = _create_windows_job(limits.cpu_seconds, limits.memory_mb, self.logger)
            if job_handle:
                creationflags |= _CREATE_SUSPENDED
        else:
            subprocess_kwargs["preexec_fn"] = _posix_preexec_fn(limits.cpu_seconds, limits.memory_mb)
            subprocess_kwargs["start_new_session"] = True

        self.logger.info(
            "[sandbox] '%s' -> %s (timeout=%ss, cpu=%ss, mem=%sMB)",
            script_id, ' '.join(command), timeout, limits.cpu_seconds, limits.memory_mb
        )
        started = time.monotonic()
        try:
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
                self.logger.error("[sandbox] '%s' no se pudo lanzar: %s", script_id, exc)
                return SandboxResult(
                    script_id=script_id,
                    success=False,
                    error=f"fallo al lanzar subproceso: {exc}",
                    command=command,
                    workdir=str(session_dir),
                )

            if job_handle and proc.pid:
                resumed = _assign_windows_job(
                    job_handle, proc.pid, self.logger, resume=bool(creationflags & _CREATE_SUSPENDED)
                )
                if not resumed:
                    self._kill_process_tree(proc)
                    return SandboxResult(
                        script_id=script_id,
                        success=False,
                        error="no se pudo reanudar el proceso del sandbox tras asignarlo al Job Object",
                        command=command,
                        workdir=str(session_dir),
                    )

            out_buf, err_buf = bytearray(), bytearray()
            cap = max(1, limits.max_output_bytes)
            truncated = {"stdout": False, "stderr": False}
            readers = [
                asyncio.ensure_future(self._drain(proc.stdout, out_buf, cap, truncated, "stdout")),
                asyncio.ensure_future(self._drain(proc.stderr, err_buf, cap, truncated, "stderr")),
            ]
            timed_out = False
            try:
                await asyncio.wait_for(proc.wait(), timeout=timeout)
            except asyncio.TimeoutError:
                timed_out = True
                self._kill_process_tree(proc)
                with contextlib.suppress(Exception):
                    await asyncio.wait_for(proc.wait(), timeout=10)
                self.logger.warning("[sandbox] '%s' excedió %ss; matado", script_id, timeout)
            except asyncio.CancelledError:
                # Cancelacion de la llamada: sin esto el script seguia vivo en POSIX (solo Windows tiene job).
                self._kill_process_tree(proc)
                for r in readers:
                    r.cancel()
                if owns_dir:            # quien llama no recibe el resultado y no podria limpiarla
                    self.clean_session_dir(session_dir)
                raise
            except Exception as exc:  # noqa: BLE001
                self._kill_process_tree(proc)
                self.logger.error("[sandbox] '%s' error de ejecución: %s", script_id, exc)
            # Drenar lo que quede en las tuberías (un nieto huérfano podría
            # mantenerlas abiertas: espera acotada y se cancela).
            with contextlib.suppress(Exception):
                await asyncio.wait_for(asyncio.gather(*readers, return_exceptions=True), timeout=5)
            for r in readers:
                if not r.done():
                    r.cancel()
        finally:
            _close_windows_handle(job_handle)  # KILL_ON_JOB_CLOSE: mata restos del árbol
            shutil.rmtree(home_dir, ignore_errors=True)

        duration = time.monotonic() - started
        stdout = self._decode(bytes(out_buf), max_chars=limits.max_output_bytes)
        stderr = self._decode(bytes(err_buf), max_chars=limits.max_output_bytes)
        if truncated["stdout"]:
            stdout += f"\n[salida truncada a {cap} bytes]"
        if truncated["stderr"]:
            stderr += f"\n[stderr truncado a {cap} bytes]"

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

    def _effective_timeout(self, timeout: Any) -> float:
        """Timeout pedido (posiblemente del LLM) acotado a [1s, max_timeout]."""
        try:
            value = float(timeout) if timeout else self.default_timeout
        except (TypeError, ValueError):
            value = self.default_timeout
        return max(1.0, min(value, self.max_timeout))

    @staticmethod
    async def _drain(stream: Any, buf: bytearray, cap: int, truncated: dict[str, bool], key: str) -> None:
        """Lee ``stream`` en streaming, guarda hasta ``cap`` bytes y descarta el resto
        (sigue leyendo para que el hijo no se bloquee con la tubería llena)."""
        if stream is None:
            return
        while True:
            chunk = await stream.read(65536)
            if not chunk:
                return
            room = cap - len(buf)
            if room > 0:
                buf.extend(chunk[:room])
            if len(chunk) > max(room, 0):
                truncated[key] = True

    def _isolated_env(self, extra: dict[str, str] | None = None, *, home: Path | None = None) -> dict[str, str]:
        """Entorno del subproceso por lista blanca (ver ``build_safe_env``).

        Sin PYTHONPATH del repo: el script NO puede ``import atlasgeo_ai``.
        """
        return build_safe_env(home=home, extra=extra)

    def _decode(self, data: bytes, max_chars: int | None = None) -> str:
        limit = self.MAX_OUTPUT_CHARS if max_chars is None else min(max_chars, self.MAX_OUTPUT_CHARS)
        return data.decode("utf-8", errors="replace")[:limit]

    def _kill_process_tree(self, proc: asyncio.subprocess.Process) -> None:
        """Mata el proceso y su árbol (Windows: taskkill /T; POSIX: killpg del grupo propio)."""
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
                try:
                    os.killpg(os.getpgid(pid), signal.SIGKILL)
                except (ProcessLookupError, PermissionError):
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
    field_re = re.compile(r"^\s*(?:#|//)\s*([A-Z_]+)\s*:\s*(.*)$")
    for line in code.splitlines():
        if not line.lstrip().startswith(("#", "//")):
            if current is not None or found:
                break
            continue
        m = field_re.match(line)
        if m and m.group(1) in CONTRACT_FIELDS:
            current = m.group(1)
            found[current] = m.group(2).strip()
        elif current is not None:
            cont = line.lstrip().lstrip("#/").strip()
            if not cont or set(cont) <= {"="}:
                current = None
            else:
                found[current] = f"{found[current]} {cont}".strip()
    return found


def check_contract_header(code: str) -> list[str]:
    """Valida la cabecera de contrato (REGLA 2.2). Devuelve los campos ausentes.

    Usa `parse_contract_header`: acepta `#` (Python) y `//` (JS) y solo mira el ENCABEZADO
    (un `# SCRIPT_ID:` perdido en mitad del codigo ya no cuenta)."""
    found = parse_contract_header(code)
    return [f for f in CONTRACT_FIELDS if f not in found]
