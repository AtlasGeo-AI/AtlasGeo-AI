# ==============================================================================
# SCRIPT_ID: views_webui_databases
# DESCRIPTION: Vista "Bases de datos": (1) archivos espaciales locales (SQLite/SpatiaLite/GeoPackage/Geodatabase) con UN solo boton de carga y
#   filtro por tipo,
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

import ipaddress
from pathlib import Path
from typing import Any

from atlasgeo_ai.views.webui.helpers import code, edit_btn, edit_tpl, esc, filter_input
from atlasgeo_ai.views.webui.registry import view
from atlasgeo_ai.views.webui.views import supabase as _sb   # piezas de Supabase (token del MCP, migrar, guias)

_CSS = """
<style>
.db-page{display:grid;gap:20px;grid-template-columns:minmax(0,1fr);
  animation-fill-mode:backwards!important}  /* sin transform residual: la ventana flotante (fixed) se ancla a la pantalla, no a la pagina */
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
.db-actions-bar{display:flex;gap:10px;flex-wrap:wrap;margin-top:20px;align-items:center}
.db-scroll{overflow-x:auto;border:1px solid var(--line);border-radius:8px}
.db-scroll table{min-width:640px}
.db-scroll td,.db-scroll th{padding:12px 16px}
.db-scroll td code{word-break:normal;overflow-wrap:anywhere}
.db-scroll td.acts{white-space:nowrap;width:1%}
.db-scroll td.acts .row-actions{flex-wrap:nowrap}
.db-pill{display:inline-block;padding:2px 10px;border-radius:999px;font-size:11px;font-family:var(--mono)}
.db-pill.ok{background:var(--brand-soft);color:var(--brand)}
.db-pill.no{background:var(--card-high);color:var(--muted)}
.db-seg{display:flex;gap:6px;flex-wrap:wrap}
.db-seg button{display:inline-flex;flex-direction:column;align-items:flex-start;gap:1px;padding:10px 20px;border-radius:10px;
  border:1px solid var(--line);background:transparent;color:var(--muted);cursor:pointer;font-size:14px;font-weight:600}
.db-seg button small{font-weight:400;font-size:11px;color:var(--dim)}
.db-seg button:hover{color:var(--ink)}
.db-seg button.on{background:var(--brand-soft);color:var(--brand);border-color:var(--brand)}
.db-seg button.on small{color:var(--brand)}
.db-seg.inner{margin:2px 0 4px}
.db-seg.inner button{flex-direction:row;padding:7px 14px;font-size:13px}
.db-pane{display:grid;gap:20px;grid-template-columns:minmax(0,1fr)}
.db-pane[hidden]{display:none}
.db-kind-ext{font-family:var(--mono);font-size:11px;color:var(--dim)}
#tbl-pgs[data-show="local"] tr[data-pgkind]:not([data-pgkind="local"]),
#tbl-pgs[data-show="supabase"] tr[data-pgkind]:not([data-pgkind="supabase"]),
#tbl-pgs[data-show="remote"] tr[data-pgkind]:not([data-pgkind="remote"]){display:none}
#tbl-sdb[data-show="sqlite"] tr[data-sdbkind]:not([data-sdbkind="sqlite"]),
#tbl-sdb[data-show="gpkg"] tr[data-sdbkind]:not([data-sdbkind="gpkg"]),
#tbl-sdb[data-show="gdb"] tr[data-sdbkind]:not([data-sdbkind="gdb"]){display:none}
.db-seg button small{margin-left:4px}
.db-head.db-head-row{flex-direction:row;justify-content:space-between;align-items:flex-start;flex-wrap:wrap;gap:12px}
.db-head-acts{display:flex;gap:8px;flex-wrap:wrap;align-items:center}
.db-conn-head{display:flex;gap:12px;align-items:center;justify-content:space-between;flex-wrap:wrap;margin-bottom:18px}
.conn-modal{position:fixed;inset:0;z-index:50;display:grid;place-items:center;padding:24px}
.conn-modal[hidden]{display:none}
.conn-backdrop{position:absolute;inset:0;background:rgba(8,10,20,.5)}
.conn-dialog{position:relative;width:min(780px,100%);max-height:calc(100vh - 48px);overflow:auto;background:var(--card);
  border:1px solid var(--line);border-radius:16px;box-shadow:0 24px 70px rgba(0,0,0,.45);padding:26px 28px}
.conn-dialog-head{display:flex;gap:12px;align-items:flex-start;justify-content:space-between;margin-bottom:18px}
.conn-dialog-head h3{margin:0}
.conn-dialog-head .sub{margin:4px 0 0}
@media (min-width:1280px){body.guide-open .conn-modal{right:452px}}
.db-note{margin:0 0 16px;padding:10px 14px;border-radius:8px;background:var(--brand-soft);border:1px solid var(--line);font-size:13px;line-height:1.5;color:var(--ink)}
.db-scroll td.nw,.db-scroll td.nw code{white-space:nowrap;overflow-wrap:normal}
.db-tall{max-height:min(48vh,430px);overflow:auto}
.db-tall th{position:sticky;top:0;background:var(--card);z-index:1}
.db-filters{display:flex;gap:12px;flex-wrap:wrap;align-items:center;justify-content:space-between;margin:2px 0 14px}
.db-filters .filter{flex:1;min-width:220px;max-width:360px}
.db-empty{padding:28px 12px;text-align:center;color:var(--dim);font-size:13px;line-height:1.6}
</style>
"""

