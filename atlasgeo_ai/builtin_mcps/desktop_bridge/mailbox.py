"""Buzon de archivos de un puente de escritorio.

El programa (extension de ENVI, script de Metashape) escribe su anuncio (`bridge.json`) al conectarse y renueva el
`heartbeat` cada pocos segundos. AtlasGeo deja cada pedido en `box/` y espera su resultado en el mismo sitio.
"""

from __future__ import annotations

import contextlib
import json
import time
from pathlib import Path
from typing import Any

ANNOUNCE = "bridge.json"
HEARTBEAT = "heartbeat"
BOX = "box"
OUT_SUFFIX = ".out"
CANCEL_SUFFIX = ".cancel"


def read_state(bridge_dir: Path, fresh_s: float, keys: tuple[str, ...]) -> dict[str, Any]:
    """{"state": "alive" | "stale" | "none", "age_s", <keys del anuncio>} segun el anuncio y la edad del latido.

    alive = latido mas nuevo que `fresh_s`; stale = hay anuncio pero el latido es viejo (programa ocupado o cerrado)."""
    try:
        info = json.loads((bridge_dir / ANNOUNCE).read_text(encoding="utf-8", errors="replace"))
    except (OSError, ValueError):
        return {"state": "none"}
    if not isinstance(info, dict):
        return {"state": "none"}
    try:
        age = max(0.0, time.time() - (bridge_dir / HEARTBEAT).stat().st_mtime)
    except OSError:
        age = float("inf")
    out: dict[str, Any] = {"state": "alive" if age < fresh_s else "stale",
                           "age_s": round(age, 1) if age != float("inf") else None}
    out.update({key: info[key] for key in keys if info.get(key) is not None})
    return out


def clear_announce(bridge_dir: Path) -> None:
    """Olvida el anuncio de una sesion que ya no existe (programa cerrado o matado)."""
    for name in (ANNOUNCE, HEARTBEAT):
        with contextlib.suppress(OSError):
            (bridge_dir / name).unlink()


def sweep(box: Path, out_suffix: str = OUT_SUFFIX) -> None:
    """Borra el resultado y la marca de los pedidos abandonados por timeout que el programa termino despues."""
    for cancel in box.glob("*" + CANCEL_SUFFIX):
        out = cancel.with_name(cancel.name[: -len(CANCEL_SUFFIX)] + out_suffix)
        if out.is_file():
            out.unlink(missing_ok=True)
            cancel.unlink(missing_ok=True)
