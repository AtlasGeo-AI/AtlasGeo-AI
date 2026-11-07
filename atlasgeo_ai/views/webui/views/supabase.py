# ==============================================================================
# SCRIPT_ID: views_webui_supabase
# DESCRIPTION: Piezas de Supabase (ya no hay pestaña propia). (1) La tarjeta del TOKEN del MCP (a traves de AtlasGeo, o
#   pegando el JSON para tu cliente LLM) vive en Sistema > Configuración; (2) la CONEXION a la base y la tarjeta para
#   migrar viven en Datos > Bases de datos > Remoto; (3) las guias emergentes se incluyen donde se usan.
#   Los IDs (sm-*, mc-*, sb-*) son los mismos de siempre: el JS los engancha dentro de #view. Los secretos se guardan
#   solo en el perfil local y el LLM nunca los ve. Sin LLM.
# INPUTS: {"state": "dict"}
# OUTPUTS: {"str": "html de cada fragmento"}
# DEPENDENCIES: [views.webui.helpers]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

from typing import Any

from atlasgeo_ai.views.webui.helpers import esc

DOCS_URL = "https://supabase.com/docs/guides/ai-tools/mcp"

CSS = """
<style>
.sb-field{display:flex;flex-direction:column;gap:6px;min-width:0}
.sb-field[hidden]{display:none}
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
details.sb-opts{border:1px solid var(--line);border-radius:8px;padding:10px 14px}
details.sb-opts summary{cursor:pointer;font-size:13px;color:var(--muted)}
details.sb-opts .sb-grid{margin-top:12px}
.sb-note{font-size:12px;color:var(--dim);margin:0}
details.sb-dd{border:1px solid var(--line);border-radius:6px;padding:7px 10px;font-size:13px}
details.sb-dd summary{cursor:pointer}
.sb-dd-list{margin-top:8px;max-height:220px;overflow:auto;display:flex;flex-direction:column;gap:6px}
.sb-chk{display:flex;gap:10px;align-items:center;font-size:13px;text-transform:none;letter-spacing:0;font-family:inherit;color:inherit;
  padding:6px 8px;border-radius:6px;cursor:pointer;line-height:1.3;overflow-wrap:anywhere}
.sb-chk:hover{background:var(--brand-soft)}
.sb-field .sb-chk input[type=checkbox]{width:16px;height:16px;flex:0 0 16px;margin:0;padding:0}
.sb-dd-list{gap:2px}
.sb-warn{display:flex;gap:12px;align-items:center;justify-content:space-between;flex-wrap:wrap;margin-bottom:10px;
  padding:10px 12px;border-radius:6px;background:rgba(255,180,171,.1);border:1px solid rgba(255,180,171,.35);font-size:13px}
.sb-guide ol,.sb-guide ul{margin:8px 0 12px;padding-left:20px;line-height:1.7}
.sb-guide code{word-break:break-all}
.sb-guide h4{margin:14px 0 4px;font-size:13px}
#mc-list table{font-size:13px}
.sb-inner{display:flex;flex-direction:column;gap:14px;margin-top:14px}
.mg{display:flex;flex-direction:column;gap:22px}
.mg-head{display:flex;gap:14px;align-items:flex-start}
.mg-head>div:nth-child(2){min-width:0}
.mg-head h3{margin:0}
.mg-head .sub{margin:4px 0 0;max-width:640px}
.mg-head .ghost{margin-left:auto;flex:0 0 auto}
.mg-ico{flex:0 0 auto;width:42px;height:42px;border-radius:11px;background:var(--brand-soft);color:var(--brand);display:grid;place-items:center}
.mg-ico svg{width:22px;height:22px}
.mg-flow{display:grid;grid-template-columns:minmax(0,1fr) 40px minmax(0,1fr);gap:14px;align-items:stretch}
.mg-end{display:flex;flex-direction:column;gap:10px;padding:16px 18px;border:1px solid var(--line);border-radius:12px;background:var(--card-high);transition:border-color .15s}
.mg-end:focus-within{border-color:var(--brand)}
.mg-step{display:flex;align-items:center;gap:9px;font-family:var(--mono);font-size:11px;font-weight:600;letter-spacing:.06em;text-transform:uppercase;color:var(--muted)}
.mg-step b{width:20px;height:20px;border-radius:50%;background:var(--brand-soft);color:var(--brand);display:grid;place-items:center;font-size:11px;letter-spacing:0}
.mg-end select,.mg-search{width:100%;box-sizing:border-box}
.mg-kind{font-size:12px;color:var(--dim);min-height:16px;line-height:1.4}
.mg-link{display:grid;place-items:center}
.mg-link span{width:36px;height:36px;border-radius:50%;border:1px solid var(--line);background:var(--card-high);color:var(--brand);display:grid;place-items:center}
.mg-link svg{width:16px;height:16px}
@media (max-width:760px){.mg-flow{grid-template-columns:1fr}.mg-link{padding:2px 0}.mg-link span{transform:rotate(90deg)}.mg-head{flex-wrap:wrap}.mg-head .ghost{margin-left:56px}}
details.mg-opts{border:1px solid var(--line);border-radius:12px;overflow:hidden}
details.mg-opts>summary{list-style:none;cursor:pointer;display:flex;align-items:center;gap:10px;padding:14px 18px;font-size:14px;font-weight:600;color:var(--ink)}
details.mg-opts>summary::-webkit-details-marker{display:none}
details.mg-opts>summary::before{content:"\\203A";font-size:20px;line-height:1;color:var(--dim);transition:transform .15s}
details.mg-opts[open]>summary::before{transform:rotate(90deg)}
details.mg-opts>summary small{margin-left:auto;font-weight:400;font-size:12px;color:var(--dim)}
details.mg-opts>summary:hover{background:var(--card-high)}
.mg-opts-body{padding:4px 18px 20px;border-top:1px solid var(--line)}
.mg-opts-body .sb-grid{margin-top:16px;grid-template-columns:repeat(auto-fit,minmax(340px,1fr));gap:20px 22px}
.mg-opts-body textarea{resize:vertical;min-height:62px}
.mg-opts-body .sb-grid>.sb-field:first-child{grid-row:span 2}
@media (max-width:760px){.mg-opts-body .sb-grid>.sb-field:first-child{grid-row:auto}}
.mg-help{font-size:12px;color:var(--dim);line-height:1.45}
.mg-foot{display:flex;gap:14px;align-items:center;justify-content:space-between;flex-wrap:wrap}
.mg-foot p{margin:0;font-size:12px;line-height:1.5;color:var(--dim);max-width:520px}
.mg-foot .sb-actions{margin-left:auto}
.mg-result{border:1px solid var(--line);border-radius:12px;padding:16px 18px;display:flex;flex-direction:column;gap:14px}
.mg-result:empty{display:none}
.mg-title{margin:0;font-size:14px;display:flex;gap:10px;align-items:baseline;flex-wrap:wrap}
.mg-title span{font-size:12px;font-weight:400;color:var(--dim)}
.mg-stats{display:flex;gap:8px;flex-wrap:wrap}
.mg-stat{padding:4px 11px;border-radius:999px;background:var(--brand-soft);color:var(--brand);font-family:var(--mono);font-size:12px}
.mg-stat.mut{background:var(--card-high);color:var(--muted)}
.mg-st{display:inline-block;padding:2px 9px;border-radius:999px;font-family:var(--mono);font-size:11px;background:var(--brand-soft);color:var(--brand)}
.mg-st.warn{background:rgba(210,153,34,.16);color:#d29922}
.mg-st.err{background:rgba(248,81,73,.16);color:var(--err)}
.mg-result .db-scroll table{min-width:560px}
.mg-note{margin:6px 0 0;font-size:12px;color:var(--dim)}
.mg-sub{display:flex;flex-direction:column;gap:6px;margin-top:4px;padding-top:12px;border-top:1px dashed var(--line)}
.mg-sub[hidden]{display:none}
.mg-sub label{font-family:var(--mono);font-size:11px;letter-spacing:.05em;text-transform:uppercase;color:var(--muted)}
.mg-sub select,.mg-sub input{width:100%;box-sizing:border-box}
.mg-pick{display:flex;gap:8px;align-items:center}
.mg-pick input{flex:1;min-width:0}
.mg-pick button{flex:0 0 auto;white-space:nowrap}
</style>
"""