_PAGE = """
<div class="db-page">

  <div class="db-seg" role="tablist" aria-label="Qué quieres hacer con tus bases de datos">
    <button type="button" class="on" role="tab" data-db-scope="local">Local<small>archivos en tu equipo</small></button>
    <button type="button" role="tab" data-db-scope="remote">Remoto<small>servidores PostgreSQL</small></button>
    <button type="button" role="tab" data-db-scope="migrate">Migrar<small>copiar a otro servidor</small></button>
  </div>

  <div data-db-pane="local" class="db-pane">
    %%LOCAL_PANE%%
  </div>

  <div data-db-pane="remote" class="db-pane" hidden>

  <div class="card">
    <div class="db-head db-head-row">
      <div>
        <h3>Conexiones a servidores</h3>
        <p class="sub">PostgreSQL / PostGIS en tu equipo o en tu red, Supabase u otro servidor (Google Cloud SQL, AWS, Azure, un VPS…).</p>
      </div>
      <div class="db-head-acts">
        <button type="button" class="primary" id="conn-toggle" data-toggle-conn>+ Nueva conexión</button>
      </div>
    </div>

    %%SB_NOTE%%
    <div class="db-filters">
      <div class="db-seg inner" role="tablist" aria-label="Filtrar conexiones por tipo">%%PG_CHIPS%%</div>
      <div class="filter">%%FILTER_PG%%</div>
    </div>
    %%PG_TABLE%%
    <div class="db-empty" id="pg-empty" hidden>No hay conexiones de este tipo.</div>
  </div>

  <div class="conn-modal" id="conn-modal" role="dialog" aria-modal="true" aria-labelledby="conn-title" hidden>
    <div class="conn-backdrop" data-conn-close></div>
    <div class="conn-dialog">
      <div class="conn-dialog-head">
        <div>
          <h3 id="conn-title">Nueva conexión a un servidor</h3>
          <p class="sub">Elige el tipo de servidor y completa los datos. Si no sabes de dónde sacarlos, abre la guía.</p>
        </div>
        <button type="button" class="icon-btn sm" data-conn-close title="Cerrar" aria-label="Cerrar"><span class="material-symbols-outlined">close</span></button>
      </div>

      <div class="db-conn-head">
        <div class="db-seg inner" role="tablist" aria-label="Tipo de servidor">
          <button type="button" class="on" role="tab" data-db-preset="local">PostgreSQL / PostGIS</button>
          <button type="button" role="tab" data-db-preset="supabase">Supabase</button>
          <button type="button" role="tab" data-db-preset="remote">Otro servidor</button>
        </div>
        <button type="button" class="ghost sm" id="conn-guide-btn" data-guide="g-conn-local">Guía: PostgreSQL / PostGIS</button>
      </div>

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
            <small>Sin <code>http://</code>.</small>
          </div>
          <div class="db-field">
            <label for="pg-port">Puerto</label>
            <input id="pg-port" name="port" inputmode="numeric" placeholder="5432">
            <small>Vacío = 5432.</small>
          </div>
          <div class="db-field">
            <label for="pg-user">Usuario<i>*</i></label>
            <input id="pg-user" name="user" placeholder="ej. postgres" required>
          </div>
          <div class="db-field">
            <label for="pg-db">Base de datos<i>*</i></label>
            <input id="pg-db" name="dbname" placeholder="ej. postgres" required>
          </div>
          <div class="db-field">
            <label for="pg-pass">Contraseña</label>
            <input id="pg-pass" name="password" type="password" autocomplete="new-password" placeholder="••••••••">
            <small>Se guarda solo en este equipo; el LLM nunca la ve.</small>
          </div>
        </div>
        <div class="db-actions-bar">
          <button class="primary">Guardar conexión</button>
          <button type="button" class="ghost" data-pick-conn data-pick-label="Importar desde archivo">
            Importar desde archivo (.pgpass / .ini)…
          </button>
          <button type="button" class="ghost" data-conn-close>Cancelar</button>
        </div>
      </form>
    </div>
  </div>

  </div>

  <div data-db-pane="migrate" class="db-pane" hidden>
    %%SB_MIGRATE%%
  </div>

</div>
"""

