"""Lectura de JSON por HTTP para los catalogos publicos (STAC de Earth Engine, Planetary Computer)."""

from __future__ import annotations

import json
import urllib.request
from typing import Any


def get_json(url: str, *, timeout: float) -> Any:
    """GET de `url` y su cuerpo como JSON. Las URL las arma AtlasGeo (catalogos fijos), nunca el LLM."""
    with urllib.request.urlopen(url, timeout=timeout) as resp:  # URL fija de un catalogo publico
        return json.loads(resp.read().decode("utf-8"))
