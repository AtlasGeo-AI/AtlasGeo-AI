"""Vista "Bases de datos": (1) archivos espaciales locales (SQLite/SpatiaLite/GeoPackage/Geodatabase) con UN solo
boton de carga y filtro por tipo, (2) conexion a un servidor PostgreSQL/PostGIS —remoto (Supabase, Google
Cloud SQL, AWS...), de la red o instalado en esta maquina— con campos etiquetados y SIN valores por defecto
escritos, y (3) lista de conexiones guardadas a ancho completo con Editar/Quitar siempre visibles. La
contrasena nunca vuelve al navegador. Sin LLM."""

from __future__ import annotations

import ipaddress
from pathlib import Path
from typing import Any

from atlasgeo_ai.views.webui import templates
from atlasgeo_ai.views.webui.helpers import code, edit_btn, edit_tpl, esc, filter_input
from atlasgeo_ai.views.webui.registry import view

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

    local_pane_html = _local_pane(sdbs)
    filter_pg = filter_input("#tbl-pgs", "Filtrar por nombre, servidor o base…")
    pg_chips = "".join(chips)
    sb_note = "" if counts["supabase"] else _SUPABASE_NOTE

    # Build migrate card locally to avoid duplicate IDs from supabase template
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

    migrate_card_html = templates.render_template(
        "partials/migrate_card.html",
        state=state,
        src_options=src or '<option value="">(sin bases registradas)</option>',
        dst_options=dst,
    )

    edit_spatial_tpl = edit_tpl('edit-spatial-db', 'Guardar cambios', [
        {"name": "new_name", "label": "Nombre", "type": "text", "placeholder": "nombre de la BD"},
        {"name": "path", "label": "Ruta al archivo", "type": "text", "placeholder": "/ruta/a/bd.gpkg"},
    ], note="Cambia el nombre o la ruta de la base espacial registrada.")
    edit_pg_tpl = edit_tpl('edit-postgis', 'Guardar cambios', [
        {"name": "new_name", "label": "Nombre de la conexión", "type": "text", "placeholder": "nombre de la conexión"},
        {"name": "host", "label": "Servidor (host)", "type": "text", "placeholder": "aws-0-us-east-1.pooler.supabase.com"},
        {"name": "port", "label": "Puerto", "type": "text", "placeholder": "5432"},
        {"name": "user", "label": "Usuario", "type": "text", "placeholder": "postgres"},
        {"name": "dbname", "label": "Base de datos", "type": "text", "placeholder": "postgres"},
        {"name": "password", "label": "Contraseña (vacío = no cambiar)", "type": "password"},
    ], note="Edita los datos de la conexión. Si dejas la contraseña vacía se conserva la guardada.")

    return templates.render_template(
        "views/databases.html",
        state=state,
        local_pane_html=local_pane_html,
        filter_pg=filter_pg,
        pg_chips=pg_chips,
        sb_note=sb_note,
        pg_table=pg_table,
        migrate_card_html=migrate_card_html,
        edit_spatial_tpl=edit_spatial_tpl,
        edit_pg_tpl=edit_pg_tpl,
    )