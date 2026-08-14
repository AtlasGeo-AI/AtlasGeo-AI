# ==============================================================================
# SCRIPT_ID: views_webui_databases
# DESCRIPTION: Vista Bases de datos de la WebUI: BDs espaciales locales
#   (SpatiaLite/GeoPackage) y conexiones PostGIS. Sin LLM.
# INPUTS: {"state": "dict"}
# OUTPUTS: {"str": "html del fragmento"}
# DEPENDENCIES: [views.webui.helpers, registry]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

from typing import Any

from atlas_ai.views.webui.helpers import code, empty, esc, pw_badge
from atlas_ai.views.webui.registry import view


@view("databases", "Bases de datos", "databases", "Bases de datos",
      "BDs espaciales locales y conexiones PostGIS", order=40)
def render(state: dict[str, Any]) -> str:
    sdbs = state.get("spatial_dbs") or []
    pgs = state.get("postgis_conns") or []

    def sdb_rows() -> str:
        if not sdbs:
            return empty("Sin BDs espaciales registradas (.sqlite, .gpkg, ...).")
        trs = "".join(
            f"""<tr><td><b>{esc(d['name'])}</b></td><td>{code(d.get('path'))}</td>
            <td><button class="danger sm" data-job="remove-spatial-db" data-name="{esc(d['name'])}">Quitar</button></td></tr>"""
            for d in sdbs
        )
        return f'<table><tr><th>Nombre</th><th>Ruta</th><th></th></tr>{trs}</table>'

    def pg_rows() -> str:
        if not pgs:
            return empty("Sin conexiones PostGIS registradas para el LLM.")
        trs = "".join(
            f"""<tr><td><b>{esc(p['name'])}</b></td><td>{code(p.get('host'))}</td>
            <td>{p.get('port') or '-'}</td><td>{esc(p.get('user'))}</td>
            <td>{code(p.get('dbname'))}</td><td>{pw_badge(p.get('password_set'))}</td>
            <td><button class="danger sm" data-job="remove-postgis" data-name="{esc(p['name'])}">Quitar</button></td></tr>"""
            for p in pgs
        )
        return (f'<table><tr><th>Nombre</th><th>Host</th><th>Puerto</th><th>Usuario</th>'
                f'<th>BD</th><th>Pass</th><th></th></tr>{trs}</table>')

    return f"""
<div class="grid">
  <div class="card"><h3>Cargar BD espacial</h3>
    <p class="sub">Elige uno o varios archivos <code>.sqlite/.db/.gpkg</code> desde tu
      computador y Atlas los registra para que el LLM los consulte.</p>
    <button class="primary wide" data-pick-dbs data-pick-label="Elegir archivo(s) de BD">
      <span class="big">Elegir archivo(s) de BD</span>
    </button>
    <small class="sub" style="display:block;margin-top:6px">haz clic y busca en Windows
      (puedes elegir varios a la vez)</small>
    <div class="wrap-gap" style="margin-top:14px">{sdb_rows()}</div></div>

  <div class="card"><h3>Conexión PostGIS</h3>
    <p class="sub">Servidor <b>remoto</b>: rellena los campos. Si tienes un archivo
      <code>.pgpass</code>/<code>.ini</code> o una BD local, usa <b>Explorar de Windows</b>:
      se rellenará solo o se registrará como BD espacial.</p>
    <form data-kind="add-postgis">
      <div class="half-grid">
        <input name="name" placeholder="nombre" required>
        <input name="dbname" placeholder="base de datos" value="postgis_db">
      </div>
      <div class="third-grid">
        <input name="host" placeholder="host" value="localhost">
        <input name="port" placeholder="puerto" value="5432">
        <input name="user" placeholder="usuario" value="postgres">
      </div>
      <input name="password" type="password" placeholder="contraseña (opcional)">
      <div class="frow">
        <button class="primary">Registrar conexión</button>
        <button type="button" class="ghost" data-pick-conn data-pick-label="Explorar de Windows">
          Explorar de Windows…
        </button>
      </div>
    </form>
    <div class="wrap-gap" style="margin-top:14px">{pg_rows()}</div></div>
</div>
"""