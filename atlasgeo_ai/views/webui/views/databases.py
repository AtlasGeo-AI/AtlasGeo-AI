# ==============================================================================
# SCRIPT_ID: views_webui_databases
# DESCRIPTION: Vista "Bases de datos": (1) archivos espaciales locales (SQLite/SpatiaLite/GeoPackage),
#   (2) conexion a un servidor PostgreSQL/PostGIS —remoto (Supabase, Google Cloud SQL, AWS...), de la red o
#   instalado en esta maquina— con campos etiquetados y SIN valores por defecto escritos, y (3) lista de
#   conexiones guardadas a ancho completo con Editar/Quitar siempre visibles. La contrasena nunca vuelve al
#   navegador. Sin LLM.
# INPUTS: {"state": "dict"}
# OUTPUTS: {"str": "html del fragmento"}
# DEPENDENCIES: [views.webui.registry, views.webui.helpers]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

from typing import Any

from atlasgeo_ai.views.webui.helpers import code, edit_btn, edit_tpl, esc, filter_input
from atlasgeo_ai.views.webui.registry import view

_CSS = """
<style>
.db-page{display:grid;gap:20px}
.db-page .card{overflow:visible;padding:24px}
.db-page .card:hover{transform:none}
.db-head{display:flex;flex-direction:column;gap:4px;margin-bottom:18px}
.db-head h3{margin:0}
.db-form{display:grid;grid-template-columns:repeat(auto-fit,minmax(290px,1fr));gap:20px 24px;margin-top:6px}
.db-field{display:flex;flex-direction:column;gap:6px;min-width:0}
.db-field>label{font-family:var(--mono);font-size:11px;letter-spacing:.05em;text-transform:uppercase;color:var(--muted)}
.db-field>label i{color:var(--err);font-style:normal;margin-left:2px}
.db-field input{width:100%;box-sizing:border-box}
.db-field small{color:var(--dim);font-size:12px;line-height:1.5}
.db-presets{display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin:2px 0 4px}
.db-presets .lbl{font-size:12px;color:var(--muted);margin-right:4px}
.db-hint{margin:10px 0 0;padding:10px 12px;border-radius:6px;background:var(--brand-soft);color:var(--ink);
  font-size:13px;line-height:1.55;border:1px solid rgba(157,140,255,.22)}
.db-hint:empty{display:none}
.db-actions-bar{display:flex;gap:10px;flex-wrap:wrap;margin-top:20px;align-items:center}
.db-tools{display:flex;gap:12px;flex-wrap:wrap;align-items:center;justify-content:space-between;margin:4px 0 14px}
.db-tools .filter{flex:1;min-width:220px;max-width:420px}
.db-scroll{overflow-x:auto;border:1px solid var(--line);border-radius:8px}
.db-scroll table{min-width:640px}
.db-scroll td,.db-scroll th{padding:12px 16px}
.db-scroll td code{word-break:normal;overflow-wrap:anywhere}
.db-scroll td.acts{white-space:nowrap;width:1%}
.db-scroll td.acts .row-actions{flex-wrap:nowrap}
.db-tag{display:inline-block;margin-left:8px;padding:1px 8px;border-radius:999px;font-size:10px;font-family:var(--mono);
  text-transform:uppercase;letter-spacing:.05em;background:var(--brand-soft);color:var(--brand)}
.db-pill{display:inline-block;padding:2px 10px;border-radius:999px;font-size:11px;font-family:var(--mono)}
.db-pill.ok{background:var(--brand-soft);color:var(--brand)}
.db-pill.no{background:var(--card-high);color:var(--muted)}
.db-empty{padding:28px 12px;text-align:center;color:var(--dim);font-size:13px;line-height:1.6}
</style>
"""

