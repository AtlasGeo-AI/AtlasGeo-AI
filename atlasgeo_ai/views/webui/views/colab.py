# ==============================================================================
# SCRIPT_ID: views_webui_colab
# DESCRIPTION: Vista Colab de la WebUI: Python en la maquina gratuita de Google Colab del usuario. Barra de la maquina
#   (CPU/GPU/TPU que la cuenta puede usar, conectar, detener, apagado automatico), editor Python, salidas como en Colab
#   (texto, errores, graficos, tablas y mapas) de lo que ejecuta el usuario, el LLM o un workflow, archivos de la
#   maquina y cuadernos .ipynb (guardar, abrir, abrir en Colab). La cuenta y los ajustes viven en Sistema > Configuracion (CONNECTION_CARD). Sin LLM.
# INPUTS: {"state": "dict"}
# OUTPUTS: {"str": "html del fragmento"}
# DEPENDENCIES: [views.webui.registry]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

from typing import Any

from atlasgeo_ai.views.webui.registry import view

CSS = """
<style>
#view .hidden{display:none !important}
.cb-bar{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
.cb-bar .sp{flex:1}
.cb-chip{display:inline-flex;align-items:center;gap:6px;padding:4px 10px;border:1px solid var(--line,#30363d);
  border-radius:999px;font-size:12px;color:var(--muted)}
.cb-chip i{width:8px;height:8px;border-radius:50%;background:var(--muted,#8b949e)}
.cb-chip.on i{background:var(--ok,#3fb950)}
.cb-chip.busy i{background:var(--warn,#d29922)}
.cb-grid{display:grid;grid-template-columns:minmax(0,1fr) 280px;gap:14px;margin-top:14px}
@media (max-width:1100px){.cb-grid{grid-template-columns:1fr}}
.cb-actions{display:flex;gap:6px;flex-wrap:wrap;margin-bottom:8px}
.cb-actions .sp{flex:1}
.cb-editor{width:100%;min-height:220px;font-family:var(--mono,monospace);font-size:13px}
.cb-cells{display:flex;flex-direction:column;gap:10px;margin-top:14px}
.cb-cell{border:1px solid var(--line,#30363d);border-radius:10px;padding:10px 12px}
.cb-cell.running{border-color:var(--warn,#d29922)}
.cb-cell.error,.cb-cell.failed{border-color:var(--err,#f85149)}
.cb-head{display:flex;align-items:center;gap:8px;font-size:12px;color:var(--muted)}
.cb-head .sp{flex:1}
.cb-src{padding:1px 8px;border-radius:999px;border:1px solid var(--line,#30363d);font-weight:600}
.cb-src.llm{color:var(--accent,#58a6ff);border-color:var(--accent,#58a6ff)}
.cb-src.workflow{color:var(--ok,#3fb950);border-color:var(--ok,#3fb950)}
.cb-code{margin:8px 0 0;max-height:160px;overflow:auto;font-size:12px;opacity:.85;white-space:pre-wrap}
.cb-out{margin-top:8px;display:flex;flex-direction:column;gap:8px}
.cb-out pre{margin:0;white-space:pre-wrap;word-break:break-word;font-size:12.5px;max-height:420px;overflow:auto}
.cb-out pre.stderr{color:var(--warn,#d29922)}
.cb-out pre.err{color:var(--err,#f85149)}
.cb-out img{max-width:100%;background:#fff;border-radius:6px}
.cb-out iframe{width:100%;height:460px;border:1px solid var(--line,#30363d);border-radius:6px;background:#fff}
.cb-files{display:flex;flex-direction:column;gap:4px;max-height:360px;overflow:auto;font-size:12.5px}
.cb-file{display:flex;align-items:center;gap:6px}
.cb-file span{flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.cb-file button{padding:0 6px}
.cb-side label{display:block;font-size:12px;color:var(--muted);margin-top:10px}
.cb-side select,.cb-side input{width:100%}
#colab-config-card h4{margin:16px 0 6px;font-size:13px}
#colab-config-card .row{display:flex;gap:8px;flex-wrap:wrap;align-items:center}
</style>
"""

