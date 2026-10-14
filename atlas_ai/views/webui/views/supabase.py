# ==============================================================================
# SCRIPT_ID: views_webui_supabase
# DESCRIPTION: Vista Supabase de la WebUI: guia para (1) instalar el MCP OFICIAL de Supabase en el cliente
#   LLM (enlace a su documentacion, el usuario copia y pega) y (2) registrar el proyecto Supabase como
#   conexion PostGIS de Atlas (la contrasena vive solo aqui, nunca la ve el LLM) para que el LLM pueda
#   pedir `db_migrate` y pasar una base espacial a Supabase en Python, sin gastar tokens. Sin LLM.
# INPUTS: {"state": "dict"}
# OUTPUTS: {"str": "html del fragmento"}
# DEPENDENCIES: [views.webui.registry]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

from typing import Any

from atlas_ai.views.webui.helpers import esc
from atlas_ai.views.webui.registry import view

DOCS_URL = "https://supabase.com/docs/guides/ai-tools/mcp"
MCP_URL = "https://mcp.supabase.com/mcp"


def _is_supabase(host: Any) -> bool:
    return str(host or "").endswith(("supabase.co", "supabase.com"))


@view("supabase", "Supabase", "databases", "Supabase",
      "Instala el MCP oficial y migra tus bases espaciales a Supabase", order=41)