_PAGE = """
<div class="db-page">

  <div class="card">
    <div class="db-head">
      <h3>Archivos de bases espaciales</h3>
      <p class="sub">Elige archivos <code>.sqlite</code>, <code>.db</code> o <code>.gpkg</code> (SQLite, SpatiaLite o
        GeoPackage) de tu computador para que el LLM los consulte.</p>
    </div>
    <div class="db-actions-bar" style="margin-top:0">
      <button class="primary" data-pick-dbs data-pick-label="Elegir archivo(s) de BD">Elegir archivo(s)…</button>
      <small class="sub">Puedes elegir varios a la vez.</small>
    </div>
    <div class="db-tools" style="margin-top:18px">
      <div class="filter">%%FILTER_SDB%%</div>
    </div>
    %%SDB_TABLE%%
  </div>

  <div class="card">
    <div class="db-head">
      <h3>Conectar a un servidor PostgreSQL / PostGIS</h3>
      <p class="sub">Sirve para un servidor <b>remoto</b> (Supabase, Google Cloud SQL, AWS, Azure, un VPS…),
        uno de tu red o uno instalado <b>en esta computadora</b>. La contraseña se guarda solo en este equipo y el LLM
        nunca la ve: usa únicamente el nombre de la conexión.</p>
    </div>

    <div class="db-presets">
      <span class="lbl">Rellenar para:</span>
      <button type="button" class="ghost sm" data-db-preset="local">Esta computadora</button>
      <button type="button" class="ghost sm" data-db-preset="supabase">Supabase</button>
      <button type="button" class="ghost sm" data-db-preset="remote">Otro servidor remoto</button>
    </div>
    <div class="db-hint" id="db-preset-hint"></div>

    <form data-kind="add-postgis" autocomplete="off">
      <div class="db-form">
        <div class="db-field">
          <label for="pg-name">Nombre de la conexión<i>*</i></label>
          <input id="pg-name" name="name" placeholder="ej. supabase_prod" required>
          <small>Cómo la verá el LLM. Sin espacios.</small>
        </div>
        <div class="db-field">
          <label for="pg-host">Servidor (host)<i>*</i></label>
          <input id="pg-host" name="host" placeholder="ej. aws-0-us-east-1.pooler.supabase.com" required>
          <small>Dirección del servidor, sin <code>http://</code>.</small>
        </div>
        <div class="db-field">
          <label for="pg-port">Puerto</label>
          <input id="pg-port" name="port" inputmode="numeric" placeholder="5432">
          <small>Si lo dejas vacío se usa 5432.</small>
        </div>
        <div class="db-field">
          <label for="pg-user">Usuario<i>*</i></label>
          <input id="pg-user" name="user" placeholder="ej. postgres" required>
          <small>En Supabase es <code>postgres.</code> seguido del ID del proyecto.</small>
        </div>
        <div class="db-field">
          <label for="pg-db">Base de datos<i>*</i></label>
          <input id="pg-db" name="dbname" placeholder="ej. postgres" required>
          <small>El nombre de la base dentro del servidor.</small>
        </div>
        <div class="db-field">
          <label for="pg-pass">Contraseña</label>
          <input id="pg-pass" name="password" type="password" autocomplete="new-password" placeholder="••••••••">
          <small>Se guarda en tu perfil local. Puede quedar vacía.</small>
        </div>
      </div>
      <div class="db-actions-bar">
        <button class="primary">Guardar conexión</button>
        <button type="button" class="ghost" data-pick-conn data-pick-label="Importar desde archivo">
          Importar desde archivo (.pgpass / .ini)…
        </button>
      </div>
    </form>
  </div>

  <div class="card">
    <div class="db-head">
      <h3>Conexiones guardadas</h3>
      <p class="sub">Servidores PostgreSQL/PostGIS registrados. Puedes editarlas o quitarlas cuando quieras.</p>
    </div>
    <div class="db-tools">
      <div class="filter">%%FILTER_PG%%</div>
    </div>
    %%PG_TABLE%%
  </div>

</div>
"""


def _is_supabase(host: Any) -> bool:
    return str(host or "").lower().endswith(("supabase.co", "supabase.com"))


@view("databases", "Bases de datos", "databases", "Bases de datos",
      "Archivos espaciales y servidores PostgreSQL/PostGIS (remotos, Supabase o locales)", order=40)
