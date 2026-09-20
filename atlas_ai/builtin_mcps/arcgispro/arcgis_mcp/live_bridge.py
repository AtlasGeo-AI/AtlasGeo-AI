"""Cliente del puente en vivo con el add-in de ArcGIS Pro (addin/Module1.cs).

Protocolo por archivos en ``<perfil Atlas>/arcgis/``: el add-in escribe ``heartbeats/<pid>.json`` (uno por sesion de Pro) cada ~1.5 s y consume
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


def sessions() -> list[dict[str, Any]]:
    """Sesiones de ArcGIS Pro con el add-in cargado y latido reciente (puede haber varias abiertas a la vez)."""
    found: list[dict[str, Any]] = []
    for f in (bridge_dir() / "heartbeats").glob("*.json"):
        try:
            beat = json.loads(f.read_text(encoding="utf-8"))
            if time.time() - float(beat.get("time", 0)) <= HEARTBEAT_MAX_AGE_S:
                found.append(beat)
        except (OSError, ValueError):
            continue
    return sorted(found, key=lambda b: (b.get("project") is None, b.get("started", 0), b.get("pid", 0)))


def heartbeat(pid: int | None = None) -> dict[str, Any] | None:
    """Sesion destino: la pedida por `pid` o, si no, la mas antigua con proyecto abierto (la que el usuario ya estaba
    usando; estable aunque se abran mas instancias). None si no hay ninguna viva."""
    live = sessions()
    if pid is not None:
        return next((b for b in live if b.get("pid") == pid), None)
    return live[0] if live else None


def alive(pid: int | None = None) -> bool:
    return heartbeat(pid) is not None


def submit_action(action: str, payload: dict[str, Any], pid: int | None = None) -> str:
    """Encola una peticion generica ``{"action": ..., ...payload}`` para el add-in.

    El add-in (``Module1.HandleAsync``) despacha por ``action``: ``load_layers`` (compat, ver
    ``submit``), ``set_symbology``, ``set_labels``, ``save_project``, ``create_layout``, ``close_pro``.
    """
    folder = bridge_dir() / "queue"
    folder.mkdir(parents=True, exist_ok=True)
    request_id = f"{int(time.time() * 1000)}_{uuid.uuid4().hex[:6]}"
    body: dict[str, Any] = {"action": action, **payload}
    if pid is not None:
        body["pid"] = pid
    tmp = folder / f"{request_id}.tmp"
    tmp.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
    tmp.replace(folder / f"{request_id}.json")     # atomico: el add-in solo ve archivos completos
    return request_id


def submit(paths: list[str], map_name: str | None = None, layer_names: list[str] | None = None, zoom: bool = True,
           pid: int | None = None) -> str:
    return submit_action(
        "load_layers",
        {"paths": paths, "map": map_name, "layer_names": layer_names or [], "zoom": zoom},
        pid=pid,
    )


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
