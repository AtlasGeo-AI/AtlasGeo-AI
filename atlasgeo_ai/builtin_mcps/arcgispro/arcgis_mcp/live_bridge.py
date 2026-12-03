"""Cliente del puente en vivo con el add-in de ArcGIS Pro (addin/Module1.cs).

Protocolo por archivos en ``<perfil AtlasGeo>/arcgis/``: el add-in escribe ``heartbeats/<pid>.json`` (uno por sesion de Pro) cada ~1.5 s y consume
``queue/<id>.json``; deja la respuesta en ``results/<id>.json``. Sin sockets ni puertos: funciona aunque Pro y
AtlasGeo corran en procesos distintos y sobrevive a reinicios de cualquiera de los dos.
"""

from __future__ import annotations

import contextlib
import json
import os
import time
import uuid
from pathlib import Path
from typing import Any

HEARTBEAT_MAX_AGE_S = 8.0
RESULT_MAX_AGE_S = 3600.0      # results/ de peticiones que nadie recogio (timeout) se purgan pasado este tiempo
EXPIRY_MARGIN_S = 5.0          # holgura sobre la espera de Python antes de que el add-in descarte la peticion
ADDIN_WATCHDOG_MARGIN_S = 30.0  # el watchdog del add-in es SIEMPRE mayor que la espera de Python


def _profile_root() -> Path:
    """Raiz del perfil de AtlasGeo: ``atlasgeo_ai.paths.user_home()`` (misma regla ATLASGEO_HOME / ~/.atlasgeo que usa el
    add-in C#). El respaldo solo existe por si el MCP corre sin el paquete atlasgeo_ai en el PYTHONPATH."""
    try:
        from atlasgeo_ai.paths import user_home

        return user_home()
    except Exception:  # noqa: BLE001 - respaldo equivalente
        override = os.getenv("ATLASGEO_HOME", "").strip()
        return (Path(override).expanduser() if override else Path.home() / ".atlasgeo").resolve()


def bridge_dir() -> Path:
    return _profile_root() / "arcgis"


def _version_tuple(raw: Any) -> tuple[int, ...]:
    return tuple(int(p) for p in str(raw or "").split(".") if p.isdigit())


def expected_bridge_version() -> str:
    """Version minima esperada del add-in: ``bridge_version`` de addin/variants.json (fuente unica con build.py y arcgis_cmd)."""
    try:
        data = json.loads((Path(__file__).resolve().parents[1] / "addin" / "variants.json").read_text(encoding="utf-8"))
        return str(data.get("bridge_version") or "")
    except (OSError, ValueError):
        return ""


def is_outdated(reported: Any, expected: str | None = None) -> bool:
    """True si el add-in reporta una version menor que la esperada (o ninguna: era anterior al campo)."""
    want = _version_tuple(expected if expected is not None else expected_bridge_version())
    return bool(want) and _version_tuple(reported) < want


def sessions() -> list[dict[str, Any]]:
    """Sesiones de ArcGIS Pro con el add-in cargado y latido reciente (puede haber varias abiertas a la vez)."""
    found: list[dict[str, Any]] = []
    for f in (bridge_dir() / "heartbeats").glob("*.json"):
        beat = _read_beat(f)
        if beat is not None:
            found.append(beat)
    return sorted(found, key=lambda b: (b.get("project") is None, _num(b.get("started")), _num(b.get("pid"))))


def _num(value: Any) -> float:
    """Numero para ordenar: un latido corrupto (cadena, None...) no debe romper el sorted()."""
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _read_beat(f: Path) -> dict[str, Any] | None:
    """Latido vivo de un archivo, o None. Tolera escritura a medias (un reintento), JSON que no es objeto y campos raros."""
    for attempt in (0, 1):
        try:
            beat = json.loads(f.read_text(encoding="utf-8"))
        except ValueError:
            if attempt == 0:
                time.sleep(0.05)       # el add-in lo estaba reescribiendo en ese instante
                continue
            return None
        except OSError:
            return None
        if not isinstance(beat, dict):
            return None
        try:
            if time.time() - float(beat.get("time", 0)) <= HEARTBEAT_MAX_AGE_S:
                return beat
        except (TypeError, ValueError):
            pass
        return None
    return None