_GUIDES = """
<template data-guide-tpl="g-local"><div class="sb-guide">
  <h3>Bases de datos locales</h3>
  <h4>Formatos</h4>
  <ul>
    <li><b>SpatiaLite / SQLite</b> (<code>.sqlite</code>, <code>.sqlite3</code>, <code>.db</code>, <code>.spatialite</code>): base SQLite, con o sin la extensión espacial SpatiaLite.</li>
    <li><b>GeoPackage</b> (<code>.gpkg</code>): estándar abierto OGC; varias capas y atributos en un solo archivo. Es el formato recomendable para compartir.</li>
    <li><b>Geodatabase</b> (<code>.gdb</code>): es una <b>carpeta</b> de ESRI. Se abre en solo lectura.</li>
  </ul>
  <h4>Cómo cargar</h4>
  <ol>
    <li>Pulsa <b>Cargar base de datos…</b> y elige uno o varios archivos.</li>
    <li>El filtro de tipo decide qué muestra el selector. Para una <b>.gdb</b> elige antes el filtro <b>Geodatabase</b>: el botón pasa a «Cargar carpeta .gdb…».</li>
  </ol>
  <h4>Después</h4>
  <ul>
    <li><b>Migrar…</b> copia la base a un servidor o a un GeoPackage.</li>
    <li><b>Quitar</b> solo la desconecta de AtlasGeo; tu archivo no se borra.</li>
  </ul>
</div></template>

<template data-guide-tpl="g-conn-local"><div class="sb-guide">
  <h3>PostgreSQL / PostGIS (tu equipo o tu red)</h3>
  <ol>
    <li><b>Servidor:</b> <code>localhost</code> si PostgreSQL está en esta computadora; si está en otra de tu red, su IP o nombre.</li>
    <li><b>Puerto:</b> <code>5432</code>, salvo que lo cambiaras al instalar.</li>
    <li><b>Usuario y contraseña:</b> normalmente <code>postgres</code> y la contraseña que definiste al instalar PostgreSQL.</li>
    <li><b>Base de datos:</b> el nombre de la base dentro del servidor (en pgAdmin, en «Databases»).</li>
    <li>Guarda la conexión y pulsa <b>PostGIS</b> en su fila: comprueba (o instala) la extensión espacial.</li>
  </ol>
  <h4>Si no conecta</h4>
  <ul>
    <li>Revisa que el servicio de PostgreSQL esté iniciado.</li>
    <li>Si es otro equipo de la red: que el servidor acepte conexiones externas y que el firewall deje pasar el puerto 5432.</li>
  </ul>
</div></template>

<template data-guide-tpl="g-conn-supabase"><div class="sb-guide">
  <h3>Conectar un proyecto de Supabase</h3>
  <ol>
    <li>Entra a tu proyecto en Supabase y pulsa el botón <b>Connect</b>.</li>
    <li>Elige <b>Session pooler</b> (funciona también en redes solo IPv4) y copia los datos que muestra.</li>
    <li><b>Servidor:</b> algo como <code>aws-0-us-east-1.pooler.supabase.com</code>. <b>Puerto:</b> <code>5432</code>.</li>
    <li><b>Usuario:</b> <code>postgres.</code> seguido del <b>ID del proyecto</b>. Ese ID también está en <b>Project Settings → General → Reference ID</b>.</li>
    <li><b>Base de datos:</b> <code>postgres</code>.</li>
    <li><b>Contraseña:</b> la de la base de datos, no la de tu cuenta. Si no la recuerdas: <b>Project Settings → Database → Reset database password</b>.</li>
  </ol>
  <h4>Después de guardar</h4>
  <ul>
    <li>AtlasGeo te ofrece <b>instalar PostGIS</b> en el proyecto (hace falta para migrar datos espaciales).</li>
    <li>Para que el LLM use las herramientas <code>supabase_*</code> necesitas además un <b>token</b> (empieza con <code>sbp_</code>): se guarda en Sistema › Configuración.</li>
  </ul>
  <p><button type="button" class="ghost sm" data-goto="config">Ir a Configuración</button></p>
</div></template>

<template data-guide-tpl="g-conn-remote"><div class="sb-guide">
  <h3>Otro servidor (Cloud SQL, AWS RDS, Azure, un VPS…)</h3>
  <ol>
    <li>Pide al administrador (o míralo en el panel de tu proveedor) el <b>host</b>, el <b>puerto</b>, el <b>usuario</b>, la <b>base</b> y la <b>contraseña</b>.</li>
    <li>El servidor debe aceptar <b>tu IP</b> pública:
      <ul>
        <li><b>Google Cloud SQL:</b> Connections → Authorized networks.</li>
        <li><b>AWS RDS:</b> el grupo de seguridad debe permitir el puerto de entrada y la instancia ser accesible públicamente.</li>
        <li><b>Azure:</b> reglas de firewall del servidor.</li>
        <li><b>VPS propio:</b> <code>listen_addresses</code> y <code>pg_hba.conf</code> de PostgreSQL, más el firewall del sistema.</li>
      </ul></li>
    <li>La base debe tener <b>PostGIS</b>: tras guardar, el botón <b>PostGIS</b> de la fila lo comprueba o lo instala.</li>
  </ol>
  <h4>Si no conecta</h4>
  <ul>
    <li>Casi siempre es la IP no autorizada o un puerto cerrado, no la contraseña.</li>
  </ul>
</div></template>
"""


