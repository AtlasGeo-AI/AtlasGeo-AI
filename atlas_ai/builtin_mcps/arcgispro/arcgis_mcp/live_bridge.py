"""Cliente del puente en vivo con el add-in de ArcGIS Pro (addin/Module1.cs).

Protocolo por archivos en ``<perfil Atlas>/arcgis/``: el add-in escribe ``heartbeat.json`` cada ~1.5 s y consume
``queue/<id>.json``; deja la respuesta en ``results/<id>.json``. Sin sockets ni puertos: funciona aunque Pro y
Atlas corran en procesos distintos y sobrevive a reinicios de cualquiera de los dos.
"""

from __future__ import annotations

import json
import os
import time
import uuid
from pathlib import Path
from typing import Any

HEARTBEAT_MAX_AGE_S = 8.0


def bridge_dir() -> Path:
    override = os.getenv("ATLAS_AI_HOME", "").strip()
    root = Path(override).expanduser() if override else Path.home() / ".atlasai"
    return root / "arcgis"


def heartbeat() -> dict[str, Any] | None:
    """Ultimo latido del add-in si es reciente (Pro abierto con el puente cargado); si no, None."""
    try:
        beat = json.loads((bridge_dir() / "heartbeat.json").read_text(encoding="utf-8"))
        if time.time() - float(beat.get("time", 0)) <= HEARTBEAT_MAX_AGE_S:
            return beat
    except (OSError, ValueError):
        pass
    return None


def alive() -> bool:
    return heartbeat() is not None


def submit(paths: list[str], map_name: str | None = None, layer_names: list[str] | None = None, zoom: bool = True) -> str:
    folder = bridge_dir() / "queue"
    folder.mkdir(parents=True, exist_ok=True)
    request_id = f"{int(time.time() * 1000)}_{uuid.uuid4().hex[:6]}"
    payload = {"paths": paths, "map": map_name, "layer_names": layer_names or [], "zoom": zoom}
    tmp = folder / f"{request_id}.tmp"
    tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    tmp.replace(folder / f"{request_id}.json")     # atomico: el add-in solo ve archivos completos
    return request_id


def wait_result(request_id: str, timeout: float = 30.0, poll: float = 0.4) -> dict[str, Any] | None:
    target = bridge_dir() / "results" / f"{request_id}.json"
    deadline = time.time() + timeout
    while time.time() < deadline:
        if target.is_file():
            try:
                data = json.loads(target.read_text(encoding="utf-8"))
                target.unlink(missing_ok=True)
                return data
            except (OSError, ValueError):
                pass
        time.sleep(poll)
    return None