_MCP_INNER = """
    <p class="sub" style="margin:0">La <b>conexión a la base</b> (para consultar y migrar datos) se guarda en
      <b>Datos › Bases de datos › Remoto › Supabase</b>. Aquí va el <b>token de tu cuenta</b>: con él, además, el LLM puede usar las
      herramientas <code>supabase_*</code> (tablas, extensiones, avisos de seguridad, documentación) de <b>un proyecto</b>.
      <button type="button" class="ghost sm" data-guide="g-token">Ver guía</button></p>
    <div class="sb-grid">
      <div class="sb-field"><label for="sm-token">Token de acceso</label>
        <input id="sm-token" type="password" autocomplete="off" placeholder="sbp_…"></div>
      <div class="sb-field"><label for="sm-ref">ID del proyecto</label>
        <input id="sm-ref" placeholder="el &lt;ID&gt; de postgres.&lt;ID&gt;, 20 letras"></div>
    </div>
    <label class="sb-check"><input id="sm-write" type="checkbox">
      <span>Permitir escritura<small>Desactivado = solo lectura (más seguro).</small></span></label>
    <div class="sb-state" id="sm-msg">Consultando…</div>
    <div class="sb-actions">
      <button type="button" class="primary" id="sm-save">Guardar token</button>
      <button type="button" class="ghost" id="sm-test">Probar</button>
      <button type="button" class="danger" id="sm-clear">Quitar</button>
    </div>

    <details class="sb-opts"><summary>Avanzado: usar el MCP de Supabase en tu cliente LLM, sin pasar por AtlasGeo</summary>
      <div class="sb-inner">
        <p class="sb-note">Usa una sola vía: con las dos, el LLM vería las herramientas repetidas.</p>
        <div class="sb-actions">
          <a class="btn ghost sm" href="%%DOCS_URL%%" target="_blank" rel="noopener noreferrer">Supabase ↗</a>
          <button type="button" class="ghost sm" data-guide="g-json">Ver guía</button>
        </div>
        <div class="sb-field"><label for="mc-client">Cliente LLM</label>
          <select id="mc-client"><option value="">Cargando…</option></select></div>
        <div class="sb-field"><label for="mc-json">JSON de conexión</label>
          <textarea id="mc-json" rows="5" spellcheck="false" style="font:12px/1.5 ui-monospace,Consolas,monospace"
            placeholder='{"mcpServers": {"supabase": {"url": "https://mcp.supabase.com/mcp?project_ref=…"}}}'></textarea></div>
        <div class="sb-field"><label for="mc-name">Nombre del servidor</label>
          <input id="mc-name" placeholder="supabase"></div>
        <div class="sb-state" id="mc-msg"></div>
        <div class="sb-actions"><button type="button" class="primary" id="mc-save">Guardar y configurar</button></div>
        <div id="mc-list"></div>
      </div>
    </details>
"""