# Aviso corto de Remoto: solo hasta que exista una conexion de Supabase (la guia del formulario tiene los pasos).
_SUPABASE_NOTE = (
    '<p class="db-note"><b>Supabase:</b> ten listo tu proyecto en supabase.com antes de conectar. '
    "El token de Sistema › Configuración es opcional: solo lo usan las herramientas del LLM, no los datos espaciales.</p>"
)


def _is_supabase(host: Any) -> bool:
    return str(host or "").lower().endswith(("supabase.co", "supabase.com"))


# Tipos de base de datos en archivo (pestaña Local): clave, titulo y extensiones. La extension decide su filtro.
_LOCAL_KINDS = (
    ("sqlite", "SpatiaLite / SQLite", (".sqlite", ".sqlite3", ".db", ".spatialite")),
    ("gpkg", "GeoPackage", (".gpkg",)),
    ("gdb", "Geodatabase", (".gdb",)),
)
_LOCAL_EXTS = " · ".join(ext for _key, _title, exts in _LOCAL_KINDS for ext in exts)


def _sdb_kind(path: Any) -> str:
    """Tipo de una base en archivo segun su extension (lo desconocido se trata como SQLite)."""
    suffix = Path(str(path or "").rstrip("/\\")).suffix.lower()
    return next((key for key, _title, exts in _LOCAL_KINDS if suffix in exts), "sqlite")


