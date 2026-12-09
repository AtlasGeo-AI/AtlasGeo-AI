# ==============================================================================
# SCRIPT_ID: views_webui_documents
# DESCRIPTION: Vista Documentos de la WebUI: subir archivos sueltos o una carpeta
#   entera (PDF/Word/Excel/PowerPoint/HTML/Markdown...) y convertirlos a Markdown en
#   local con MarkItDown (sin gastar tokens del LLM), guardarlos o llevarlos al
#   cerebro. Es la unica entrada de documentos, skills del usuario y notas
#   (p. ej. una boveda de Obsidian). Sin workspace y sin LLM.
# INPUTS: {"state": "dict"}
# OUTPUTS: {"str": "html del fragmento"}
# DEPENDENCIES: [views.webui.registry]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

from typing import Any

from atlasgeo_ai.tools.ingest import INGESTIBLE_EXTS
from atlasgeo_ai.views.webui.registry import view


@view("documents", "Documentos", "documents", "Documentos a Markdown",
      "Sube archivos o carpetas y llévalos al cerebro sin gastar tokens", order=44)
def render(state: dict[str, Any]) -> str:
    accept = ",".join(sorted(INGESTIBLE_EXTS))
    formats = ", ".join(e.lstrip(".").upper() for e in sorted(INGESTIBLE_EXTS))
    return f"""
<div class="card">
  <div class="card-head"><h3>Subir documentos</h3></div>
  <p class="sub">Sube archivos sueltos o una carpeta entera (artículos, normas, tus notas de Obsidian, una skill en
     Markdown). AtlasGeo los convierte a Markdown <b>en tu equipo</b>, sin enviar nada al LLM: así el modelo lee el
     texto ya limpio (o lo busca en el cerebro) en lugar de gastar tokens leyendo el archivo.</p>

  <span class="field-label">¿Qué hacer con el documento?</span>
  <div class="opt-grid">
    <label class="opt"><input type="radio" name="doc-modo" value="convertir" checked>
      <span><b>Solo convertir</b><small>Se guarda como Markdown en <code>~/.atlasgeo/biblioteca/documentos</code>.</small></span></label>
    <label class="opt"><input type="radio" name="doc-modo" value="cerebro">
      <span><b>Guardar todo en el cerebro</b><small>Normas y teoría van a Docs; los procedimientos, a skill.</small></span></label>
    <label class="opt"><input type="radio" name="doc-modo" value="destilar">
      <span><b>Extraer solo lo relevante</b><small>Cifras, requisitos, definiciones y procedimientos al cerebro de aprendizaje.</small></span></label>
  </div>

  <div id="doc-foco-row" class="hidden opt-extra">
    <label class="field-label" for="doc-foco">Foco (opcional)</label>
    <input id="doc-foco" placeholder="Temas que más te importan: umbrales de pendiente, tolerancias, parámetros de calidad">
    <p class="sub">AtlasGeo descarta índices, agradecimientos, referencias y relleno, sin gastar tokens. Para que un
       experto revise y refine, pídele a <code>atlasgeo-documentalista</code>.</p>
  </div>
  <div id="doc-destino-row" class="hidden opt-extra">
    <label class="field-label" for="doc-destino">Destino en el cerebro</label>
    <select id="doc-destino">
      <option value="auto">Automático (clasifica por contenido)</option>
      <option value="docs">Docs del cerebro (normas, tablas, teoría)</option>
      <option value="skill">Skill (procedimiento ejecutable)</option>
    </select>
  </div>

  <label class="opt-check">
    <input type="checkbox" id="doc-allow-risky">
    <span><b>Permitir hallazgos sospechosos</b>
      <small>Cada documento se revisa antes de guardarse: si trae frases que el LLM leería como órdenes (p. ej.
        «ignore previous instructions»), no se guarda. Márcalo solo si confías en el origen.</small></span>
  </label>

  <div class="dropzone drop-wide" id="doc-dropzone">
    <span class="material-symbols-outlined drop-ico">upload_file</span>
    <div class="big">Arrastra archivos o carpetas aquí</div>
    <div class="drop-actions">
      <button type="button" class="ghost sm" id="doc-pick-files"><span class="material-symbols-outlined">description</span>Elegir archivos</button>
      <button type="button" class="ghost sm" id="doc-pick-folder"><span class="material-symbols-outlined">folder_open</span>Elegir carpeta</button>
    </div>
    <small class="drop-formats">{formats}</small>
  </div>
  <input type="file" id="doc-input" multiple hidden accept="{accept}">
  <input type="file" id="doc-folder-input" hidden webkitdirectory multiple>
  <div id="doc-results" class="doc-results"></div>
</div>

<div class="card">
  <div class="card-head"><h3>Convertidos</h3></div>
  <p class="sub">Documentos ya convertidos a Markdown. Haz clic en uno para ver su contenido; la ruta se le puede
     indicar al LLM para que lea el <code>.md</code>.</p>
  <div class="scroll-y" id="doc-list"><div class="empty">Cargando…</div></div>
</div>
"""