def heartbeat(pid: int | None = None) -> dict[str, Any] | None:
    """Sesion destino: la pedida por `pid` o, si no, la mas antigua con proyecto abierto (la que el usuario ya estaba
    usando; estable aunque se abran mas instancias). None si no hay ninguna viva."""
    live = sessions()
    if pid is not None:
        return next((b for b in live if b.get("pid") == pid), None)
    return live[0] if live else None


def purge_results(max_age: float = RESULT_MAX_AGE_S) -> int:
    """Borra results/ (y .tmp huerfanos de queue/) mas antiguos que `max_age`. Devuelve cuantos borro."""
    removed = 0
    cutoff = time.time() - max_age
    for folder, pattern in ((bridge_dir() / "results", "*.json"), (bridge_dir() / "queue", "*.tmp")):
        for f in folder.glob(pattern):
            try:
                if f.stat().st_mtime < cutoff:
                    f.unlink()
                    removed += 1
            except OSError:
                continue
    return removed


def _safe_id(request_id: Any) -> bool:
    """Un id de peticion es un nombre de archivo simple: nunca una ruta (``..\\x``, ``C:\\x``, ``a/b``)."""
    rid = str(request_id or "")
    return bool(rid) and rid == Path(rid).name and ".." not in rid and ":" not in rid and "\\" not in rid and "/" not in rid


def cancel(request_id: str) -> bool:
    """Cancela una peticion que sigue en queue/ (el add-in aun no la reclamo). True si la retiro.

    Si ya estaba `.processing` (en ejecucion) no se puede cancelar: devuelve False."""
    if not _safe_id(request_id):
        return False
    target = bridge_dir() / "queue" / f"{request_id}.json"
    try:
        target.unlink()
        return True
    except FileNotFoundError:
        return False
    except OSError:
        return False


def submit_action(action: str, payload: dict[str, Any], pid: int | None = None, ttl: float | None = None) -> str:
    """Encola una peticion generica ``{"action": ..., ...payload}`` para el add-in.

    El add-in (``Module1.HandleAsync``) despacha por ``action``: ``load_layers`` (compat, ver
    ``submit``), ``set_symbology``, ``set_raster_symbology``, ``set_labels``, ``save_project``, ``create_layout``, ``close_pro``.
    """
    folder = bridge_dir() / "queue"
    folder.mkdir(parents=True, exist_ok=True)
    request_id = f"{int(time.time() * 1000)}_{uuid.uuid4().hex[:6]}"
    body: dict[str, Any] = {"action": action, **payload}
    if pid is not None:
        body["pid"] = pid
    if ttl is not None:
        body["expires_at"] = round(time.time() + ttl + EXPIRY_MARGIN_S, 3)
        body["timeout_s"] = round(ttl + ADDIN_WATCHDOG_MARGIN_S, 1)
    with contextlib.suppress(Exception):
        purge_results()
    tmp = folder / f"{request_id}.tmp"
    tmp.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
    tmp.replace(folder / f"{request_id}.json")     # atomico: el add-in solo ve archivos completos
    return request_id


def submit(paths: list[str], map_name: str | None = None, layer_names: list[str] | None = None, zoom: bool = True,
           pid: int | None = None, ttl: float | None = None) -> str:
    return submit_action(
        "load_layers",
        {"paths": paths, "map": map_name, "layer_names": layer_names or [], "zoom": zoom},
        pid=pid,
        ttl=ttl,
    )


def wait_result(request_id: str, timeout: float = 30.0, poll: float = 0.4) -> dict[str, Any] | None:
    if not _safe_id(request_id):
        return None
    target = bridge_dir() / "results" / f"{request_id}.json"
    deadline = time.time() + timeout
    while True:
        if target.is_file():
            try:
                data = json.loads(target.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                data = None          # a medias o ilegible: se reintenta hasta el plazo
            if data is not None:
                with contextlib.suppress(OSError):
                    target.unlink(missing_ok=True)
                if not isinstance(data, dict):
                    return {"ok": False, "errors": [{"data": "", "error": "respuesta invalida del puente (no es un objeto JSON)"}]}
                return data
        if time.time() >= deadline:
            return None
        time.sleep(max(0.0, min(poll, deadline - time.time())))
