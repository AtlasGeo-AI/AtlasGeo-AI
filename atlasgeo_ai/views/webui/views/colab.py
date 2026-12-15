"""Vista Colab de la WebUI: Python en la maquina gratuita de Google Colab del usuario. Barra de la maquina en un
menu pequeño (CPU/GPU/TPU, conectar, interrumpir, reiniciar, desconectar) y un cuaderno como el de Colab:
celdas con su propio boton de ejecutar y sus salidas (texto, errores, graficos, tablas y mapas); lo que
ejecutan el LLM o un workflow entra como celda. Archivos de la maquina y cuadernos .ipynb (guardar, abrir,
abrir en Colab). La cuenta y los ajustes viven en Sistema > Configuracion (CONNECTION_CARD). Sin LLM."""

from __future__ import annotations

from typing import Any

from atlasgeo_ai.builtin_mcps.colab.engine.settings import DEFAULT_NOTEBOOK_NAME, DRIVE_FOLDER, WORKDIR
from atlasgeo_ai.views.webui import templates
from atlasgeo_ai.views.webui.registry import view

DRIVE_FOLDER_LABEL = "Mi unidad/" + "/".join(DRIVE_FOLDER)


@view("colab", "Colab", "gee", "Google Colab",
      "Python en tu máquina gratuita de Colab: análisis, estadística y modelos", order=46)
def render(state: dict[str, Any]) -> str:
    return templates.render_template(
        "views/colab.html",
        state=state,
        DEFAULT_NOTEBOOK_NAME=DEFAULT_NOTEBOOK_NAME,
        DRIVE_FOLDER_LABEL=DRIVE_FOLDER_LABEL,
        WORKDIR=WORKDIR,
    )