# Cuenta, proyecto de cuota y ajustes: van en Sistema > Configuracion, junto a los demas servicios.
CONNECTION_CARD = """
<div class="card" id="colab-config-card">
  <h4>Cuenta de Google</h4>
  <p class="sub">Inicia sesión con la cuenta dueña de tu proyecto de Google Cloud (la de Earth Engine). La cuenta gratuita
     basta. Es un inicio de sesión distinto al de Earth Engine: Google no deja que un mismo acceso sirva para los dos.</p>
  <div class="row">
    <button class="btn" id="colab-login">Conectar con Google</button>
    <button class="btn sm" id="colab-relogin" title="Cambiar de cuenta">Cambiar de cuenta</button>
    <button class="btn sm" id="colab-logout">Cerrar sesión</button>
  </div>
  <div id="colab-cfg-status" class="sub" style="margin-top:8px">Consultando estado…</div>
  <h4>Proyecto de Google Cloud</h4>
  <p class="sub">Google cobra el uso de la API de Colab a este proyecto (sin costo en la cuenta gratuita). Vacío = el de
     Earth Engine. Necesita las APIs de Colab y Drive habilitadas.</p>
  <div class="row">
    <input id="colab-project" placeholder="el de Earth Engine" style="flex:1;min-width:220px">
    <button class="btn" id="colab-project-save">Guardar</button>
    <button class="btn sm" id="colab-enable-api" title="Habilita las APIs de Colab y Drive en el proyecto">Habilitar APIs</button>
  </div>
  <div id="colab-api-status" class="sub" style="margin-top:6px"></div>
  <h4>Máquina</h4>
  <div class="row">
    <label class="sub">Apagar tras <input id="colab-idle" type="number" min="5" max="720" style="width:80px"> min sin uso</label>
    <label class="sub"><input type="checkbox" id="colab-llm-acc"> Permitir que el LLM use GPU/TPU (gasta más cuota)</label>
    <button class="btn sm" id="colab-machine-save">Guardar</button>
  </div>
</div>
"""

BODY = """
<div id="colab-root">
<div class="card">
  <div class="cb-bar">
    <span class="cb-chip" id="colab-chip"><i></i><span id="colab-chip-text">Consultando…</span></span>
    <select id="colab-acc" title="Máquina que la cuenta puede usar"><option value="CPU">CPU</option></select>
    <button class="btn sm primary" id="colab-connect">Conectar</button>
    <button class="btn sm" id="colab-stop" title="Apaga y borra la máquina (deja de gastar cuota)">Detener</button>
    <span class="sub" id="colab-idle-info"></span>
    <span class="sp"></span>
    <button class="btn sm ghost" data-goto="config" title="Sistema › Configuración › Google Colab">⚙ Cuenta y ajustes</button>
  </div>
  <div id="colab-problem" class="sub hidden" style="margin-top:8px"></div>
</div>

<div class="cb-grid">
  <div>
    <div class="card" style="margin:0">
      <div class="cb-actions">
        <button class="btn sm primary" id="colab-run" title="Ejecuta el código en la máquina (Ctrl+Enter)">▶ Ejecutar</button>
        <button class="btn sm" id="colab-interrupt" title="Detiene la ejecución en curso; las variables se conservan">■ Interrumpir</button>
        <button class="btn sm" id="colab-restart" title="Reinicia el kernel: se pierden todas las variables">↻ Reiniciar</button>
        <span class="sp"></span>
        <label class="btn sm" title="Lleva al editor las celdas de código de un cuaderno de tu equipo">Abrir .ipynb
          <input type="file" id="colab-nb-open" accept=".ipynb" hidden></label>
        <button class="btn sm" id="colab-nb-save" title="Guarda las ejecuciones visibles como cuaderno en notebooks/ del workspace elegido">Guardar .ipynb</button>
        <button class="btn sm" id="colab-nb-drive" title="Sube las ejecuciones visibles a tu Drive como cuaderno y lo abre en Colab">Abrir en Colab</button>
        <button class="btn sm" id="colab-clear-view" title="Oculta las salidas anteriores (no las borra)">Limpiar vista</button>
      </div>
      <textarea id="colab-code" class="cb-editor" spellcheck="false"
        placeholder="Python en tu máquina de Colab: geopandas, rasterio, pysal, scikit-learn, torch, ee (Earth Engine ya inicializado)…"></textarea>
    </div>
    <div class="cb-cells" id="colab-cells"><div class="empty">Aquí salen las ejecuciones: las tuyas, las del LLM y las de los workflows.</div></div>
  </div>
  <div class="card cb-side" style="margin:0">
    <div class="cb-bar"><b>Archivos de la máquina</b><span class="sp"></span>
      <button class="btn sm" id="colab-files-refresh" title="Actualizar">↻</button></div>
    <div class="sub" style="margin:4px 0 8px"><code>/content/atlasgeo</code></div>
    <div id="colab-files" class="cb-files"><div class="empty">Conecta una máquina.</div></div>
    <label>Subir desde tu equipo<input type="file" id="colab-upload"></label>
    <label>Workspace (bajar a outputs/colab, cuadernos a notebooks)<select id="colab-ws"><option value="">Elige un workspace</option></select></label>
    <label>Nombre del cuaderno<input id="colab-nb-name" placeholder="colab"></label>
  </div>
</div>
</div>
"""


@view("colab", "Colab", "gee", "Google Colab",
      "Python en tu máquina gratuita de Colab: análisis, estadística y modelos", order=46)
def render(state: dict[str, Any]) -> str:
    return CSS + BODY
