# ==============================================================================
# SCRIPT_ID: views_webui_config
# DESCRIPTION: Vista «Configuración» (grupo Sistema): UN solo sitio para configurar cada servicio, una sección por
#   cosa. Antes estas tarjetas estaban repartidas por las pestañas de cada funcion (Supabase, Earth Engine,
#   Sistema). Aqui solo se REUBICAN: las tarjetas son las mismas, con los mismos IDs, formularios (`data-kind`) y botones
#   (`data-job`), asi que cada una sigue funcionando igual. Sin LLM.
# INPUTS: {"state": "dict"}
# OUTPUTS: {"str": "html del fragmento"}
# DEPENDENCIES: [views.webui.registry, views.gee, views.colab, views.supabase, views.system]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

from typing import Any

from atlasgeo_ai.views.webui.helpers import esc
from atlasgeo_ai.views.webui.registry import view
from atlasgeo_ai.views.webui.views import colab as _colab
from atlasgeo_ai.views.webui.views import gee as _gee
from atlasgeo_ai.views.webui.views import supabase as _sb
from atlasgeo_ai.views.webui.views import system as _system

_CSS = """
<style>
.cfg-page{display:grid;gap:26px}
.cfg-chips{display:flex;gap:8px;flex-wrap:wrap;align-items:center}
.cfg-chips .lbl{font-size:12px;color:var(--muted);margin-right:4px}
.cfg-sec{display:grid;gap:12px;scroll-margin-top:16px}
.cfg-head{display:flex;flex-direction:column;gap:2px;padding-bottom:8px;border-bottom:1px solid var(--line)}
.cfg-head h2{margin:0;font-size:17px}
.cfg-head .sub{margin:0}
.cfg-sec .card{margin:0}
</style>
"""


def _section(key: str, title: str, sub: str, body: str) -> str:
    return (f'<section class="cfg-sec" id="cfg-{key}"><div class="cfg-head"><h2>{esc(title)}</h2>'
            f'<p class="sub">{esc(sub)}</p></div>{body}</section>')


@view("config", "Configuración", "system", "Configuración",
      "Cuentas, tokens y plugins de cada servicio, en un solo sitio", order=72)
def render(state: dict[str, Any]) -> str:
    sections = [
        ("supabase", "Supabase", "Token del MCP para que el LLM use las herramientas supabase_*. La conexión a la base está en Datos.",
         _sb.mcp_card()),
        ("gee", "Google Earth Engine", "Cuenta de Google, proyecto, cliente JavaScript y repositorio del Code Editor.",
         _gee.CONNECTION_CARD),
        ("colab", "Google Colab", "Cuenta de Google, proyecto de cuota y apagado automatico de la maquina de Colab.",
         _colab.CONNECTION_CARD),
        ("desktop", "QGIS, ArcGIS Pro, ENVI y Metashape", "Plugins y puentes que conectan tus programas de escritorio con el gateway.",
         _system.desktop_card()),
        ("clients", "Clientes LLM", "Cómo se instala AtlasGeo y en qué clientes LLM está disponible.",
         _system.install_card()),
        ("notes", "Notas y Obsidian", "Importar tus apuntes al cerebro de aprendizaje y, opcionalmente, conectar Obsidian.",
         _system.integrations_card(state)),
    ]
    chips = "".join(f'<button type="button" class="ghost sm" data-cfg-go="cfg-{k}">{esc(t)}</button>' for k, t, _s, _b in sections)
    body = "".join(_section(k, t, s, b) for k, t, s, b in sections)
    return (_CSS + _sb.CSS + _gee.CONNECTION_CSS + _colab.CSS
            + f'<div class="cfg-page"><div class="cfg-chips"><span class="lbl">Ir a:</span>{chips}</div>{body}</div>'
            + _sb.guides())
