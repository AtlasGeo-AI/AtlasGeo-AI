"""Protocolo del buzon entre AtlasGeo y el puente de Metashape (lo importan ambos lados: unica fuente).

<bridge_dir>/bridge.json   anuncio {"bridge_version", "owner", "pid", "started"}
<bridge_dir>/heartbeat      se reescribe mientras el puente atiende (o reporta progreso)
<bridge_dir>/box/<id>.req.json  pedido; `gui_*` se atiende antes que `req_*`
<bridge_dir>/box/<id>.run       el puente lo tomo (ya no se puede cancelar sin job_dir)
<bridge_dir>/box/<id>.out.json  respuesta
<bridge_dir>/box/<id>.cancel    AtlasGeo abandono el pedido (timeout): si aun no empezo, se descarta
"""

from __future__ import annotations

import os
from pathlib import Path

ENV_BRIDGE_DIR = "ATLASGEO_METASHAPE_BRIDGE_DIR"
ENV_OWNER = "ATLASGEO_METASHAPE_OWNER"          # "atlasgeo" si lo abrio AtlasGeo
ENV_HEADLESS = "ATLASGEO_METASHAPE_HEADLESS"    # "1" en los procesos headless: el puente no arranca ahi
OWNER_ATLASGEO = "atlasgeo"
OWNER_USER = "usuario"

ANNOUNCE = "bridge.json"
HEARTBEAT = "heartbeat"
BOX = "box"
REQ_SUFFIX = ".req.json"
OUT_SUFFIX = ".out.json"
RUN_SUFFIX = ".run"
CANCEL_SUFFIX = ".cancel"
GUI_PREFIX = "gui_"
HEARTBEAT_EVERY_S = 2.0


def default_bridge_dir() -> Path:
    forced = os.environ.get(ENV_BRIDGE_DIR, "").strip()
    if forced:
        return Path(forced)
    home = os.environ.get("ATLASGEO_HOME", "").strip()
    return (Path(home) if home else Path.home() / ".atlasgeo") / "metashape_bridge"
