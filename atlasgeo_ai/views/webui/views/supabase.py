# ==============================================================================
# SCRIPT_ID: views_webui_supabase
# DESCRIPTION: Vista Supabase de la WebUI, minima: dos formas de conectar el MCP en la MISMA fila (a traves de
#   AtlasGeo con token, o pegando el JSON del MCP para tu cliente LLM) y una tarjeta para migrar una base a una
#   conexion PostGIS. Las explicaciones viven en guias emergentes («Ver guia»), no en la pagina. Los secretos
#   (token, contrasena) se guardan solo en el perfil local y el LLM nunca los ve. Sin LLM.
# INPUTS: {"state": "dict"}
# OUTPUTS: {"str": "html del fragmento"}
# DEPENDENCIES: [views.webui.registry]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

from typing import Any

from atlasgeo_ai.views.webui.helpers import esc
from atlasgeo_ai.views.webui.registry import view

DOCS_URL = "https://supabase.com/docs/guides/ai-tools/mcp"

_CSS = """
<style>
.sb-page{display:grid;gap:20px}
.sb-row{display:grid;grid-template-columns:repeat(auto-fit,minmax(380px,1fr));gap:20px;align-items:start}
.sb-page .card{overflow:visible;padding:22px;display:flex;flex-direction:column;gap:14px}
.sb-page .card:hover{transform:none}
.sb-head{display:flex;align-items:flex-start;justify-content:space-between;gap:12px}
.sb-head h3{margin:0}
.sb-head .sub{margin:4px 0 0}
.sb-badge{display:inline-block;margin-left:8px;padding:1px 8px;border-radius:999px;font-size:10px;font-family:var(--mono);
  text-transform:uppercase;letter-spacing:.05em;background:var(--brand-soft);color:var(--brand);vertical-align:middle}
.sb-field{display:flex;flex-direction:column;gap:6px;min-width:0}
.sb-field>label{font-family:var(--mono);font-size:11px;letter-spacing:.05em;text-transform:uppercase;color:var(--muted)}
.sb-field input,.sb-field select,.sb-field textarea{width:100%;box-sizing:border-box}
.sb-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:14px 16px}
.sb-check{display:flex;gap:10px;align-items:flex-start;font-size:13px;color:var(--ink);cursor:pointer}
.sb-check input{width:16px;height:16px;padding:0;margin:3px 0 0;flex:0 0 auto}
.sb-check small{display:block;color:var(--dim);font-size:12px}
.sb-actions{display:flex;gap:10px;flex-wrap:wrap;align-items:center}
.sb-state{font-size:13px;color:var(--muted);min-height:20px;display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.sb-state:empty{display:none}
.sb-actions button:disabled{opacity:.45;cursor:not-allowed;box-shadow:none}
.sb-dot{width:9px;height:9px;border-radius:50%;background:var(--dim);display:inline-block}
.sb-dot.ok{background:#3fb950}
.sb-arrow{align-self:end;padding-bottom:10px;color:var(--dim);font-size:18px}
.sb-flow{display:grid;grid-template-columns:1fr auto 1fr;gap:14px;align-items:end}
@media (max-width:760px){.sb-flow{grid-template-columns:1fr}.sb-arrow{display:none}}
details.sb-opts{border:1px solid var(--line);border-radius:8px;padding:10px 14px}
details.sb-opts summary{cursor:pointer;font-size:13px;color:var(--muted)}
details.sb-opts .sb-grid{margin-top:12px}
.sb-note{font-size:12px;color:var(--dim);margin:0}
details.sb-dd{border:1px solid var(--line);border-radius:6px;padding:7px 10px;font-size:13px}
details.sb-dd summary{cursor:pointer}
.sb-dd-list{margin-top:8px;max-height:220px;overflow:auto;display:flex;flex-direction:column;gap:6px}
.sb-chk{display:flex;gap:8px;align-items:center;font-size:13px;text-transform:none;letter-spacing:0;font-family:inherit;color:inherit}
.sb-warn{display:flex;gap:12px;align-items:center;justify-content:space-between;flex-wrap:wrap;margin-bottom:10px;
  padding:10px 12px;border-radius:6px;background:rgba(255,180,171,.1);border:1px solid rgba(255,180,171,.35);font-size:13px}
.sb-guide ol,.sb-guide ul{margin:8px 0 12px;padding-left:20px;line-height:1.7}
.sb-guide code{word-break:break-all}
.sb-guide h4{margin:14px 0 4px;font-size:13px}
#mc-list table{font-size:13px}
</style>
"""

