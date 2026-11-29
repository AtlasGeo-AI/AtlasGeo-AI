# ==============================================================================
# SCRIPT_ID: timer_step
# DESCRIPTION: Caja «Timer» de las recetas de AtlasGeo: espera un tiempo (`duration`), hasta una hora del dia
#   (`until`, reloj local; manana si ya paso) o hasta que un archivo exista y deje de crecer (`file`, con tope).
#   Revisa la cancelacion y avisa su avance en cada vuelta, asi el job no parece atascado mientras espera. La
#   validacion de la llave `timer` vive en tools/recipes.py, como la del resto de cajas.
# INPUTS: {"timer": "dict {mode, seconds|time|path, timeout_min}", "target": "Path del archivo (modo file)"}
# OUTPUTS: {"dict": "{waited_s} y, en modo file, {path}"}
# DEPENDENCIES: [asyncio, tools.recipes]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import asyncio
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable

from atlasgeo_ai.tools.recipes import TIMER_DEFAULT_MIN

TICK_S = 5.0            # cada cuanto revisa la cancelacion y avisa su avance


class TimerError(RuntimeError):
    """La espera no se cumplio (el mensaje va al usuario)."""


class TimerCancelled(RuntimeError):
    """El usuario cancelo la receta mientras la caja esperaba."""


def seconds_until(clock: str, now: datetime) -> float:
    """Segundos desde `now` hasta la proxima vez que el reloj local marque `clock` (HH:MM): hoy o, si ya paso, manana."""
    hour, minute = (int(part) for part in clock.split(":"))
    target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if target <= now:
        target += timedelta(days=1)
    return (target - now).total_seconds()


def clock_text(seconds: float) -> str:
    """Duracion legible: 45 s, 12 min 05 s, 2 h 03 min."""
    seconds = max(0, int(round(seconds)))
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours} h {minutes:02d} min"
    return f"{minutes} min {secs:02d} s" if minutes else f"{secs} s"


def _file_ready(path: Path, last_size: int | None) -> tuple[bool, int | None]:
    """Un archivo esta listo cuando existe y su tamano no cambio desde la revision anterior (ya no se escribe).
    Una carpeta (Geodatabase .gdb) esta lista apenas existe."""
    if path.is_dir():
        return True, None
    try:
        size = path.stat().st_size
    except OSError:
        return False, None
    return size == last_size, size


async def wait(timer: dict[str, Any], target: Path | None, cancelled: Callable[[], bool],
               progress: Callable[[str], None]) -> dict[str, Any]:
    """Espera segun `timer`. `target` es el archivo ya resuelto (modo file); `progress` recibe el texto del avance."""
    mode, started = timer["mode"], time.monotonic()
    if mode == "file":
        if target is None:
            raise TimerError("La caja Timer no tiene el archivo que debe esperar.")
        limit = float(timer.get("timeout_min", TIMER_DEFAULT_MIN)) * 60
        last_size: int | None = None
        while True:
            ready, last_size = _file_ready(target, last_size)
            if ready:
                return {"waited_s": round(time.monotonic() - started, 1), "path": str(target)}
            waited = time.monotonic() - started
            if waited >= limit:
                raise TimerError(f"El archivo '{target}' no apareció en {limit / 60:g} min.")
            if cancelled():
                raise TimerCancelled("cancelado por el usuario")
            progress(f"esperando el archivo {target.name} ({clock_text(waited)} de {clock_text(limit)})")
            await asyncio.sleep(TICK_S)
    total = float(timer["seconds"]) if mode == "duration" else seconds_until(timer["time"], datetime.now())
    label = f"hasta las {timer['time']}" if mode == "until" else clock_text(total)
    while (left := total - (time.monotonic() - started)) > 0:
        if cancelled():
            raise TimerCancelled("cancelado por el usuario")
        progress(f"esperando {label}: faltan {clock_text(left)}")
        await asyncio.sleep(min(TICK_S, left))
    return {"waited_s": round(time.monotonic() - started, 1)}
