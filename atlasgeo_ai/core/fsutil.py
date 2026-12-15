"""E/S de archivos compartida por todo AtlasGeo: escritura atomica, locks entre procesos y lectura tolerante de JSON.

Sin dependencias del resto del paquete (solo la libreria estandar): lo pueden usar `paths`, `config_store`, el cerebro,
el gateway y los servidores MCP sin crear ciclos de import. Los programas externos que no cargan `atlasgeo_ai`
(Metashape, el worker de arcpy) tienen su propia copia minima.
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

LOCK_SUFFIX = ".lock"
DEFAULT_LOCK_TIMEOUT_S = 15.0
_LOCK_POLL_S = 0.05
_REPLACE_RETRIES = 20          # en Windows el destino puede estar abierto un instante (antivirus, otro lector)
_REPLACE_WAIT_S = 0.05

_log = logging.getLogger(__name__)
_THREAD_LOCKS: dict[str, threading.RLock] = {}
_THREAD_LOCKS_GUARD = threading.Lock()
_LOCK_DEPTH: dict[str, int] = {}


def _os_lock(fh: Any, unlock: bool = False) -> None:
    fh.seek(0)
    if os.name == "nt":
        import msvcrt

        msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK if unlock else msvcrt.LK_NBLCK, 1)
    else:
        import fcntl

        fcntl.flock(fh.fileno(), fcntl.LOCK_UN if unlock else (fcntl.LOCK_EX | fcntl.LOCK_NB))


@contextlib.contextmanager
def os_file_lock(lock_path: Path | str, timeout: float = DEFAULT_LOCK_TIMEOUT_S, *,
                 strict: bool = True) -> Iterator[bool]:
    """Lock exclusivo ENTRE PROCESOS sobre `lock_path` (msvcrt en Windows, fcntl en POSIX). Rinde True si se obtuvo.

    Si no se logra en `timeout`: con `strict` lanza TimeoutError; si no, sigue sin lock (rinde False), para quien
    prefiere escribir a perder el dato (el grafo del cerebro)."""
    lp = Path(lock_path)
    lp.parent.mkdir(parents=True, exist_ok=True)
    fh = open(lp, "a+b")
    locked = False
    try:
        deadline = time.monotonic() + timeout
        while True:
            try:
                _os_lock(fh)
                locked = True
                break
            except OSError:
                if time.monotonic() >= deadline:
                    if strict:
                        raise TimeoutError(f"No se pudo bloquear {lp} (otro proceso lo usa)") from None
                    _log.warning("lock %s no obtenido en %.0fs; se sigue sin lock", lp, timeout)
                    break
                time.sleep(_LOCK_POLL_S)
        yield locked
    finally:
        if locked:
            with contextlib.suppress(OSError):
                _os_lock(fh, unlock=True)
        fh.close()


@contextlib.contextmanager
def file_lock(path: Path | str, timeout: float = DEFAULT_LOCK_TIMEOUT_S) -> Iterator[None]:
    """Lock exclusivo y reentrante sobre `path` (hilos + procesos), via el archivo `<path>.lock`."""
    key = str(Path(path))
    with _THREAD_LOCKS_GUARD:
        tlock = _THREAD_LOCKS.setdefault(key, threading.RLock())
    with tlock:
        depth = _LOCK_DEPTH.get(key, 0)
        if depth > 0:  # reentrante: ya tenemos el lock de proceso
            _LOCK_DEPTH[key] = depth + 1
            try:
                yield
            finally:
                _LOCK_DEPTH[key] -= 1
            return
        with os_file_lock(Path(path).with_name(Path(path).name + LOCK_SUFFIX), timeout):
            _LOCK_DEPTH[key] = 1
            try:
                yield
            finally:
                _LOCK_DEPTH[key] = 0


def restrict_to_owner(path: Path | str) -> bool:
    """Deja el archivo legible/escribible solo por el usuario actual (best-effort). POSIX: ``chmod 0600``. Windows:
    ``icacls /inheritance:r`` + permiso solo para el usuario. Devuelve True si se aplico; nunca lanza."""
    path = Path(path)
    try:
        if os.name != "nt":
            os.chmod(path, 0o600)
            return True
        import getpass
        import subprocess

        user = os.environ.get("USERNAME") or getpass.getuser()
        domain = os.environ.get("USERDOMAIN", "")
        who = f"{domain}\\{user}" if domain else user
        proc = subprocess.run(
            ["icacls", str(path), "/inheritance:r", "/grant:r", f"{who}:(F)"],
            capture_output=True, text=True, timeout=15,
        )
        return proc.returncode == 0
    except Exception:  # noqa: BLE001 - endurecer permisos nunca debe impedir guardar
        return False


def atomic_write_text(path: Path | str, text: str, encoding: str = "utf-8", newline: str | None = None,
                      private: bool = False) -> None:
    """Escribe en un temporal unico (proceso + hilo) junto a `path` y lo reemplaza con os.replace: todo o nada.
    El temporal se borra siempre, tambien si algo falla. ``private=True`` restringe el archivo al usuario actual
    ANTES del reemplazo (el destino nunca queda legible por otros)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        with open(tmp, "w", encoding=encoding, newline=newline) as fh:
            fh.write(text)
            fh.flush()
            with contextlib.suppress(OSError):
                os.fsync(fh.fileno())
        if private:
            restrict_to_owner(tmp)
        last: Exception | None = None
        for _ in range(_REPLACE_RETRIES):
            try:
                os.replace(tmp, path)
                return
            except PermissionError as exc:
                last = exc
                time.sleep(_REPLACE_WAIT_S)
        raise last  # type: ignore[misc]
    finally:
        with contextlib.suppress(OSError):
            tmp.unlink(missing_ok=True)


def write_json(path: Path | str, data: Any, indent: int | None = 2, default: Any = None,
               private: bool = False) -> None:
    """Guarda `data` como JSON con escritura atomica (UTF-8 sin escapar). `default` convierte lo que no es JSON."""
    atomic_write_text(path, json.dumps(data, ensure_ascii=False, indent=indent, default=default), private=private)


def read_json_dict(path: Path | str) -> dict[str, Any]:
    """Objeto JSON de un archivo de estado; {} si no existe, no se puede leer o no es un objeto. Para estado que
    se reconstruye solo (jobs, cache, sesiones): un archivo de configuracion usa read_json_or_quarantine."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def quarantine_corrupt(path: Path) -> Path:
    """Renombra `path` a `<path>.corrupt-<ts>` y devuelve la nueva ruta."""
    stamp = time.strftime("%Y%m%d-%H%M%S")
    dest = path.with_name(f"{path.name}.corrupt-{stamp}")
    n = 1
    while dest.exists():
        dest = path.with_name(f"{path.name}.corrupt-{stamp}-{n}")
        n += 1
    os.replace(path, dest)
    return dest


TAIL_BLOCK_BYTES = 64 * 1024


def tail_lines(path: Path | str, count: int, block: int = TAIL_BLOCK_BYTES) -> list[str]:
    """Las ultimas `count` lineas de un archivo de texto, leyendo hacia atras por bloques (no carga el archivo entero:
    los logs pueden pesar megas). [] si no se puede leer."""
    if count <= 0:
        return []
    try:
        with open(path, "rb") as fh:
            fh.seek(0, os.SEEK_END)
            pos = fh.tell()
            data = b""
            while pos > 0 and data.count(b"\n") <= count:
                step = min(block, pos)
                pos -= step
                fh.seek(pos)
                data = fh.read(step) + data
    except OSError:
        return []
    return data.decode("utf-8", errors="replace").splitlines()[-count:]
