# ==============================================================================
# SCRIPT_ID: views_webui_documents
# DESCRIPTION: Vista Documentos de la WebUI: subir PDF/Word/Excel/PowerPoint/HTML y
#   convertirlos a Markdown en local con MarkItDown (sin gastar tokens del LLM),
#   sin necesidad de un workspace. Sin LLM.
# INPUTS: {"state": "dict"}
# OUTPUTS: {"str": "html del fragmento"}
# DEPENDENCIES: [views.webui.registry]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

from typing import Any

from atlas_ai.views.webui.registry import view


@view("documents", "Documentos", "reports", "Documentos a Markdown",
      "Sube PDF, Word, Excel o PowerPoint y conviértelos sin gastar tokens", order=44)
def render(state: dict[str, Any]) -> str:
    return """
<div class="grid">
  <div class="card"><h3>Subir documentos</h3>
    <p class="sub">Arrastra PDF, Word, Excel, PowerPoint, HTML, CSV, TXT, JSON o XML. Atlas los convierte a
       Markdown <b>en tu equipo</b> con MarkItDown, sin enviar nada al LLM: así el modelo lee el texto
       ya limpio (o lo busca en el cerebro) en lugar de gastar tokens leyendo el archivo.</p>
    <div style="margin:10px 0">
      <label style="font-size:11px;color:var(--dim);text-transform:uppercase;letter-spacing:.5px">¿Qué hacer con el documento?</label>
      <div style="margin-top:6px">
        <label><input type="radio" name="doc-modo" value="convertir" checked> Solo convertir a Markdown (se guarda en <code>~/.atlasai/documents</code>)</label><br>
        <label><input type="radio" name="doc-modo" value="cerebro"> Guardar <b>todo</b> en el cerebro (normas/teoría → Docs; procedimientos → skill)</label><br>
        <label><input type="radio" name="doc-modo" value="destilar"> <b>Extraer solo lo relevante</b> y volcarlo al cerebro de aprendizaje (cifras, requisitos, definiciones, procedimientos)</label>
      </div>
      <div id="doc-foco-row" class="hidden" style="margin-top:8px">
        <label style="font-size:11px;color:var(--dim)">Foco (opcional): temas que más te importan</label>
        <input id="doc-foco" placeholder="ej. umbrales de pendiente, tolerancias, parámetros de calidad" style="width:100%">
        <p class="sub">Atlas descarta índices, agradecimientos, referencias y relleno; no gasta tokens del LLM. Si quieres que un experto revise y refine, pídele a <code>atlas-documentalista</code>.</p>
      </div>
      <div id="doc-destino-row" class="hidden" style="margin-top:8px">
        <label style="font-size:11px;color:var(--dim)">Destino en el cerebro</label>
        <select id="doc-destino">
          <option value="auto">Automático (clasifica por contenido)</option>
          <option value="docs">Docs del cerebro (normas, tablas, teoría)</option>
          <option value="skill">Skill (procedimiento ejecutable)</option>
        </select>
      </div>
    </div>
    <div class="dropzone" id="doc-dropzone">
      <div class="big">Arrastra documentos aquí</div>
      <small>o haz clic para seleccionarlos (varios a la vez)</small>
    </div>
    <input type="file" id="doc-input" multiple hidden
           accept=".pdf,.docx,.pptx,.xlsx,.xls,.html,.htm,.csv,.epub,.txt,.md,.json,.xml">
    <div id="doc-results" style="margin-top:12px"></div>
  </div>
  <div class="card"><h3>Convertidos</h3>
    <p class="sub">Documentos ya convertidos a Markdown. Haz clic para ver el contenido; la ruta se puede
       indicar al LLM para que lea el <code>.md</code>.</p>
    <div id="doc-list"><div class="empty">Cargando…</div></div>
  </div>
</div>
"""