def render(state: dict[str, Any]) -> str:
    sdbs = state.get("spatial_dbs") or []
    pgs = state.get("postgis_conns") or []

    if sdbs:
        trs = "".join(
            f"""<tr><td><b>{esc(d['name'])}</b></td><td>{code(d.get('path'))}</td>
            <td class="acts"><div class="row-actions">{edit_btn('edit-spatial-db', d['name'])}
            <button class="danger sm" data-job="remove-spatial-db" data-name="{esc(d['name'])}">Quitar</button></div></td></tr>"""
            for d in sdbs
        )
        sdb_table = (f'<div class="db-scroll"><table id="tbl-sdbs"><tr><th>Nombre</th><th>Ruta</th>'
                     f'<th>Acciones</th></tr>{trs}</table></div>')
    else:
        sdb_table = '<div class="db-empty">Aún no hay archivos registrados.<br>Pulsa «Elegir archivo(s)…» para añadir uno.</div>'

    if pgs:
        def pw(p: dict[str, Any]) -> str:
            ok = bool(p.get("password_set"))
            return f'<span class="db-pill {"ok" if ok else "no"}">{"guardada" if ok else "sin contraseña"}</span>'

        rows = []
        for p in pgs:
            tag = '<span class="db-tag">Supabase</span>' if _is_supabase(p.get("host")) else ""
            rows.append(
                f"""<tr><td><b>{esc(p['name'])}</b>{tag}</td><td>{code(p.get('host'))}</td>
                <td>{esc(p.get('port') or '5432')}</td><td>{esc(p.get('user'))}</td>
                <td>{code(p.get('dbname'))}</td><td>{pw(p)}</td>
                <td class="acts"><div class="row-actions">
                <button class="ghost sm" data-pg-check="{esc(p['name'])}" title="Comprobar o instalar la extensión PostGIS en este servidor">PostGIS</button>
                {edit_btn('edit-postgis', p['name'])}
                <button class="danger sm" data-job="remove-postgis" data-name="{esc(p['name'])}">Quitar</button></div></td></tr>"""
            )
        pg_table = ('<div class="db-scroll"><table id="tbl-pgs"><tr><th>Nombre</th><th>Servidor</th><th>Puerto</th>'
                    '<th>Usuario</th><th>Base</th><th>Contraseña</th><th>Acciones</th></tr>'
                    + "".join(rows) + "</table></div>")
    else:
        pg_table = ('<div class="db-empty">Aún no hay conexiones guardadas.<br>'
                    'Completa el formulario de arriba para añadir la primera.</div>')

    page = (_PAGE
            .replace("%%FILTER_SDB%%", filter_input("#tbl-sdbs", "Filtrar archivos…"))
            .replace("%%FILTER_PG%%", filter_input("#tbl-pgs", "Filtrar conexiones…"))
            .replace("%%SDB_TABLE%%", sdb_table)
            .replace("%%PG_TABLE%%", pg_table))
    edit_spatial = edit_tpl('edit-spatial-db', 'Guardar cambios', [
        {"name": "new_name", "label": "Nombre", "type": "text", "placeholder": "nombre de la BD"},
        {"name": "path", "label": "Ruta al archivo", "type": "text", "placeholder": "/ruta/a/bd.gpkg"},
    ], note="Cambia el nombre o la ruta de la base espacial registrada.")
    edit_pg = edit_tpl('edit-postgis', 'Guardar cambios', [
        {"name": "new_name", "label": "Nombre de la conexión", "type": "text", "placeholder": "nombre de la conexión"},
        {"name": "host", "label": "Servidor (host)", "type": "text", "placeholder": "aws-0-us-east-1.pooler.supabase.com"},
        {"name": "port", "label": "Puerto", "type": "text", "placeholder": "5432"},
        {"name": "user", "label": "Usuario", "type": "text", "placeholder": "postgres"},
        {"name": "dbname", "label": "Base de datos", "type": "text", "placeholder": "postgres"},
        {"name": "password", "label": "Contraseña (vacío = no cambiar)", "type": "password"},
    ], note="Edita los datos de la conexión. Si dejas la contraseña vacía se conserva la guardada.")
    return _CSS + page + edit_spatial + edit_pg