def render(state: dict[str, Any]) -> str:
    pgs = state.get("postgis_conns") or []
    sdbs = state.get("spatial_dbs") or []
    src = [f'<option value="{esc(d.get("name"))}">{esc(d.get("name"))} (SpatiaLite/GeoPackage)</option>' for d in sdbs]
    src += [f'<option value="{esc(p.get("name"))}">{esc(p.get("name"))} (PostGIS)</option>' for p in pgs]
    dst = [f'<option value="{esc(p.get("name"))}">{esc(p.get("name"))}</option>' for p in pgs]
    src_opts = "".join(src) or '<option value="">(sin BDs registradas)</option>'
    dst_opts = "".join(dst) or '<option value="">(registra la conexión del paso 2)</option>'
    sup = [p for p in pgs if _is_supabase(p.get("host"))]
    if sup:
        def pw(p: dict[str, Any]) -> str:
            return "contraseña guardada" if p.get("password_set") else '<span class="badge warn">sin contraseña</span>'

        rows = "".join(
            f"<tr><td><b>{esc(p.get('name'))}</b></td><td><code>{esc(p.get('host'))}</code></td><td>{pw(p)}</td></tr>"
            for p in sup
        )
        conns = f'<table><tr><th>Conexión</th><th>Host</th><th>Contraseña</th></tr>{rows}</table>'
    else:
        conns = '<div class="empty">Aún no hay una conexión a Supabase registrada (paso 2).</div>'
    return f"""
<div class="card"><h3>1. Conectar Supabase a través de Atlas (recomendado)</h3>
  <p class="sub">Solo configuración, sin instalar Node ni tocar tu cliente LLM: Atlas habla con el servidor MCP de Supabase
  por ti. El LLM ve las herramientas con prefijo <code>supabase_</code> dentro del gateway de Atlas, limitadas a
  <b>un proyecto</b> y en <b>solo lectura</b> salvo que lo habilites aquí. El token se guarda solo en tu perfil local y
  el LLM nunca lo ve.</p>
  <ol class="sub">
    <li>En Supabase: <b>Account → Access Tokens</b> → crea un token <b>con alcance</b> (solo ese proyecto, solo lo que necesites).</li>
    <li>Copia el <b>ID del proyecto</b> (Project Settings → General → Reference ID).</li>
  </ol>
  <div style="display:flex;gap:8px;flex-wrap:wrap">
    <label style="flex:2;min-width:220px">Token de acceso<input id="sm-token" type="password" autocomplete="off"
      placeholder="sbp_… (déjalo vacío para conservar el guardado)"></label>
    <label style="flex:1;min-width:200px">ID del proyecto<input id="sm-ref" placeholder="abcdefghijklmnopqrst"></label>
  </div>
  <label style="display:block;margin-top:8px"><input id="sm-write" type="checkbox">
    Permitir escritura (apply_migration, edge functions, ramas…). Desactivado = solo lectura.</label>
  <p style="margin-top:8px;display:flex;gap:8px;flex-wrap:wrap">
    <button class="btn" id="sm-save">Guardar</button>
    <button class="btn" id="sm-test">Probar conexión</button>
    <button class="btn danger" id="sm-clear">Quitar</button>
  </p>
  <div id="sm-msg" class="sub">Consultando estado…</div>
  <p class="sub">Si además instalas el MCP oficial en tu cliente (paso 2), el LLM verá las herramientas dos veces. Usa una sola vía.</p>
</div>

<div class="card"><h3>2. Alternativa: instala el MCP oficial de Supabase en tu cliente LLM</h3>
  <p class="sub">Supabase publica la configuración para cada cliente (Claude Code, Cursor, VS Code, Windsurf, etc.).
  Ábrela, elige tu cliente, copia y pega. Al conectarte, inicias sesión en Supabase desde el navegador; Atlas no ve ese acceso.</p>
  <p><a class="btn" href="{esc(DOCS_URL)}" target="_blank" rel="noopener noreferrer">Abrir la guía de instalación de Supabase</a></p>
  <p class="sub">URL base: <code>{esc(MCP_URL)}</code>. Parámetros útiles (opcionales):
  <code>?project_ref=&lt;ID del proyecto&gt;</code> limita el acceso a un solo proyecto y
  <code>&amp;read_only=true</code> evita que el LLM modifique la base (quítalo si le pedirás crear tablas o funciones).</p>
</div>

<div class="card"><h3>2b. Pega aquí la conexión del MCP y elige tu cliente LLM</h3>
  <p class="sub">En la guía de Supabase copia el JSON de tu cliente y pégalo abajo. Atlas lo valida (solo servidores de
  Supabase), lo agrega a la configuración de ese cliente sin tocar el resto (hace copia <code>.bak</code>) y lo guarda
  junto a tus demás conexiones. Los tokens no se vuelven a mostrar.</p>
  <div style="display:flex;gap:8px;flex-wrap:wrap">
    <label style="flex:1;min-width:200px">Cliente LLM<select id="mc-client"><option value="">Cargando…</option></select></label>
    <label style="flex:1;min-width:160px">Nombre (opcional)<input id="mc-name" placeholder="supabase"></label>
  </div>
  <label style="display:block;margin-top:8px">JSON de conexión
    <textarea id="mc-json" rows="8" spellcheck="false" style="width:100%;font:12px/1.5 ui-monospace,Consolas,monospace"
      placeholder='{{"mcpServers": {{"supabase": {{"url": "https://mcp.supabase.com/mcp?project_ref=TU_REF"}}}}}}'></textarea></label>
  <p style="margin-top:8px"><button class="btn" id="mc-save">Guardar y configurar el cliente</button></p>
  <div id="mc-msg" class="sub"></div>
  <div id="mc-list"></div>
</div>

<div class="card"><h3>3. Registra tu proyecto Supabase como conexión PostGIS de Atlas</h3>
  <p class="sub">La carga masiva de datos la hace Atlas en Python (por lotes, sin pasar filas por el LLM).
  Para eso necesita la conexión a la base de datos de tu proyecto. La contraseña se guarda solo en tu perfil local y
  <b>el LLM nunca la ve</b>: solo usa el nombre de la conexión.</p>
  <ol class="sub">
    <li>En Supabase: <b>Connect</b> → <b>Session pooler</b> (compatible con IPv4). Copia host, puerto, usuario
    (<code>postgres.&lt;ref&gt;</code>) y la contraseña de la base de datos.</li>
    <li>Registra la conexión en la pestaña <b>Bases de datos → PostGIS</b> (host, puerto, usuario, contraseña, base <code>postgres</code>).</li>
  </ol>
  <p><button class="btn" data-goto="databases">Ir a Bases de datos</button></p>
  {conns}
</div>

<div class="card"><h3>4. Migrar desde aquí</h3>
  <p class="sub">Elige origen y destino (por nombre). «Ver plan» no escribe nada; «Migrar» ejecuta lo que viste en el plan.</p>
  <div style="display:flex;gap:8px;flex-wrap:wrap">
    <label style="flex:1;min-width:180px">Origen<select id="sb-source">{src_opts}</select></label>
    <label style="flex:1;min-width:180px">Destino<select id="sb-target">{dst_opts}</select></label>
  </div>
  <div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:8px">
    <label style="flex:2;min-width:200px">Tablas (opcional, separadas por coma)<input id="sb-tables" placeholder="todas"></label>
    <label style="flex:1;min-width:160px">Esquema destino (opcional)<input id="sb-schema" placeholder="atlas_&lt;origen&gt;"></label>
    <label style="flex:1;min-width:140px">Si la tabla existe
      <select id="sb-ifexists"><option value="fail">Fallar</option><option value="append">Agregar filas</option>
      <option value="replace">Reemplazar</option></select></label>
  </div>
  <p style="margin-top:10px;display:flex;gap:8px;flex-wrap:wrap">
    <button class="btn" id="sb-plan">Ver plan</button>
    <button class="btn" id="sb-run" disabled>Migrar</button>
  </p>
  <div id="sb-result" class="sub"></div>
</div>

<div class="card"><h3>5. O pídele al LLM que migre</h3>
  <p class="sub">Ejemplos: <i>«Migra la base campo.gpkg a mi Supabase»</i> o
  <i>«Pasa las tablas parcelas y vias de mi PostGIS local a Supabase»</i>.</p>
  <ul class="sub">
    <li>Primero se muestra un <b>plan</b> (tablas, filas, SRID, avisos) sin escribir nada.</li>
    <li>Con tu confirmación se ejecuta: esquema nuevo <code>atlas_&lt;origen&gt;</code>, extensión PostGIS, índices espaciales y seguridad por filas (RLS).</li>
    <li>Nunca sobrescribe tablas existentes salvo que lo pidas y lo confirmes.</li>
  </ul>
</div>
"""
