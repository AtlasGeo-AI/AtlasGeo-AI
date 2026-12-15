"""Vista GEE de la WebUI: conectar con Google Earth Engine (la primera vez abre la pagina de inicio de sesion de
Google), elegir el area de interes dibujandola en un mapa o eligiendo un archivo del workspace, asset propio y
codigo JavaScript editable (se guarda; no se ejecuta en AtlasGeo). El calculo lo pide el LLM por texto. Sin
LLM."""

from __future__ import annotations

from typing import Any

from atlasgeo_ai.views.webui import templates
from atlasgeo_ai.views.webui.registry import view


@view(
    "gee",
    "Google Earth Engine",
    "sensors",
    "Procesar en Google Earth Engine",
    "Dibuja tu area, deja tu asset activo y pidele el calculo al LLM; guarda y edita el codigo",
    order=46,
)
def render(state: dict[str, Any]) -> str:
    return templates.render_template("views/gee.html", state=state)