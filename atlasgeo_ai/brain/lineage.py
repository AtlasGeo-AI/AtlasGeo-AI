# ==============================================================================
# SCRIPT_ID: brain_lineage
# DESCRIPTION: Linaje de cada ejecucion (REGLA 3.1): que se ejecuto, con que fuentes y parametros, cuanto tardo y como
#   termino. Es bitacora, no conocimiento: va a un registro JSONL en ~/.atlasgeo/logs/ y no al grafo (una tool usada
#   cien veces no llena el cerebro de nodos). Lo que se aprende de una ejecucion (error, leccion) si va al cerebro.
# INPUTS: {"name": "str tarea o referencia", "status": "str ok|error|en_progreso", "...": "fuentes, parametros, error"}
# OUTPUTS: {"jsonl": "logs/lineage.jsonl (rota a lineage.1.jsonl al pasar MAX_BYTES)"}
# DEPENDENCIES: [atlasgeo_ai.paths, tools.config_store]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import contextlib
import json
import time
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from atlasgeo_ai.core.logs import redact
from atlasgeo_ai.paths import logs_dir
from atlasgeo_ai.tools.config_store import file_lock

LINEAGE_FILE = "lineage.jsonl"
ROTATED_FILE = "lineage.1.jsonl"
MAX_BYTES = 5 * 1024 * 1024          # al pasarlo, el registro actual pasa a ser el anterior (se guardan dos)
SCRIPT_CHARS = 4000                  # la consulta o script exacto, acotado


def path() -> Path:
    return logs_dir() / LINEAGE_FILE


def record(name: str, status: str, *, server: str = "", summary: str = "", sources: Iterable[str] = (),
           params: dict[str, Any] | None = None, script: str | None = None, duration_s: float | None = None,
           error: str | None = None) -> None:
    """Agrega la ejecucion al registro de linaje. Nunca rompe a quien lo llama: es solo bitacora."""
    entry = {"at": time.strftime("%Y-%m-%dT%H:%M:%S"), "name": name, "server": server, "status": status,
             "summary": summary, "sources": list(sources), "params": params or {},
             "duration_s": round(duration_s, 2) if duration_s is not None else None,
             "error": error, "script": (script or "")[:SCRIPT_CHARS] or None}
    entry = redact(entry)   # el linaje guarda parametros y SQL: sin contraseñas ni tokens
    line = json.dumps({k: v for k, v in entry.items() if v not in (None, "", [], {})}, ensure_ascii=False,
                      default=str)
    with contextlib.suppress(OSError):
        target = path()
        target.parent.mkdir(parents=True, exist_ok=True)
        with file_lock(target):
            if target.is_file() and target.stat().st_size > MAX_BYTES:
                target.replace(target.with_name(ROTATED_FILE))
            with target.open("a", encoding="utf-8") as fh:
                fh.write(line + "\n")


def recent(limit: int = 50) -> list[dict[str, Any]]:
    """Las ultimas ejecuciones registradas (la mas nueva al final)."""
    try:
        lines = path().read_text(encoding="utf-8").splitlines()[-limit:]
    except OSError:
        return []
    out = []
    for line in lines:
        with contextlib.suppress(ValueError):
            out.append(json.loads(line))
    return out
