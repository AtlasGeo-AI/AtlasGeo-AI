"""Lectura y escritura atomica de JSON (el servidor y Metashape leen los archivos del otro mientras se escriben)."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any


_REPLACE_TRIES = 40
_REPLACE_WAIT_S = 0.05


def write_json(path: Path, data: Any) -> None:
    """Escribe a un temporal y lo renombra. En Windows el renombrado falla (Acceso denegado) si el otro lado esta
    leyendo el archivo justo en ese instante: se reintenta unos milisegundos."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, default=str), encoding="utf-8")
    for attempt in range(_REPLACE_TRIES):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if attempt == _REPLACE_TRIES - 1:
                raise
            time.sleep(_REPLACE_WAIT_S)


def read_text(path: Path) -> str:
    """Texto del archivo. En Windows abrirlo falla (Acceso denegado) si el otro lado lo esta reemplazando justo en ese
    instante: se reintenta unos milisegundos. Lanza OSError si falta o sigue bloqueado."""
    for _ in range(_REPLACE_TRIES - 1):
        try:
            return Path(path).read_text(encoding="utf-8")
        except PermissionError:
            time.sleep(_REPLACE_WAIT_S)
    return Path(path).read_text(encoding="utf-8")


def read_json(path: Path) -> Any:
    """Contenido del JSON o None si falta o esta corrupto."""
    try:
        return json.loads(read_text(path))
    except (OSError, ValueError):
        return None