_MIGRATE_CARD = """
  <div class="card mg">
    <div class="mg-head">
      <span class="mg-ico" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M4 8h13"/><path d="m14 4 4 4-4 4"/><path d="M20 16H7"/><path d="m10 12-4 4 4 4"/></svg></span>
      <div>
        <h3>Migrar una base</h3>
        <p class="sub">Elige de qué base sale cada tabla y a cuál va: un servidor PostGIS (Supabase u otro) o un GeoPackage. Primero ves el plan y no se escribe nada hasta que confirmes.</p>
      </div>
      <button class="ghost sm" data-guide="g-migrar">Ver guía</button>
    </div>

    <div class="mg-flow">
      <div class="mg-end">
        <span class="mg-step"><b>1</b>Origen</span>
        <input class="mg-search" data-select-filter="#sb-source" placeholder="Buscar origen…" aria-label="Buscar origen" hidden>
        <select id="sb-source" aria-label="Origen">%%SRC%%</select>
        <span class="mg-kind" id="sb-source-kind"></span>
        <div class="mg-sub" id="sb-source-schema-row" hidden>
          <label for="sb-source-schema">Esquema de origen</label>
          <select id="sb-source-schema" aria-label="Esquema de origen"></select>
        </div>
      </div>
      <div class="mg-link" aria-hidden="true"><span><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M5 12h14"/><path d="m13 6 6 6-6 6"/></svg></span></div>
      <div class="mg-end">
        <span class="mg-step"><b>2</b>Destino</span>
        <input class="mg-search" data-select-filter="#sb-target" placeholder="Buscar destino…" aria-label="Buscar destino" hidden>
        <select id="sb-target" aria-label="Destino">%%DST%%</select>
        <span class="mg-kind" id="sb-target-kind"></span>
        <div class="mg-sub" id="sb-newgpkg-row" hidden>
          <label for="sb-newgpkg-dir">Carpeta donde se crea</label>
          <div class="mg-pick">
            <input id="sb-newgpkg-dir" placeholder="Elige una carpeta de tu equipo" autocomplete="off">
            <button type="button" class="ghost sm" data-pick="#sb-newgpkg-dir">Elegir carpeta…</button>
          </div>
          <label for="sb-newgpkg-name">Nombre del archivo</label>
          <input id="sb-newgpkg-name" placeholder="ej. migracion_oxapampa" autocomplete="off">
          <span class="mg-help">Se guarda como <code>&lt;carpeta&gt;/&lt;nombre&gt;.gpkg</code>. Puede estar en cualquier carpeta.</span>
        </div>
      </div>
    </div>

    <details class="mg-opts"><summary>Qué migrar y cómo<small>tablas, filtros, columnas y esquema</small></summary>
      <div class="mg-opts-body">
        <div class="sb-grid">
          <div class="sb-field"><label>Tablas</label>
            <details class="sb-dd"><summary id="sb-tables-sum">Todas</summary>
              <div id="sb-tables-list" class="sb-dd-list"></div></details>
            <span class="mg-help">Sin marcar ninguna se migran todas.</span></div>
          <div class="sb-field"><label for="sb-ifexists">Si la tabla ya existe</label>
            <select id="sb-ifexists"><option value="fail">Fallar (no toca nada)</option><option value="append">Agregar filas</option>
            <option value="replace">Reemplazar</option></select>
            <span class="mg-help">«Reemplazar» borra la tabla del destino y la crea de nuevo.</span></div>
          <div class="sb-field" id="sb-schema-field"><label for="sb-schema">Esquema destino</label>
            <input id="sb-schema" placeholder="atlasgeo_&lt;origen&gt;">
            <span class="mg-help">Vacío = un esquema nuevo con el nombre del origen.</span></div>
          <div class="sb-field"><label for="sb-where">Filtrar filas <span style="text-transform:none;letter-spacing:0">(opcional)</span></label>
            <textarea id="sb-where" rows="2" placeholder="una línea por tabla:&#10;predios: distrito = 'Yanacancha' AND area &gt; 500"></textarea></div>
          <div class="sb-field"><label for="sb-columns">Solo estas columnas <span style="text-transform:none;letter-spacing:0">(opcional)</span></label>
            <textarea id="sb-columns" rows="2" placeholder="una línea por tabla:&#10;predios: id, nombre, geom"></textarea></div>
        </div>
      </div>
    </details>

    <div class="mg-foot">
      <p>Pulsa <b>Ver plan</b> para revisar tablas, filas y avisos. <b>Migrar</b> se activa solo después del plan y con los mismos parámetros.</p>
      <div class="sb-actions">
        <button class="ghost" id="sb-plan">Ver plan</button>
        <button class="primary" id="sb-run" disabled>Migrar</button>
      </div>
    </div>
    <div id="sb-result" class="mg-result" aria-live="polite"></div>
  </div>
"""