def _local_pane(sdbs: list[dict[str, Any]]) -> str:
    """Misma estructura que Remoto: cabecera con la accion principal, chips de tipo + filtro por nombre, y UNA lista.
    Un solo boton carga cualquier base en archivo; el chip activo decide el selector (archivos o carpeta .gdb)."""
    titles = {k: t for k, t, _e in _LOCAL_KINDS}
    counts = {k: 0 for k, _t, _e in _LOCAL_KINDS}
    rows = []
    for d in sdbs:
        kind = _sdb_kind(d.get("path"))
        counts[kind] += 1
        rows.append(
            f"""<tr data-sdbkind="{kind}"><td><b>{esc(d['name'])}</b></td>
            <td class="nw"><span class="db-pill no">{esc(titles[kind])}</span></td>
            <td>{code(d.get('path'))}</td>
            <td class="acts"><div class="row-actions"><button class="ghost sm" data-migrate-from="{esc(d['name'])}" title="Copiar esta base a otro destino">Migrar…</button>{edit_btn('edit-spatial-db', d['name'])}
            <button class="danger sm" data-job="remove-spatial-db" data-name="{esc(d['name'])}">Quitar</button></div></td></tr>"""
        )
    chips = [f'<button type="button" class="on" role="tab" data-db-ftype="all">Todos <small>{len(sdbs)}</small></button>']
    chips += [
        f'<button type="button" role="tab" data-db-ftype="{k}">{esc(t)} <small>{counts[k]}</small></button>'
        for k, t, _e in _LOCAL_KINDS
    ]
    if rows:
        listing = (
            '<div class="db-scroll db-tall"><table id="tbl-sdb" data-show="all"><tr><th>Nombre</th><th>Tipo</th><th>Ruta</th>'
            f'<th>Acciones</th></tr>{"".join(rows)}</table></div>'
            '<div class="db-empty" id="sdb-empty" hidden>No hay bases de este tipo.</div>'
        )
    else:
        listing = '<div class="db-empty">Aún no hay ninguna base conectada.<br>Pulsa «Cargar base de datos…» para añadir la primera.</div>'
    return (
        '<div class="card"><div class="db-head db-head-row"><div>'
        '<h3>Bases de datos locales</h3>'
        f'<p class="sub">Archivos en tu equipo: SpatiaLite / SQLite, GeoPackage y Geodatabase ({_LOCAL_EXTS}).</p></div>'
        '<div class="db-head-acts">'
        '<button type="button" class="ghost sm" data-guide="g-local">Guía: formatos</button>'
        '<button type="button" class="primary" id="sdb-load" data-pick-sdb>Cargar base de datos…</button></div></div>'
        '<div class="db-filters">'
        f'<div class="db-seg inner" role="tablist" aria-label="Filtrar por tipo de base de datos">{"".join(chips)}</div>'
        f'<div class="filter">{filter_input("#tbl-sdb", "Filtrar por nombre o ruta…")}</div></div>'
        + listing + '</div>'
    )


