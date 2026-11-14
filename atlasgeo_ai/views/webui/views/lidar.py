# ==============================================================================
# SCRIPT_ID: views_webui_lidar
# DESCRIPTION: Vista LiDAR de la WebUI: visor 3D ligero de la nube (muestra
#   submuestreada, coloreada por clase o altura) y barra de botones para
#   clasificar (ML, ruido, vegetación; el suelo va por el flujo calibrado) y generar productos (MDT,
#   DSM, CHM, vegetación; densidad e info en Avanzado). Cada botón lanza un Job determinista (sin LLM) via
#   atlasgeo_ai/tools/console.py (h_lidar_*); la lógica vive en
#   los subpaquetes de builtin_mcps/lidar/. La interacción está en static/js/lidar3d.js.
# INPUTS: {"state": "dict"}
# OUTPUTS: {"str": "html del fragmento"}
# DEPENDENCIES: [views.webui.helpers, registry]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

import importlib.util
import json
from typing import Any

from atlasgeo_ai.builtin_mcps.lidar.core import pdal_cli
from atlasgeo_ai.tools.lidar_files import scan_lidar_files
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
    empty = ("Activa un workspace para empezar" if not active
             else ("Elige una nube…" if options else "Sin nubes en este workspace: sube un .las/.laz"))
    missing = "" if importlib.util.find_spec("laspy") else (
        "<div class='lidar-missing'>LiDAR es un extra y no está instalado: ejecuta "
        "<code>atlasgeo install extras lidar</code> y reinicia AtlasGeo.</div>")
    return f"""
<div class="lidar-app">
  {missing}
  <div class="lidar-bar">
    {_ws_select(active, selected)}
    <select id="lidar-select" class="lidar-file">
      <option value="">{empty}</option>{options}
    </select>
    <input id="lidar-path" class="sync-path" type="hidden">
    <button type="button" class="btn" id="lidar-refresh" title="Actualizar lista">&#8635;</button>
    <button type="button" class="btn" data-pick-file="#lidar-path" data-pick-label="Elegir archivo LAS/LAZ"
            data-pick-filter="Nubes de puntos LAS/LAZ|*.las;*.laz|Todos los archivos|*.*">Examinar</button>
    {_upload(active)}
    <span class="lidar-grow"></span>
    <span id="lidar-meta" class="lidar-meta"></span>
  </div>
  <div class="lidar-main">
    <div class="lidar-stage" id="lidar-stage">
      <canvas id="lidar-canvas"></canvas>
      <div id="lidar-stagebar" class="lidar-stagebar" hidden>
        <span class="lidar-stagetag">Vista previa · sin guardar</span>
        <button type="button" class="btn primary" id="lidar-commit">Guardar en el workspace</button>
        <button type="button" class="btn" id="lidar-download">Descargar</button>
        <button type="button" class="btn" id="lidar-discard">Descartar</button>
      </div>
      <div id="lidar-empty" class="lidar-empty">Elige o sube una nube de puntos</div>
      <div class="lidar-hud">
        <div class="seg" id="lidar-mode">
          <button type="button" data-mode="class" class="on">Clase</button>
          <button type="button" data-mode="height">Altura</button>
        </div>
        <button type="button" class="btn" id="lidar-orbit">Rotar</button>
        <button type="button" class="btn" id="lidar-top">Planta</button>
        <button type="button" class="btn" id="lidar-orient" title="Reencuadra la nube y pone el norte arriba (o doble clic en el visor)">Orientar</button>
        <button type="button" class="btn" id="lidar-zx" title="Exageración vertical">Z×1</button>
        <div class="seg" id="lidar-products" hidden></div>
        <button type="button" class="btn" id="lidar-result-toggle" hidden title="Alterna entre la nube original y el resultado clasificado">Resultado</button>
        <button type="button" class="btn" id="lidar-zones-toggle" title="Nubes grandes: dibuja rectángulos y procésalos uno a uno">Zonas</button>
      </div>
      <div id="lidar-zbar" class="lidar-zbar" hidden title="Altitud (colores de la vista «Altura»)">
        <div class="lidar-zbar-ramp"></div><div class="lidar-zbar-ticks" id="lidar-zbar-ticks"></div>
      </div>
      <div id="lidar-legend" class="lidar-legend"></div>
    </div>
    <div class="lidar-tools">
      <div class="lidar-tools-head"><b>Flujo por zonas</b>{pdal_chip}</div>

      <div class="lstep"><span>1</span> Zonas <span class="lchip" id="lidar-zone-count">0</span></div>
      <div class="zempty">Dibújalas con «Zonas» en el visor, o divide la nube automáticamente. Arrástralas para moverlas (se pegan solas a las vecinas).</div>
      <div class="lidar-zone-actions">
        <input id="lidar-zone-size" placeholder="tamaño m (auto)" title="Lado de cada zona en metros; vacío = unas 30 zonas">
        <button type="button" class="btn" id="lidar-zone-grid" title="Cubre la nube con una cuadrícula de zonas (solo donde hay puntos)">Dividir en zonas</button>
        <button type="button" class="btn" id="lidar-zone-all" title="Marcar / desmarcar todas">Marcar todas</button>
        <button type="button" class="btn" id="lidar-zone-clear">Limpiar</button>
      </div>
      <div id="lidar-zone-list" class="lidar-zones"></div>
      <div id="lidar-zone-msg" class="zempty" hidden></div>

      <div class="lstep"><span>2</span> Método</div>
      <div class="seg" id="lidar-method">
        <button type="button" data-method="cal" class="on" title="Filtro de suelo calibrado en una zona de muestra">Calibrado</button>
        <button type="button" data-method="ml" title="Clasifica suelo, edificios y vegetación con un modelo que aprende de la propia nube">Machine Learning</button>
      </div>

      <div data-method-panel="cal">
        <div class="zempty">Marca UNA zona representativa (≈200×200 m) y calibra el filtro de suelo. Sin puntos de control: prueba varias configuraciones y elige la de menor error. Clasifica el suelo de cada zona; los productos (MDT, DSM…) se generan después, en el paso 4.</div>
        <div class="lidar-zone-actions">
          <button type="button" class="btn" id="lidar-auto-cal" title="Prueba varias configuraciones del filtro de suelo en la zona marcada y elige la de menor error (validación cruzada)">Calibrar en zona</button>
        </div>
        <div id="lidar-auto-report" class="zempty" hidden></div>
        <div class="lopt">
          <label title="Desmarcado (recomendado): la nube se adelgaza (rápido, poca RAM) conservando el punto más bajo y el más alto de cada celda. Marcado: se clasifican TODOS los puntos de cada zona (lento; en zonas muy densas puede agotar la RAM)"><input type="checkbox" id="lidar-opt-full"> Nube completa (lento)</label>
        </div>
        <div class="lopt">
          <label title="Después del suelo clasifica el resto según el estándar ASPRS: ruido bajo el terreno (7), edificios (6: techos lisos, planos y de un solo retorno a más de 2.5 m), vegetación baja/media/alta (3/4/5: de 0.3 a 2 m, de 2 a 5 m y más de 5 m sobre el suelo) y lo demás sin clasificar (1). Edificios es una aproximación geométrica: revísala"><input type="checkbox" id="lidar-opt-complete" checked> Completar clases (vegetación, edificios, ruido)</label>
        </div>
      </div>

      <div data-method-panel="ml" hidden>
        <div class="lstep-sub"><b>A · Clasificar con un modelo</b></div>
        <div class="zempty">Clasifica suelo, edificios y vegetación en las zonas marcadas (paso 3). Elige un modelo ya entrenado: se aplica sin reentrenar (rápido y consistente). «Auto» no usa modelo guardado: entrena uno nuevo en cada zona, es más lento y no deja nada guardado; úsalo solo si aún no tienes un modelo.</div>
        <select id="lidar-model" title="Modelo a aplicar">
          <option value="auto">Auto (sin modelo: entrena en cada zona, no se guarda)</option>
        </select>
        <select id="lidar-device" title="Dónde entrenar/predecir">
          <option value="auto">Dispositivo: auto (GPU si funciona, si no CPU)</option>
          <option value="gpu">GPU (si falla o falta VRAM, usa la CPU)</option>
          <option value="cpu">Solo CPU / RAM del equipo</option>
        </select>
        <div id="lidar-device-note" class="zempty"></div>
        <div class="lstep-sub" id="lidar-ml-box"><b>B · Entrenar un modelo nuevo</b></div>
        <div class="zempty">Marca nubes que YA vengan clasificadas (p. ej. la oficial o una que corregiste). El modelo aprende de sus etiquetas. Usa siempre el MISMO nombre: si ya existe, las nubes nuevas se le AÑADEN y el modelo crece; no hace falta elegir entre versiones.</div>
        <div id="lidar-train-files" class="lidar-zones"></div>
        <input id="lidar-model-name" list="lidar-model-names" value="mi_modelo" placeholder="nombre del modelo">
        <datalist id="lidar-model-names"></datalist>
        <div id="lidar-model-info" class="zempty"></div>
        <label class="lopt" title="Descarta lo que el modelo ya aprendió y entrena solo con las nubes marcadas"><input type="checkbox" id="lidar-train-replace"> Empezar de cero (reemplaza el modelo)</label>
        <button type="button" class="btn wide" id="lidar-train" disabled
                title="Entrena (o añade al modelo) con las nubes marcadas">Entrenar con las marcadas</button>
      </div>

      <div class="lstep"><span>3</span> Clasificar</div>
      <div class="lidar-zone-actions">
        <button type="button" class="btn primary" id="lidar-zone-run" disabled title="Clasifica las zonas marcadas con el método elegido, una tras otra. Se ve en «Resultado» mientras avanza">Procesar marcadas</button>
        <button type="button" class="btn" id="lidar-zone-pending" disabled title="Clasifica con el método elegido las zonas que aún no están hechas">Procesar pendientes</button>
        <button type="button" class="btn danger" id="lidar-zone-stop" hidden>Detener</button>
        <button type="button" class="btn" id="lidar-zone-reset" title="Descarta el resultado en vista previa (nube y productos) y deja las zonas como pendientes">Reiniciar resultado</button>
      </div>

      <div class="lstep"><span>4</span> Productos</div>
      <div class="zempty">Se generan de la nube ya clasificada, con Calibrado o con Machine Learning, y se guardan directamente en el workspace (si la nube clasificada aún no está guardada, se guarda antes). Necesitan el suelo clasificado (clase 2). Elige la resolución antes de generar: más grande (p. ej. 2–5 m) es mucho más rápido; más pequeña (0.5 m) da más detalle y tarda más.</div>
      <div class="lopt"><input id="lidar-prod-res" placeholder="resolución del producto m (1.0)" title="Tamaño de celda del MDT/DSM/CHM. Menor = más detalle y más lento"></div>
      <div class="lopt">
        <label title="Donde había edificios u otros objetos el MDT queda con mesetas y escalones. Solo en zonas bajas (no en cerros ni pies de cerro). Se detectan esos huecos y se rellenan interpolando desde el terreno vecino (plano si los vecinos son planos, rampa pareja si un lado está más alto) y se corrigen solo los puntos anómalos del borde. El resto del MDT no se toca"><input type="checkbox" id="lidar-prod-clean" checked> Alisar huellas de edificios (MDT)</label>
        <input id="lidar-clean-slope" placeholder="pendiente máx. ° (8)" title="Solo se corrige donde el terreno de alrededor tiene menos pendiente que esto (zonas bajas). Los cerros y sus pies quedan intactos. Bájalo (p. ej. 5) si aún se toca un pie de cerro; súbelo si no se corrigen casas en una ladera suave">
      </div>
      <div class="lopt">
        <label title="Donde no hay puntos de suelo (vegetación densa, edificios, agua) la malla une puntos lejanos con triángulos PLANOS: quedan facetas que estropean el relieve y las curvas de nivel. Marcado: esos huecos se rellenan con una superficie suave que continúa la pendiente del terreno medido, y lo que queda fuera de la cobertura del vuelo queda sin dato. El terreno medido no cambia"><input type="checkbox" id="lidar-prod-fill" checked> Rellenar huecos sin suelo (suave)</label>
      </div>
      <div class="lopt">
        <label title="Por defecto el producto se calcula con TODA la nube a la vez (resultado más fiel). Por teselas lee y calcula de a una: usa mucho menos RAM, útil si el equipo se satura o se congela, pero pueden aparecer diferencias mínimas en los bordes entre teselas"><input type="checkbox" id="lidar-prod-tiled"> Generar por teselas (poca RAM)</label>
        <input id="lidar-tile-size" placeholder="tamaño de tesela m (500)" title="Lado de cada tesela en metros. Más pequeña = menos RAM, más teselas y más bordes">
      </div>
      <div class="zempty">Por defecto se procesa toda la nube a la vez. «Por teselas» sirve si tu equipo tiene poca RAM; puede dejar diferencias mínimas en los bordes de las teselas.</div>
      <div class="lgrid">{''.join(_btn(i) for i in _PRODUCTS)}</div>

      <details class="lidar-more"><summary>Avanzado</summary>
        <div class="lidar-tools-head"><b>Clasificar toda la nube (sin zonas)</b></div>
        <div class="lgrid">{''.join(_btn(i) for i in _CLASSIFY)}</div>
        <div class="lidar-tools-head"><b>Diagnóstico</b></div>
        <div class="lgrid">{''.join(_btn(i) for i in _TOOLS)}</div>
        <div class="lidar-zone-actions">
          <button type="button" class="btn" id="lidar-auto-run" title="MDT automático de TODA la nube sin dibujar zonas (teselas internas). El MDT se guarda en el workspace; no guarda la nube clasificada">MDT de toda la nube</button>
        </div>
        <div class="lidar-tools-head"><b>Vista</b></div>
        <div class="lgrid">
          <button type="button" class="lbtn" id="lidar-keep" disabled>
            <svg viewBox="0 0 24 24" class="lglyph"><path d="M4 6h16l-6 7v6l-4-2v-4z"/></svg><span>Solo visibles</span></button>
        </div>
        <input id="lidar-cell" placeholder="celda suelo m (1.0)">
        <details class="lidar-more"><summary>Recortar…</summary>
          <form data-kind="lidar-clip-points">
            <input type="hidden" name="path" class="sync-path">
            <input name="bbox" placeholder="minx,miny,maxx,maxy" required>
            <button class="primary wide">Recortar</button>
          </form>
        </details>
      </details>
    </div>
  </div>
</div>
"""
