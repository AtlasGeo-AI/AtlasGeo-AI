"""Vista Colab de la WebUI: Python en la maquina gratuita de Google Colab del usuario. Barra de la maquina en un
menu pequeño (CPU/GPU/TPU, conectar, interrumpir, reiniciar, desconectar) y un cuaderno como el de Colab:
celdas con su propio boton de ejecutar y sus salidas (texto, errores, graficos, tablas y mapas); lo que
ejecutan el LLM o un workflow entra como celda. Archivos de la maquina y cuadernos .ipynb (guardar, abrir,
abrir en Colab). La cuenta y los ajustes viven en Sistema > Configuracion (CONNECTION_CARD). Sin LLM."""

from __future__ import annotations

from typing import Any

from atlasgeo_ai.builtin_mcps.colab.engine.settings import DEFAULT_NOTEBOOK_NAME, DRIVE_FOLDER, WORKDIR
from atlasgeo_ai.views.webui.registry import view

DRIVE_FOLDER_LABEL = "Mi unidad/" + "/".join(DRIVE_FOLDER)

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
    <label class="sub" title="Al apagarla a mano, por inactividad o al cerrar el panel web"><input type="checkbox" id="colab-drive-auto">
      Guardar la carpeta de trabajo en Drive antes de apagar la máquina</label>
    <label class="sub" title="Capas con distinto CRS en una misma operación, capas sin CRS, áreas o distancias en grados y geometrías inválidas"><input type="checkbox" id="colab-geo-checks">
      Avisos geoespaciales al terminar cada celda</label>
    <button class="btn sm" id="colab-machine-save">Guardar</button>
  </div>
</div>
"""

BODY = f"""
<div id="colab-root">
<div class="cb-top">
  <button class="btn sm" id="colab-add" title="Agrega una celda de código al final">＋ Código</button>
  <button class="btn sm" id="colab-add-text" title="Agrega una celda de texto (Markdown) al final">＋ Texto</button>
  <button class="btn sm" id="colab-run-all" title="Ejecuta todas las celdas en orden">▶▶ Ejecutar todo</button>
  <button class="btn sm" id="colab-layer-send" title="Trae una capa de tus bases (también PostGIS y Supabase), de un workspace o de la biblioteca global como variable">＋ Capa</button>
  <button class="btn sm ghost" id="colab-layers" title="Capas del kernel: verlas en un mapa o abrirlas en QGIS o ArcGIS Pro">Capas</button>
  <button class="btn sm ghost" id="colab-report" title="Informe HTML con texto, resultados y linaje de los datos, en el workspace">Informe</button>
  <button class="btn sm ghost" id="colab-tool" title="Guarda el cuaderno como herramienta reutilizable con PARAMS, o ejecuta una guardada">Herramienta</button>
  <span class="sp"></span>
  <button class="btn sm ghost" id="colab-new" title="Guarda el actual en Drive y empieza uno en blanco">Nuevo</button>
  <button class="btn sm ghost" id="colab-open-drive" title="Abre un cuaderno de tu Drive con sus resultados">Abrir de Drive</button>
  <label class="btn sm ghost" title="Agrega al cuaderno las celdas de código de un .ipynb de tu equipo">Abrir del equipo
    <input type="file" id="colab-nb-open" accept=".ipynb" hidden></label>
  <button class="btn sm ghost" id="colab-nb-save" title="Guarda el cuaderno (código y salidas) en tu Drive; con el mismo nombre lo actualiza">Guardar .ipynb</button>
  <button class="btn sm ghost" id="colab-nb-drive" title="Guarda el cuaderno en tu Drive y lo abre en Colab">Abrir en Colab</button>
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
<details class="cb-meta" id="colab-meta">
  <summary title="Nombre del cuaderno y workspace de destino"><b id="colab-meta-name"></b><span class="sub" id="colab-meta-ws"></span></summary>
  <div class="cb-meta-row">
    <label>Nombre del cuaderno en Drive<input id="colab-nb-name" placeholder="{DEFAULT_NOTEBOOK_NAME}"></label>
    <label>Workspace (lo que bajas va a outputs/colab)<select id="colab-ws"><option value="">Elige un workspace</option></select></label>
  </div>
</details>

<div class="cb-grid">
  <div>
    <div class="cb-nb" id="colab-nb"></div>
    <div class="cb-add" style="margin-top:10px"><button class="btn sm ghost" id="colab-add-bottom">＋ Código</button>
      <button class="btn sm ghost" id="colab-add-text-bottom">＋ Texto</button></div>
  </div>
  <div class="card cb-side" style="margin:0">
    <div class="cb-top" style="margin:0">
      <div class="seg" id="colab-side-tabs"><button type="button" class="on" data-side="files">Archivos</button>
        <button type="button" data-side="drive">Drive</button></div><span class="sp"></span>
      <button class="btn sm" id="colab-side-refresh" title="Actualizar">↻</button></div>
    <div data-side-pane="files">
      <div class="sub cb-crumbs" id="colab-files-path" data-root="{WORKDIR}"></div>
      <div id="colab-files" class="cb-files"><div class="empty">Conecta una máquina.</div></div>
      <button class="btn sm ghost" id="colab-drive-save-all" style="margin-top:8px"
        title="Guarda en tu Drive toda la carpeta de trabajo: sobrevive al apagado de la máquina">☁ Guardar todo en Drive</button>
      <label>Subir desde tu equipo<input type="file" id="colab-upload"></label>
    </div>
    <div data-side-pane="drive" class="hidden">
      <div class="sub" style="margin:8px 0"><code>{DRIVE_FOLDER_LABEL}</code> · solo lo que guardó AtlasGeo</div>
      <div id="colab-drive" class="cb-files"><div class="empty">Pulsa ↻ para ver lo guardado.</div></div>
      <label class="hidden" id="colab-drive-hidden-row"><input type="checkbox" id="colab-drive-show-hidden" style="width:auto"> Mostrar carpetas ocultas</label>
    </div>
  </div>
</div>
</div>
"""


@view("colab", "Colab", "gee", "Google Colab",
      "Python en tu máquina gratuita de Colab: análisis, estadística y modelos", order=46)
def render(state: dict[str, Any]) -> str:
    return BODY