def _pg_kind(host: Any) -> str:
    """Tipo de servidor de una conexion guardada: supabase | local (esta maquina o red privada) | remote (otro)."""
    h = str(host or "").strip().lower()
    if _is_supabase(h):
        return "supabase"
    if h in ("", "localhost"):
        return "local"
    try:
        address = ipaddress.ip_address(h.strip("[]"))
    except ValueError:                                  # un nombre de dominio, no una IP
        return "remote"
    return "local" if address.is_private or address.is_loopback else "remote"


@view("databases", "Bases de datos", "databases", "Bases de datos",
      "Archivos espaciales y servidores PostgreSQL/PostGIS (remotos, Supabase o locales)", order=40)
def render(state: dict[str, Any]) -> str:
    sdbs = state.get("spatial_dbs") or []
    pgs = state.get("postgis_conns") or []

    kind_label = {"local": "Local / red", "supabase": "Supabase", "remote": "Otro servidor"}
    counts = {"local": 0, "supabase": 0, "remote": 0}
    if pgs:
        def pw(p: dict[str, Any]) -> str:
            ok = bool(p.get("password_set"))
            return f'<span class="db-pill {"ok" if ok else "no"}">{"guardada" if ok else "sin contraseña"}</span>'

        rows = []
        for p in pgs:
            kind = _pg_kind(p.get("host"))
            counts[kind] += 1
            rows.append(
                f"""<tr data-pgkind="{kind}"><td><b>{esc(p['name'])}</b></td>
                <td class="nw"><span class="db-pill {'ok' if kind == 'supabase' else 'no'}">{kind_label[kind]}</span></td>
                <td>{code(p.get('host'))}<span class="db-kind-ext">:{esc(p.get('port') or '5432')}</span></td><td>{esc(p.get('user'))}</td>
                <td class="nw">{code(p.get('dbname'))}</td><td class="nw">{pw(p)}</td>
                <td class="acts"><div class="row-actions">
                <button class="ghost sm" data-migrate-from="{esc(p['name'])}" title="Copiar esta base a otro servidor">Migrar…</button>
                <button class="ghost sm" data-pg-check="{esc(p['name'])}" title="Comprobar o instalar la extensión PostGIS en este servidor">PostGIS</button>
                <button class="ghost sm" data-pg-ext="{esc(p['name'])}" title="Raster, topología, 3D, rutas y H3: instala las que necesites">Extensiones</button>
                {edit_btn('edit-postgis', p['name'])}
                <button class="danger sm" data-job="remove-postgis" data-name="{esc(p['name'])}">Quitar</button></div></td></tr>"""
            )
        pg_table = ('<div class="db-scroll db-tall"><table id="tbl-pgs" data-show="all"><tr><th>Nombre</th><th>Tipo</th><th>Servidor : puerto</th>'
                    '<th>Usuario</th><th>Base</th><th>Contraseña</th><th>Acciones</th></tr>'
                    + "".join(rows) + "</table></div>")
    else:
        pg_table = ('<div class="db-empty">Aún no hay conexiones guardadas.<br>'
                    'Pulsa «+ Nueva conexión» para añadir la primera.</div>')
    chips = [f'<button type="button" class="on" role="tab" data-pg-filter="all">Todos <small>{len(pgs)}</small></button>']
    chips += [f'<button type="button" role="tab" data-pg-filter="{k}">{kind_label[k]} <small>{counts[k]}</small></button>'
              for k in ("local", "supabase", "remote")]

    page = (_PAGE
            .replace("%%LOCAL_PANE%%", _local_pane(sdbs))
            .replace("%%FILTER_PG%%", filter_input("#tbl-pgs", "Filtrar por nombre, servidor o base…"))
            .replace("%%PG_CHIPS%%", "".join(chips))
            .replace("%%SB_NOTE%%", "" if counts["supabase"] else _SUPABASE_NOTE)
            .replace("%%PG_TABLE%%", pg_table)
            .replace("%%SB_MIGRATE%%", _sb.migrate_card(state)))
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
    return _CSS + _sb.CSS + page + _sb.guides() + _GUIDES + edit_spatial + edit_pg
