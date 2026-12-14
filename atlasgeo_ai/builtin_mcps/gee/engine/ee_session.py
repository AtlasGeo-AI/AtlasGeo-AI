"""Sesion de Earth Engine: inicializacion (con cache por credenciales) y token de acceso."""

from __future__ import annotations

import logging
from typing import Any

from atlasgeo_ai.tools import gee_auth

log = logging.getLogger(__name__)


_state: dict[str, Any] = {"ee": None, "key": None}


def _credentials_mtime() -> float | None:
    try:
        return gee_auth.credentials_path().stat().st_mtime
    except OSError:
        return None


def _get_ee() -> tuple[Any, str | None]:
    """Devuelve (modulo ee ya inicializado, None) o (None, mensaje accionable)."""
    st = gee_auth.status()
    key = (st.get("project"), _credentials_mtime())
    if _state["ee"] is not None and _state.get("key") == key:
        return _state["ee"], None       # misma sesion; si cambian proyecto o credenciales se reinicializa
    ee, err = gee_auth.initialize_ee(st)
    _state["ee"], _state["key"] = (ee, key) if ee is not None else (None, None)
    return ee, err


def _access_token(ee: Any) -> str:
    """Token de acceso vigente de la sesion de Google ya iniciada (para el cliente JS de Node)."""
    creds = getattr(ee.data, "_credentials", None)
    if creds is None:
        creds = ee.data.get_persistent_credentials()
    if not getattr(creds, "valid", False):
        from google.auth.transport.requests import Request  # type: ignore

        creds.refresh(Request())
    return str(creds.token or "")
