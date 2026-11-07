"""Sesion de Earth Engine: inicializacion (con cache por credenciales) y token de acceso."""

from __future__ import annotations

from typing import Any

from atlasgeo_ai.builtin_mcps.gee.engine.logger import log
from atlasgeo_ai.builtin_mcps.gee.engine.settings import API_DEADLINE_MS
from atlasgeo_ai.tools import gee_auth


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
        return (
            _state["ee"],
            None,
        )  # misma sesion; si cambian proyecto o credenciales se reinicializa
    if not st["installed"]:
        return (
            None,
            'Falta earthengine-api. Instalalo: uv pip install "earthengine-api>=1.0".',
        )
    if not st["logged_in"]:
        return (
            None,
            "No has iniciado sesion con Google. Usa el boton «Conectar con Google» de la WebUI (pestaña GEE) o `atlasgeo gee login`.",
        )
    if not st["project"]:
        return (
            None,
            "Falta el ID de tu proyecto de Google Cloud: `atlasgeo gee project <id>` (o en la WebUI).",
        )
    try:
        import ee  # type: ignore

        ee.Initialize(project=st["project"])
        try:
            ee.data.setDeadline(
                API_DEADLINE_MS
            )  # sin esto una llamada colgada bloquea el hilo para siempre
        except Exception as exc:  # noqa: BLE001 - versiones sin setDeadline
            log.warning(f"[gee] no se pudo fijar el deadline: {exc}")
    except Exception as exc:  # noqa: BLE001
        _state["ee"], _state["key"] = None, None
        return None, "No se pudo inicializar Earth Engine: " + gee_auth._explain(
            str(exc)
        )
    _state["ee"], _state["key"] = ee, key
    return ee, None


def _access_token(ee: Any) -> str:
    """Token de acceso vigente de la sesion de Google ya iniciada (para el cliente JS de Node)."""
    creds = getattr(ee.data, "_credentials", None)
    if creds is None:
        creds = ee.data.get_persistent_credentials()
    if not getattr(creds, "valid", False):
        from google.auth.transport.requests import Request  # type: ignore

        creds.refresh(Request())
    return str(creds.token or "")
