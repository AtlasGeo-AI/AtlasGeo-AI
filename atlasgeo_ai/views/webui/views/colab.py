# ==============================================================================
# SCRIPT_ID: views_webui_colab
# DESCRIPTION: Vista Colab de la WebUI: Python en la maquina gratuita de Google Colab del usuario. Barra de la maquina
#   en un menu pequeño (CPU/GPU/TPU, conectar, interrumpir, reiniciar, desconectar) y un cuaderno como el de Colab:
#   celdas con su propio boton de ejecutar y sus salidas (texto, errores, graficos, tablas y mapas); lo que ejecutan el
#   LLM o un workflow entra como celda. Archivos de la maquina y cuadernos .ipynb (guardar, abrir, abrir en Colab).
#   La cuenta y los ajustes viven en Sistema > Configuracion (CONNECTION_CARD). Sin LLM.
# INPUTS: {"state": "dict"}
# OUTPUTS: {"str": "html del fragmento"}
# DEPENDENCIES: [views.webui.registry]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

from typing import Any

from atlasgeo_ai.builtin_mcps.colab.engine.settings import DEFAULT_NOTEBOOK_NAME
from atlasgeo_ai.views.webui.registry import view

CSS = """
<style>
#view .hidden{display:none !important}
.cb-top{display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:12px}
.cb-top .sp{flex:1}
.cb-menu{position:relative}
.cb-chip{display:inline-flex;align-items:center;gap:6px;padding:4px 10px;border:1px solid var(--line,#30363d);
  border-radius:999px;font-size:12px;color:var(--muted);background:var(--card);cursor:pointer}
.cb-chip i{width:8px;height:8px;border-radius:50%;background:var(--muted,#8b949e)}
.cb-chip.on i{background:var(--ok,#3fb950)}
.cb-chip.busy i{background:var(--warn,#d29922)}
.cb-drop{position:absolute;top:calc(100% + 6px);right:0;z-index:20;width:260px;padding:10px;border:1px solid var(--line);
  border-radius:10px;background:var(--card);box-shadow:0 8px 24px rgba(0,0,0,.18);display:flex;flex-direction:column;gap:8px}
.cb-drop .row{display:flex;gap:6px;align-items:center}
.cb-drop .row>*{flex:1}
.cb-drop hr{border:0;border-top:1px solid var(--line);margin:2px 0;width:100%}
.cb-drop .item{text-align:left;background:none;border:0;padding:4px 2px;color:inherit;cursor:pointer;font-size:13px}
.cb-drop .item:hover{color:var(--accent,#58a6ff)}
.cb-drop .item:disabled{opacity:.45;cursor:default}
.cb-grid{display:grid;grid-template-columns:minmax(0,1fr) 260px;gap:14px;align-items:start}
@media (max-width:1100px){.cb-grid{grid-template-columns:1fr}}
.cb-nb{display:flex;flex-direction:column;gap:10px}
.cb-cell{display:grid;grid-template-columns:38px minmax(0,1fr);gap:6px;padding:6px 8px 6px 2px;border:1px solid transparent;
  border-radius:8px}
.cb-cell:hover,.cb-cell:focus-within{border-color:var(--line,#30363d)}
.cb-gut{display:flex;flex-direction:column;align-items:center;gap:4px;padding-top:4px}
.cb-play{width:28px;height:28px;border-radius:50%;border:1px solid var(--line);background:var(--card);cursor:pointer;
  display:grid;place-items:center;font-size:11px;color:var(--ink)}
.cb-play:hover{border-color:var(--accent,#58a6ff);color:var(--accent,#58a6ff)}
.cb-cell.running .cb-play{border-color:var(--warn,#d29922);color:var(--warn,#d29922)}
.cb-n{font:11px ui-monospace,Consolas,monospace;color:var(--muted)}
.cb-tools{display:flex;align-items:center;gap:6px;font-size:11px;color:var(--muted);min-height:18px}
.cb-tools .sp{flex:1}
.cb-tools button{background:none;border:0;color:var(--muted);cursor:pointer;padding:0 3px;font-size:13px;visibility:hidden}
.cb-cell:hover .cb-tools button,.cb-cell:focus-within .cb-tools button{visibility:visible}
.cb-tools button:hover{color:var(--ink)}
.cb-src{padding:1px 7px;border-radius:999px;border:1px solid var(--line,#30363d);font-weight:600}
.cb-src.llm{color:var(--accent,#58a6ff);border-color:var(--accent,#58a6ff)}
.cb-src.workflow{color:var(--ok,#3fb950);border-color:var(--ok,#3fb950)}
.cb-ed{font:13px/19px ui-monospace,Consolas,monospace}
.cb-out{display:flex;flex-direction:column;gap:6px;margin-top:6px}
.cb-out:empty{display:none}
.cb-out pre{margin:0;white-space:pre-wrap;word-break:break-word;font:12.5px/1.45 ui-monospace,Consolas,monospace;
  max-height:420px;overflow:auto}
.cb-out pre.stderr{color:var(--warn,#d29922)}
.cb-out pre.err{color:var(--err,#f85149)}
.cb-out img{max-width:100%;background:#fff;border-radius:6px;align-self:flex-start}
.cb-out iframe{width:100%;height:460px;border:1px solid var(--line,#30363d);border-radius:6px;background:#fff}
.cb-add{display:flex;gap:8px;justify-content:center}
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

BODY = f"""
<div id="colab-root">
<div class="cb-top">
  <button class="btn sm" id="colab-add" title="Agrega una celda de código al final">＋ Código</button>
  <button class="btn sm" id="colab-run-all" title="Ejecuta todas las celdas en orden">▶▶ Ejecutar todo</button>
  <span class="sp"></span>
  <label class="btn sm ghost" title="Agrega al cuaderno las celdas de código de un .ipynb de tu equipo">Abrir .ipynb
    <input type="file" id="colab-nb-open" accept=".ipynb" hidden></label>
  <button class="btn sm ghost" id="colab-nb-save" title="Guarda el cuaderno (código y salidas) en notebooks/ del workspace elegido">Guardar .ipynb</button>
  <button class="btn sm ghost" id="colab-nb-drive" title="Sube el cuaderno a tu Drive y lo abre en Colab">Abrir en Colab</button>
  <button class="btn sm ghost" id="colab-clear" title="Empieza un cuaderno vacío (el historial y el kernel no se tocan)">Vaciar</button>
  <div class="cb-menu">
    <button class="cb-chip" id="colab-chip" title="Máquina de Colab"><i></i><span id="colab-chip-text">…</span> ▾</button>
    <div class="cb-drop hidden" id="colab-drop">
      <div class="sub" id="colab-drop-info"></div>
      <div class="row"><select id="colab-acc" title="Máquina que tu cuenta puede usar"><option value="CPU">CPU</option></select>
        <button class="btn sm primary" id="colab-connect">Conectar</button></div>
      <button class="item" id="colab-interrupt">■ Interrumpir ejecución</button>
      <button class="item" id="colab-restart">↻ Reiniciar kernel (borra las variables)</button>
      <button class="item" id="colab-stop">⏻ Desconectar y borrar la máquina</button>
      <hr>
      <button class="item" data-goto="config">⚙ Cuenta y ajustes</button>
    </div>
  </div>
