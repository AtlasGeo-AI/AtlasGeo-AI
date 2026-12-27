"""Vista LiDAR de la WebUI: visor 3D ligero de la nube (muestra submuestreada, coloreada por clase o altura) y
barra de botones para clasificar (ML, ruido, vegetación; el suelo va por el flujo calibrado) y generar
productos (MDT, DSM, CHM, vegetación; densidad e info en Avanzado). Cada botón lanza un Job determinista (sin
LLM) via atlasgeo_ai/views/webui/jobs/handlers_lidar.py (h_lidar_*); la lógica vive en los subpaquetes de builtin_mcps/lidar/.
La interacción está en static/js/lidar3d.js."""

from __future__ import annotations

import importlib.util
import json
from typing import Any

from atlasgeo_ai.builtin_mcps.lidar.core import pdal_cli
from atlasgeo_ai.tools.lidar_files import scan_lidar_files
from atlasgeo_ai.views.webui import templates
from atlasgeo_ai.views.webui.helpers import esc
from atlasgeo_ai.views.webui.registry import view

# (etiqueta, tipo de job, params, sufijo del archivo que produce, glifo)
# save=1: el resultado se guarda DIRECTAMENTE en el workspace (nombre único, nunca sobrescribe), no en la carpeta
# temporal del sistema; antes de procesar se comprueba que haya espacio en disco.
# Clasificación de toda la nube sin zonas (Avanzado). El suelo se clasifica en el paso «Método» (Calibrado o ML).
_CLASSIFY = [
    ("ML auto", "lidar-classify-ml", {"save": "1"}, "_ml",
     '<circle cx="6" cy="7" r="2"/><circle cx="6" cy="17" r="2"/><circle cx="14" cy="12" r="2"/><circle cx="20" cy="12" r="1.4"/><path d="M8 7l4 4M8 17l4-4M16 12h2.6"/>'),
    ("Ruido", "lidar-classify-noise", {"save": "1"}, "_sinruido",
     '<circle cx="6" cy="16" r="1.4"/><circle cx="12" cy="10" r="1.4"/><circle cx="18" cy="17" r="1.4"/><circle cx="15" cy="5" r="1.4"/><path d="M4 20h16"/>'),
]
# Productos: se generan de la nube YA clasificada (por Calibrado o por ML), sea cual sea el método. save=1: se guardan
# DIRECTAMENTE en el workspace (nombre único), sin pasar por la vista previa; si la nube clasificada aún está en la vista
# previa, el visor la guarda antes en el workspace.
_PRODUCTS = [
    ("MDT", "lidar-generate-dem", {"surface": "dtm", "save": "1"}, "_dtm",
     '<path d="M3 18l5-7 4 4 4-8 5 11z"/>'),
    ("DSM", "lidar-generate-dem", {"surface": "dsm", "save": "1"}, "_dsm",
     '<path d="M3 18l3-5 2 2 3-7 3 8 2-3 3 5z"/>'),
    ("CHM", "lidar-chm", {"save": "1"}, "_chm",
     '<path d="M12 21V9M12 9c-3 0-5-2-5-5 3 0 5 2 5 5ZM12 12c3 0 5-2 5-5-3 0-5 2-5 5Z"/><path d="M4 21h16"/>'),
    ("Vegetación", "lidar-classify-vegetation", {"save": "1"}, "_veg",
     '<path d="M12 21v-7M12 14c-4 0-6-3-6-7 4 0 6 3 6 7ZM12 12c3 0 5-2 5-5-3 0-5 2-5 5Z"/>'),
]
_TOOLS = [
    ("Densidad", "lidar-point-density", {}, "",
     '<rect x="4" y="4" width="16" height="16" rx="2"/><path d="M4 12h16M12 4v16"/>'),
    ("Info", "lidar-info", {}, "",
     '<circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 7.5v.1"/>'),
]


def _btn(item: tuple[str, str, dict[str, str], str, str]) -> str:
    label, kind, params, suffix, glyph = item
    attrs = f"data-params='{esc(json.dumps(params))}'"
    return (
        f"<button type='button' class='lbtn' data-lidar-job='{kind}' data-suffix='{suffix}' {attrs} disabled>"
        f"<svg viewBox='0 0 24 24' class='lglyph'>{glyph}</svg><span>{esc(label)}</span></button>"
    )


def _active_names(state: dict[str, Any]) -> list[str]:
    """Workspaces ACTIVOS (los unicos con los que se trabaja en esta vista)."""
    known = {w["name"] for w in (state.get("workspaces") or [])}
    return [n for n in (state.get("active_workspaces") or []) if n in known]


def _selected_ws(state: dict[str, Any], active: list[str]) -> str:
    cur = state.get("active_workspace") or ""
    return cur if cur in active else (active[0] if active else "")


def _file_options(workspace: str) -> str:
    """Nubes del workspace elegido (y solo de ese)."""
    if not workspace:
        return ""
    return "".join(
        f"<option value='{esc(f['path'])}'>{esc(f['name'])}</option>"
        for f in scan_lidar_files(workspace)
    )


def _ws_select(active: list[str], selected: str) -> str:
    if not active:
        return ("<span class='sub'>Ningún workspace activo: actívalo en <b>Trabajo → Workspaces</b> "
                "para ver y subir nubes.</span>")
    opts = "".join(
        f"<option value='{esc(n)}'{' selected' if n == selected else ''}>{esc(n)}</option>" for n in active
    )
    return (
        "<label class='sub' for='drop-workspace'>Workspace</label>"
        f"<select id='drop-workspace' class='lidar-ws' title='Workspace activo con el que trabajas'>{opts}</select>"
    )


def _upload(active: list[str]) -> str:
    if not active:
        return ""
    return (
        "<button type='button' class='btn' id='lidar-upload-btn'>Subir LAS/LAZ</button>"
        "<input type='file' id='lidar-upload-input' accept='.las,.laz' multiple hidden>"
        "<div id='upload-body' hidden></div><div class='upload-progress hidden' id='upload-bar'><div class='bar'></div></div>"
    )


@view("lidar", "LiDAR", "sensors", "LiDAR", "Nubes de puntos LAS/LAZ", order=47)
def render(state: dict[str, Any]) -> str:
    exe = pdal_cli.find_pdal_exe()
    pdal_chip = (
        f"<span class='lchip ok' title='{esc(exe)}'>{esc(pdal_cli.pdal_version(exe))}</span>"
        if exe else "<span class='lchip' title='Sin PDAL: se usa laspy'>laspy</span>"
    )
    active = _active_names(state)
    selected = _selected_ws(state, active)
    options = _file_options(selected)
    empty_msg = ("Activa un workspace para empezar" if not active
                 else ("Elige una nube…" if options else "Sin nubes en este workspace: sube un .las/.laz"))
    missing = "" if importlib.util.find_spec("laspy") else (
        "<div class='lidar-missing'>LiDAR es un extra y no está instalado: ejecuta "
        "<code>uv tool install --force 'atlasgeo-ai[lidar]'</code> y reinicia AtlasGeo.</div>"
    )

    product_buttons = "".join(_btn(i) for i in _PRODUCTS)
    classify_buttons = "".join(_btn(i) for i in _CLASSIFY)
    tool_buttons = "".join(_btn(i) for i in _TOOLS)

    return templates.render_template(
        "views/lidar.html",
        state=state,
        missing=missing,
        ws_select=_ws_select(active, selected),
        options=options,
        empty=empty_msg,
        upload_html=_upload(active),
        pdal_chip=pdal_chip,
        product_buttons=product_buttons,
        classify_buttons=classify_buttons,
        tool_buttons=tool_buttons,
    )