_PAGE = """
<div class="sb-page">

  <div class="sb-row">

    <div class="card">
      <div class="sb-head">
        <div>
          <h3>A través de AtlasGeo<span class="sb-badge">recomendado</span></h3>
          <p class="sub">Token + proyecto. Sin tocar tu cliente LLM ni instalar nada.</p>
        </div>
        <button class="ghost sm" data-guide="g-token">Ver guía</button>
      </div>
      <div class="sb-grid">
        <div class="sb-field"><label for="sm-token">Token de acceso</label>
          <input id="sm-token" type="password" autocomplete="off" placeholder="sbp_…"></div>
        <div class="sb-field"><label for="sm-ref">ID del proyecto</label>
          <input id="sm-ref" placeholder="abcdefghijklmnopqrst"></div>
      </div>
      <label class="sb-check"><input id="sm-write" type="checkbox">
        <span>Permitir escritura<small>Desactivado = solo lectura (más seguro).</small></span></label>
      <div class="sb-state" id="sm-msg">Consultando…</div>
      <div class="sb-actions">
        <button class="primary" id="sm-save">Guardar</button>
        <button class="ghost" id="sm-test">Probar</button>
        <button class="danger" id="sm-clear">Quitar</button>
      </div>
    </div>

    <div class="card">
      <div class="sb-head">
        <div>
          <h3>En tu cliente LLM</h3>
          <p class="sub">Pega el JSON del MCP de Supabase y elige el cliente.</p>
        </div>
        <div class="sb-actions" style="margin:0">
          <a class="btn ghost sm" href="%%DOCS_URL%%" target="_blank" rel="noopener noreferrer">Supabase ↗</a>
          <button class="ghost sm" data-guide="g-json">Ver guía</button>
        </div>
      </div>
      <div class="sb-field"><label for="mc-client">Cliente LLM</label>
        <select id="mc-client"><option value="">Cargando…</option></select></div>
      <div class="sb-field"><label for="mc-json">JSON de conexión</label>
        <textarea id="mc-json" rows="5" spellcheck="false" style="font:12px/1.5 ui-monospace,Consolas,monospace"
          placeholder='{"mcpServers": {"supabase": {"url": "https://mcp.supabase.com/mcp?project_ref=…"}}}'></textarea></div>
      <details class="sb-opts"><summary>Opciones</summary>
        <div class="sb-grid"><div class="sb-field"><label for="mc-name">Nombre del servidor</label>
          <input id="mc-name" placeholder="supabase"></div></div></details>
      <div class="sb-state" id="mc-msg"></div>
      <div class="sb-actions"><button class="primary" id="mc-save">Guardar y configurar</button></div>
      <div id="mc-list"></div>
    </div>

  </div>

  <p class="sb-note">Usa una sola vía: con las dos, el LLM vería las herramientas repetidas.</p>

  <div class="card">
    <div class="sb-head">
      <div>
        <h3>Migrar una base a Supabase</h3>
        <p class="sub">Copia tus tablas con geometría a un servidor PostGIS. Primero ves el plan; no escribe nada hasta confirmar.</p>
      </div>
      <button class="ghost sm" data-guide="g-migrar">Ver guía</button>
    </div>
    <div class="sb-flow">
      <div class="sb-field"><label for="sb-source">Origen</label><select id="sb-source">%%SRC%%</select></div>
      <div class="sb-arrow">→</div>
      <div class="sb-field"><label for="sb-target">Destino</label><select id="sb-target">%%DST%%</select></div>
    </div>
    <details class="sb-opts"><summary>Opciones</summary>
      <div class="sb-grid">
        <div class="sb-field"><label>Tablas</label>
          <details class="sb-dd"><summary id="sb-tables-sum">Todas</summary>
            <div id="sb-tables-list" class="sb-dd-list"></div></details></div>
        <div class="sb-field"><label for="sb-where">Filtrar filas (opcional)</label>
          <textarea id="sb-where" rows="2" placeholder="una línea por tabla:&#10;predios: distrito = 'Yanacancha' AND area &gt; 500"></textarea></div>
        <div class="sb-field"><label for="sb-columns">Solo estas columnas (opcional)</label>
          <textarea id="sb-columns" rows="2" placeholder="una línea por tabla:&#10;predios: id, nombre, geom"></textarea></div>
        <div class="sb-field"><label for="sb-schema">Esquema destino</label><input id="sb-schema" placeholder="atlasgeo_&lt;origen&gt;"></div>
        <div class="sb-field"><label for="sb-ifexists">Si la tabla existe</label>
          <select id="sb-ifexists"><option value="fail">Fallar</option><option value="append">Agregar filas</option>
          <option value="replace">Reemplazar</option></select></div>
      </div>
    </details>
    <div class="sb-actions">
      <button class="ghost" id="sb-plan">Ver plan</button>
      <button class="primary" id="sb-run" disabled>Migrar</button>
      <button class="ghost sm" data-goto="databases">Agregar conexión…</button>
    </div>
    <div id="sb-result" class="sub"></div>
  </div>

</div>

<template data-guide-tpl="g-token"><div class="sb-guide">
  <h3>Conectar a través de AtlasGeo</h3>
  <ol>
    <li>En Supabase: <b>Account → Access Tokens</b> → crea un token <b>con alcance</b> (solo ese proyecto).</li>
    <li>Copia el <b>ID del proyecto</b>: <b>Project Settings → General → Reference ID</b>.</li>
    <li>Pégalos aquí y pulsa <b>Guardar</b>, luego <b>Probar</b>.</li>
  </ol>
  <h4>Qué verá el LLM</h4>
  <ul>
    <li>Herramientas <code>supabase_*</code> dentro de AtlasGeo, de <b>un solo proyecto</b>.</li>
    <li>Solo lectura, salvo que marques «Permitir escritura».</li>
    <li>El token queda en tu equipo; el LLM nunca lo ve.</li>
  </ul>
  <p class="sb-note">No es una API key: es el token personal de tu cuenta (empieza con <code>sbp_</code>).</p>
</div></template>

<template data-guide-tpl="g-json"><div class="sb-guide">
  <h3>Conectar en tu cliente LLM</h3>
  <ol>
    <li>Abre la guía de Supabase (botón <b>Supabase ↗</b>) y elige tu cliente.</li>
    <li>Copia el JSON que te muestra y pégalo aquí.</li>
    <li>Elige el cliente en la lista y pulsa <b>Guardar y configurar</b>.</li>
    <li>Reinicia tu cliente LLM para que cargue el MCP.</li>
  </ol>
  <h4>Parámetros útiles de la URL</h4>
  <ul>
    <li><code>?project_ref=ID</code>: limita el acceso a un proyecto.</li>
    <li><code>&amp;read_only=true</code>: solo lectura.</li>
  </ul>
  <p class="sb-note">AtlasGeo valida que sea un servidor de Supabase y hace una copia <code>.bak</code> del archivo del cliente.
    Codex, Hermes y Aider usan otro formato: cópialo a mano.</p>
</div></template>

<template data-guide-tpl="g-migrar"><div class="sb-guide">
  <h3>Migrar a Supabase</h3>
  <h4>1. Registra tu proyecto como conexión (una vez)</h4>
  <ol>
    <li>En Supabase: botón <b>Connect</b> → <b>Session pooler</b>.</li>
    <li>Copia host, usuario (<code>postgres.&lt;ID&gt;</code>) y la contraseña de la base de datos.</li>
    <li>Agrégalos en <b>Datos → Bases de datos → Conectar a un servidor</b> (botón «Agregar conexión…»).</li>
    <li>Al guardarla, AtlasGeo te ofrece <b>instalar PostGIS</b> en el proyecto (requisito). También puedes hacerlo
      después con el botón <b>PostGIS</b> de la conexión.</li>
  </ol>
  <h4>2. Migra</h4>
  <ul>
    <li>Elige origen y destino → <b>Ver plan</b> → <b>Migrar</b>.</li>
    <li>Crea un esquema nuevo <code>atlasgeo_&lt;origen&gt;</code>, índices espaciales y seguridad por filas (RLS).</li>
    <li>No sobrescribe tablas existentes salvo que lo elijas.</li>
  </ul>
  <h4>También por el LLM</h4>
  <p class="sb-note">«Migra campo.gpkg a mi Supabase»: te mostrará el plan y pedirá confirmación.</p>
</div></template>
"""


@view("supabase", "Supabase", "databases", "Supabase",
      "Conecta el MCP de Supabase y migra tus bases espaciales", order=41)
def render(state: dict[str, Any]) -> str:
    pgs = state.get("postgis_conns") or []
    sdbs = state.get("spatial_dbs") or []
    src = [f'<option value="{esc(d.get("name"))}">{esc(d.get("name"))} · archivo</option>' for d in sdbs]
    src += [f'<option value="{esc(p.get("name"))}">{esc(p.get("name"))} · servidor</option>' for p in pgs]
    dst = [f'<option value="{esc(p.get("name"))}">{esc(p.get("name"))}</option>' for p in pgs]
    src_opts = "".join(src) or '<option value="">(sin bases registradas)</option>'
    dst_opts = "".join(dst) or '<option value="">(agrega una conexión)</option>'
    page = (_PAGE
            .replace("%%DOCS_URL%%", esc(DOCS_URL))
            .replace("%%SRC%%", src_opts)
            .replace("%%DST%%", dst_opts))
    return _CSS + page