</div>
<div id="colab-problem" class="sub hidden" style="margin:-4px 0 10px"></div>

<div class="cb-grid">
  <div>
    <div class="cb-nb" id="colab-nb"></div>
    <div class="cb-add" style="margin-top:10px"><button class="btn sm ghost" id="colab-add-bottom">＋ Código</button></div>
  </div>
  <div class="card cb-side" style="margin:0">
    <div class="cb-top" style="margin:0"><b>Archivos</b><span class="sp"></span>
      <button class="btn sm" id="colab-files-refresh" title="Actualizar">↻</button></div>
    <div class="sub" style="margin:4px 0 8px"><code>/content/atlasgeo</code></div>
    <div id="colab-files" class="cb-files"><div class="empty">Conecta una máquina.</div></div>
    <label>Subir desde tu equipo<input type="file" id="colab-upload"></label>
    <label>Workspace (bajar a outputs/colab, cuadernos a notebooks)<select id="colab-ws"><option value="">Elige un workspace</option></select></label>
    <label>Nombre del cuaderno<input id="colab-nb-name" placeholder="{DEFAULT_NOTEBOOK_NAME}"></label>
  </div>
</div>
</div>
"""


@view("colab", "Colab", "gee", "Google Colab",
      "Python en tu máquina gratuita de Colab: análisis, estadística y modelos", order=46)
def render(state: dict[str, Any]) -> str:
    return CSS + BODY