_GUIDES = """
<template data-guide-tpl="g-token"><div class="sb-guide">
  <h3>Token de Supabase para el LLM</h3>
  <ol>
    <li>En Supabase: <b>Account → Access Tokens</b> → crea un token <b>con alcance</b> (solo ese proyecto).</li>
    <li>Pégalo en «Token de acceso». El <b>ID del proyecto</b> es lo que va después de <code>postgres.</code> en tu usuario
      (también está en <b>Project Settings → General → Reference ID</b>).</li>
    <li>Pulsa <b>Guardar token</b>, luego <b>Probar</b>.</li>
  </ol>
  <h4>Qué verá el LLM</h4>
  <ul>
    <li>Herramientas <code>supabase_*</code> dentro de AtlasGeo, de <b>un solo proyecto</b>.</li>
    <li>Solo lectura, salvo que marques «Permitir escritura».</li>
    <li>El token queda en tu equipo; el LLM nunca lo ve.</li>
  </ul>
  <p class="sb-note">No es una API key: es el token personal de tu cuenta (empieza con <code>sbp_</code>).
    No reemplaza a la conexión a la base: esa se necesita para consultar y migrar datos.</p>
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
    <li>En la pestaña <b>Remoto</b> pulsa <b>+ Nueva conexión</b>, elige <b>Supabase</b>, completa y guarda (el botón <b>Guía</b> te explica cada dato).</li>
    <li>Al guardarla, AtlasGeo te ofrece <b>instalar PostGIS</b> en el proyecto (requisito). También puedes hacerlo
      después con el botón <b>PostGIS</b> de la conexión.</li>
  </ol>
  <h4>2. Migra</h4>
  <ul>
    <li>En la pestaña <b>Migrar</b> elige el <b>origen</b> (archivo o servidor; en un servidor, también su esquema) y el <b>destino</b>: un servidor PostGIS, un GeoPackage registrado o uno nuevo en la carpeta que elijas. También puedes pulsar <b>Migrar…</b> en la fila de una base.</li>
    <li>Pulsa <b>Ver plan</b> y, si todo está bien, <b>Migrar</b>.</li>
    <li>Crea un esquema nuevo <code>atlasgeo_&lt;origen&gt;</code>, índices espaciales y seguridad por filas (RLS).</li>
    <li>No sobrescribe tablas existentes salvo que lo elijas.</li>
  </ul>
  <h4>También por el LLM</h4>
  <p class="sb-note">«Migra campo.gpkg a mi Supabase»: te mostrará el plan y pedirá confirmación.</p>
</div></template>
"""


def mcp_card() -> str:
    """Tarjeta del token del MCP de Supabase (Sistema > Configuración). IDs sm-*/mc-* como siempre."""
    body = _MCP_INNER.replace("%%DOCS_URL%%", esc(DOCS_URL))
    return f'<div class="card" id="sb-mcp-box"><div class="sb-inner" style="margin-top:0">{body}</div></div>'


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
    return _MIGRATE_CARD.replace("%%SRC%%", src or '<option value="">(sin bases registradas)</option>').replace("%%DST%%", dst)


def guides() -> str:
    return _GUIDES
