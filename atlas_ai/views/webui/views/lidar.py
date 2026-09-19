# ==============================================================================
# SCRIPT_ID: views_webui_lidar
# DESCRIPTION: Vista LiDAR de la WebUI: visor 3D ligero de la nube (muestra
#   submuestreada, coloreada por clase o altura) y barra de botones para
#   clasificar (suelo SMRF/PMF/CSF, ruido, vegetación) y generar productos (DTM,
#   DSM, CHM, densidad, info). Cada botón lanza un Job determinista (sin LLM) via
#   atlas_ai/tools/console.py (h_lidar_*); la lógica vive en
#   builtin_mcps/lidar/server.py. La interacción está en static/js/lidar3d.js.
# INPUTS: {"state": "dict"}
# OUTPUTS: {"str": "html del fragmento"}
# DEPENDENCIES: [views.webui.helpers, registry]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

import json
from typing import Any

from atlas_ai.builtin_mcps.lidar import pdal_cli
from atlas_ai.tools.lidar_files import scan_lidar_files
from atlas_ai.views.webui.helpers import esc
from atlas_ai.views.webui.registry import view

# (etiqueta, tipo de job, params, sufijo del archivo que produce, glifo)
_CLASSIFY = [
    ("Suelo", "lidar-classify-ground", {"pdal_method": "smrf"}, "_ground",
     '<path d="M3 17c4-6 7-2 10-5s5-3 8-1v9H3z"/>'),
    ("Suelo PMF", "lidar-classify-ground", {"pdal_method": "pmf"}, "_ground",
     '<path d="M3 17c4-4 7-1 10-4s5-2 8 0v8H3z"/><path d="M3 12h18" stroke-dasharray="2 3"/>'),
    ("Suelo CSF", "lidar-classify-ground", {"pdal_method": "csf"}, "_ground",
     '<path d="M3 18c4-5 7-1 10-4s5-3 8-1"/><path d="M3 8c4 3 7-1 10 2s5 1 8-1" stroke-dasharray="3 2"/>'),
    ("Ruido", "lidar-classify-noise", {}, "_sinruido",
     '<circle cx="6" cy="16" r="1.4"/><circle cx="12" cy="10" r="1.4"/><circle cx="18" cy="17" r="1.4"/><circle cx="15" cy="5" r="1.4"/><path d="M4 20h16"/>'),
    ("Vegetación", "lidar-classify-vegetation", {}, "_veg",
     '<path d="M12 21v-7M12 14c-4 0-6-3-6-7 4 0 6 3 6 7ZM12 12c3 0 5-2 5-5-3 0-5 2-5 5Z"/>'),
]
_PRODUCTS = [
    ("DTM", "lidar-generate-dem", {"surface": "dtm"}, "",
     '<path d="M3 18l5-7 4 4 4-8 5 11z"/>'),
    ("DSM", "lidar-generate-dem", {"surface": "dsm"}, "",
     '<path d="M3 18l3-5 2 2 3-7 3 8 2-3 3 5z"/>'),
    ("CHM", "lidar-chm", {}, "",
     '<path d="M12 21V9M12 9c-3 0-5-2-5-5 3 0 5 2 5 5ZM12 12c3 0 5-2 5-5-3 0-5 2-5 5Z"/><path d="M4 21h16"/>'),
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


def _file_options() -> str:
    files = scan_lidar_files()
    by_ws: dict[str, list[dict[str, Any]]] = {}
    for f in files:
        by_ws.setdefault(f["workspace"], []).append(f)
    return "".join(
        f"<optgroup label='{esc(ws)}'>"
        + "".join(f"<option value='{esc(f['path'])}'>{esc(f['name'])}</option>" for f in items)
        + "</optgroup>"
        for ws, items in by_ws.items()
    )


def _upload(state: dict[str, Any]) -> str:
    ws = state.get("workspaces") or []
    if not ws:
        return "<span class='sub'>Crea un workspace para subir nubes.</span>"
    active = state.get("active_workspace") or ""
    opts = "".join(
        f"<option value='{esc(w['name'])}'{' selected' if w['name'] == active else ''}>{esc(w['name'])}</option>"
        for w in ws
    )
    return (
        f"<select id='drop-workspace' class='lidar-ws' title='Workspace destino'>{opts}</select>"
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
    options = _file_options()
    return f"""
<div class="lidar-app">
  <div class="lidar-bar">
    <select id="lidar-select" class="lidar-file">
      <option value="">{'Elige una nube…' if options else 'Sin nubes: sube un .las/.laz'}</option>{options}
    </select>
    <input id="lidar-path" class="sync-path" type="hidden">
    <button type="button" class="btn" id="lidar-refresh" title="Actualizar lista">&#8635;</button>
    <button type="button" class="btn" data-pick-file="#lidar-path" data-pick-label="Elegir archivo LAS/LAZ"
            data-pick-filter="Nubes de puntos LAS/LAZ|*.las;*.laz|Todos los archivos|*.*">Examinar</button>
    {_upload(state)}
    <span class="lidar-grow"></span>
    <span id="lidar-meta" class="lidar-meta"></span>
  </div>
  <div class="lidar-main">
    <div class="lidar-stage" id="lidar-stage">
      <canvas id="lidar-canvas"></canvas>
      <div id="lidar-empty" class="lidar-empty">Elige o sube una nube de puntos</div>
      <div class="lidar-hud">
        <div class="seg" id="lidar-mode">
          <button type="button" data-mode="class" class="on">Clase</button>
          <button type="button" data-mode="height">Altura</button>
        </div>
        <button type="button" class="btn" id="lidar-orbit">Rotar</button>
        <button type="button" class="btn" id="lidar-top">Planta</button>
        <button type="button" class="btn" id="lidar-zx" title="Exageración vertical">Z×1</button>
      </div>
      <div id="lidar-legend" class="lidar-legend"></div>
    </div>
    <div class="lidar-tools">
      <div class="lidar-tools-head"><b>Clasificar</b>{pdal_chip}</div>
      <div class="lgrid">{''.join(_btn(i) for i in _CLASSIFY)}</div>
      <div class="lidar-tools-head"><b>Productos</b></div>
      <div class="lgrid">{''.join(_btn(i) for i in _PRODUCTS)}</div>
      <div class="lidar-tools-head"><b>Vista</b></div>
      <div class="lgrid">
        <button type="button" class="lbtn" id="lidar-keep" disabled>
          <svg viewBox="0 0 24 24" class="lglyph"><path d="M4 6h16l-6 7v6l-4-2v-4z"/></svg><span>Solo visibles</span></button>
      </div>
      <details class="lidar-more"><summary>Ajustes</summary>
        <div class="half-grid">
          <input id="lidar-res" placeholder="resolución m (1.0)">
          <input id="lidar-cell" placeholder="celda suelo m (1.0)">
        </div>
      </details>
      <details class="lidar-more"><summary>Recortar…</summary>
        <form data-kind="lidar-clip-points">
          <input type="hidden" name="path" class="sync-path">
          <input name="bbox" placeholder="minx,miny,maxx,maxy" required>
          <button class="primary wide">Recortar</button>
        </form>
      </details>
    </div>
  </div>
</div>
"""
