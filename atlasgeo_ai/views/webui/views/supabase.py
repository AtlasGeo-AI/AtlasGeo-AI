"""Piezas de Supabase (ya no hay pestaña propia). (1) La tarjeta del TOKEN del MCP (a traves de AtlasGeo, o
pegando el JSON para tu cliente LLM) vive en Sistema > Configuración; (2) la CONEXION a la base y la tarjeta
para migrar viven en Datos > Bases de datos > Remoto; (3) las guias emergentes se incluyen donde se usan. Los
IDs (sm-*, mc-*, sb-*) son los mismos de siempre: el JS los engancha dentro de #view. Los secretos se guardan
solo en el perfil local y el LLM nunca los ve. Sin LLM."""

from __future__ import annotations

from typing import Any

from atlasgeo_ai.views.webui import templates
from atlasgeo_ai.views.webui.helpers import esc


def mcp_card() -> str:
    """Tarjeta del token del MCP de Supabase (Sistema > Configuración). IDs sm-*/mc-* como siempre."""
    return templates.render_template("views/supabase.html", state={}, _partial="mcp_card")


def migrate_card(state: dict[str, Any]) -> str:
    """Tarjeta «Migrar»: origen = archivos locales + servidores; destino = servidores, GeoPackage registrado o uno nuevo
    (en cualquier carpeta: una base de datos no tiene que vivir dentro de un workspace)."""
    pgs = state.get("postgis_conns") or []
    sdbs = state.get("spatial_dbs") or []

    def opt(name: Any, kind: str, extra: str = "", label: Any = None) -> str:
        return f'<option value="{esc(name)}" data-kind="{kind}"{extra}>{esc(label if label is not None else name)}</option>'

    src = ""
    if sdbs:
        src += '<optgroup label="Archivos locales">' + "".join(opt(d.get("name"), "archivo") for d in sdbs) + "</optgroup>"
    if pgs:
        src += '<optgroup label="Servidores PostGIS">' + "".join(opt(p.get("name"), "servidor") for p in pgs) + "</optgroup>"
    dst = ""
    if pgs:
        dst += '<optgroup label="Servidores PostGIS">' + "".join(opt(p.get("name"), "servidor") for p in pgs) + "</optgroup>"
    gpkgs = [d for d in sdbs if str(d.get("path") or "").lower().endswith(".gpkg")]
    dst += ('<optgroup label="GeoPackage (archivo)">'
            + "".join(opt(d.get("name"), "gpkg", f' data-path="{esc(d.get("path"))}"') for d in gpkgs)
            + opt("__new_gpkg__", "nuevo", "", "+ Nuevo GeoPackage…") + "</optgroup>")

    return templates.render_template(
        "views/supabase.html",
        state=state,
        _partial="migrate_card",
        src_options=src or '<option value="">(sin bases registradas)</option>',
        dst_options=dst,
    )


def guides() -> str:
    return templates.render_template("views/supabase.html", state={}, _partial="guides")