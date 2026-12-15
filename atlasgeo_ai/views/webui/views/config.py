"""Vista «Configuración» (grupo Sistema): UN solo sitio para configurar cada servicio, una sección por cosa.
Antes estas tarjetas estaban repartidas por las pestañas de cada funcion (Supabase, Earth Engine, Sistema).
Aqui solo se REUBICAN: las tarjetas son las mismas, con los mismos IDs, formularios (`data-kind`) y botones
(`data-job`), asi que cada una sigue funcionando igual. Sin LLM."""

from __future__ import annotations

from typing import Any

from atlasgeo_ai.views.webui import templates
from atlasgeo_ai.views.webui.registry import view


def _bridge_status(program: str) -> dict[str, Any]:
    """Obtiene el estado de un puente de escritorio."""
    try:
        if program == "arcgis":
            from atlasgeo_ai.builtin_mcps.arcgispro import bridge_setup as arcgis_bridge
            st = arcgis_bridge.status()
            return {"present": bool(st.get("pro_version")), "installed": bool(st.get("addin_installed")),
                    "current": not st.get("bridge_outdated"), "alive": bool(st.get("bridge_alive")),
                    "version": st.get("pro_version")}
        elif program == "envi":
            from atlasgeo_ai.builtin_mcps.envi import bridge_setup as envi_bridge
            st = envi_bridge.status()
            if st.get("ok") is False:
                return {"present": False}
            return {"present": True, "installed": bool(st.get("extension_installed")), "current": bool(st.get("extension_current")),
                    "alive": bool(st.get("bridge_alive")), "version": st.get("envi_version")}
        elif program == "metashape":
            from atlasgeo_ai.builtin_mcps.metashape import bridge_setup as metashape_bridge
            st = metashape_bridge.status()
            if st.get("ok") is False:
                return {"present": False}
            return {"present": True, "installed": bool(st.get("bridge_installed")), "current": bool(st.get("bridge_current")),
                    "alive": bool(st.get("bridge_alive")), "version": st.get("metashape_version")}
    except (ImportError, AttributeError, RuntimeError):
        return {"present": False}
    return {"present": False}


@view("config", "Configuración", "system", "Configuración",
      "Cuentas, tokens y plugins de cada servicio, en un solo sitio", order=72)
def render(state: dict[str, Any]) -> str:
    bridges = {
        "arcgis": _bridge_status("arcgis"),
        "envi": _bridge_status("envi"),
        "metashape": _bridge_status("metashape"),
    }
    return templates.render_template("views/config.html", state=state, bridges=bridges)